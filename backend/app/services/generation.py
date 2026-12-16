"""Copy + card generation for one post (runs as a background task).

Order (Notion §8): layout is fixed first → B captions, D card texts → C text-free image whose
empty area matches the layout. If the user picked one of their own templates, step C is skipped
and the template becomes the card background. Success moves the post generating → editing; any failure moves it
to generation_failed with the reason (E1), never leaving it stuck in generating.

Progress (stage + the Threads caption as it is written) goes to services.progress for the SSE
stream. If the user presses 「停止」, POST /cancel already moved the post out of `generating`;
this task notices at the next step (or mid-stream) and quits without writing anything.
Every successful run is also kept in posts.versions so the editor can switch between them.

Real pictures (趨勢情報): when the design choice carries a `reference` (a news article found by
search) with an image and `image_mode` is photo / blend, step C downloads that picture (SSRF-safe,
normalized to 1080² JPEG) and either uses it as the background (photo) or repaints it with FLUX
image-to-image (blend). The publisher is credited on the card and the article is linked in the
LinkedIn / Threads copy. If the picture cannot be used, the card falls back to an AI background and
`canvas_json.image_note` says why.
"""
import logging
import re
import time
import uuid

from ..schemas import Candidate, Reference
from ..state import Status
from ..timeutil import now_iso
from . import design
from .progress import Cancelled, partial_field
from .research import ResearchError, fetch_picture
from .storage import image_path

log = logging.getLogger(__name__)
MAX_VERSIONS = 10
# While the copy streams in, its progress is written to the database at most this often
PROGRESS_WRITE_SECONDS = 1.5
THREADS_MAX_CHARS = 500
INSTAGRAM_MAX_CHARS = 2200  # same as routers/posts.py


def build_canvas(design_choice: dict, image_url: str, texts: list[dict], picture: dict | None = None) -> dict:
    picture = picture or {}
    editorial = design_choice["style"] == design.EDITORIAL_STYLE
    return {
        "width": design.CANVAS_SIZE,
        # BellD 編輯風 is a 4:5 portrait card like the account's Instagram posts
        "height": design.EDITORIAL_HEIGHT if editorial else design.CANVAS_SIZE,
        "card": "editorial" if editorial else "classic",
        "layout": design_choice["layout"],
        "style": design_choice["style"],
        "visual_style": design_choice["visual_style"],
        "colorScheme": design.COLOR_SCHEMES[design_choice["style"]].name,
        "background": design.COLOR_SCHEMES[design_choice["style"]].primary,
        "template_id": design_choice.get("template_id"),
        "template_path": design_choice.get("template_path"),
        "image": {"url": image_url, "x": 0, "y": 0, "width": design.CANVAS_SIZE, "height": design.CANVAS_SIZE},
        "image_mode": picture.get("mode") or "ai",
        "reference": design_choice.get("reference"),
        "language": design_choice.get("language") or "zh",
        "credit": picture.get("credit"),
        "image_note": picture.get("note"),
        "texts": texts,
    }


# Labels written into the copy / onto the card, per post language.
SOURCE_LABEL = {"zh": "資料來源：", "en": "Source: ", "both": "資料來源 Source："}
CREDIT_LABEL = {"zh": "圖片來源：", "en": "Photo: ", "both": "圖片來源 Photo："}


def credit_of(reference: Reference, language: str = "zh") -> str:
    label = CREDIT_LABEL.get(language, CREDIT_LABEL["zh"])
    if reference.image_page or reference.image_source:  # picture from another article than the text
        return f"{label}{reference.image_source or (reference.image_page or '').split('/')[2]}"
    return f"{label}{reference.source or reference.url.split('/')[2]}"


# The block at the end of a post. Threads / LinkedIn / Instagram captions are plain text (no anchor
# text), so the link is shown without the scheme on its own line; the app's own preview renders it
# as a hyperlink (frontend CaptionText). Wording (Newsio's guidance, 2026-11-29): never "根據 Newsio
# 報導" (the reporter is the original outlet) and never "引用來源"; say how Newsio rated the story
# and "詳情可見 <url>".
SOURCE_DIVIDER = "—"
IMPACT_LINE = {
    "zh": "Newsio 評級這份報導為第 {n} 級影響力等級（共 6 級）",
    "en": "Newsio rates this story at impact level {n} of 6",
}
DETAIL_HEAD = {"zh": "詳情可見 ", "en": "Details: ", "both": "詳情可見 Details: "}


def display_url(url: str) -> str:
    """https://www.newsio.io/zh-TW/n/1 → newsio.io/zh-TW/n/1 (platforms still link it)."""
    return re.sub(r"^https?://(www\.)?", "", url).rstrip("/")


# Newsio's English site has no language prefix (hreflang="en" is https://newsio.io/): the English
# article page is newsio.io/n/<id>, the Chinese one newsio.io/zh-TW/n/<id>. newsio.io/en/n/<id>
# is a 404, but posts made before 2026-12-16 link it, so it still counts as cited (and is fixed).
_NEWSIO_PAGE = re.compile(r"^(https?://(?:www\.)?newsio\.io/)(?:(?:zh-TW|en)/)?n/", re.I)
_BROKEN_EN_LINK = re.compile(r"\b((?:https?://)?(?:www\.)?newsio\.io/)en/n/", re.I)


def link_for(reference: Reference, language: str = "zh") -> str:
    """The article page in the post's language: English posts link Newsio's English page."""
    if language == "en":
        return _NEWSIO_PAGE.sub(r"\1n/", reference.url)
    return reference.url


def fix_newsio_links(text: str | None) -> str | None:
    """newsio.io/en/n/<id> (a 404, written by older versions) → newsio.io/n/<id>."""
    return _BROKEN_EN_LINK.sub(r"\1n/", text) if text else text


def cites(text: str, reference: Reference) -> bool:
    """Whether the text already carries the article address (any language version of the page)."""
    urls = {reference.url, *(_NEWSIO_PAGE.sub(rf"\1{p}n/", reference.url) for p in ("", "zh-TW/", "en/"))}
    return any(u in text or display_url(u) in text for u in urls)


def impact_line(reference: Reference, language: str = "zh") -> str | None:
    level = reference.impact_level
    if not level:
        return None
    if language == "both":
        return "\n".join(IMPACT_LINE[k].format(n=level) for k in ("zh", "en"))
    return IMPACT_LINE.get(language, IMPACT_LINE["zh"]).format(n=level)


def detail_line(reference: Reference, language: str = "zh") -> str:
    return f"{DETAIL_HEAD.get(language, DETAIL_HEAD['zh'])}{display_url(link_for(reference, language))}"


def source_block(reference: Reference, language: str = "zh", link: bool = True, impact: bool = True) -> str:
    lines = [SOURCE_DIVIDER]
    if impact and (line := impact_line(reference, language)):
        lines.append(line)
    if link:
        lines.append(detail_line(reference, language))
    return "\n".join(lines) if len(lines) > 1 else ""


# Phrases the model may still write despite the prompt; removed from generated copy.
_BANNED_CITES = [
    re.compile(r"(根據|依據)\s*Newsio\s*的?\s*(報導|新聞|消息)\s*(指出|顯示)?\s*[，,、：:]?\s*"),
    re.compile(r"\b(according to|as reported by|per)\s+Newsio\b('s)?(\s+(report|story|article))?\s*[,:]?\s*", re.I),
    re.compile(r"(📰\s*)?引用來源\s*[｜|：:]\s*Newsio\s*"),
]


def scrub_citations(text: str | None) -> str | None:
    if not text:
        return text
    for pattern in _BANNED_CITES:
        text = pattern.sub("", text)
    return fix_newsio_links(text)


def with_source(text: str, reference: Reference | None, limit: int | None = None, language: str = "zh", link: bool = True) -> str:
    """Append the end block (once) so readers can check the story. When it does not fit `limit`,
    the impact line is dropped first; if the link alone still does not fit, the body is shortened
    (Newsio's terms: a post using its story must link it)."""
    text = scrub_citations(text)
    if not reference or not text:
        return text
    if cites(text, reference):
        return text
    body, tags = split_hashtags(text.rstrip())

    def joined(body: str, block: str) -> str:
        return f"{body}\n\n{block}" + (f"\n\n{tags}" if tags else "")

    block = ""
    for impact in (True, False):
        block = source_block(reference, language, link, impact)
        if not block:
            continue
        out = joined(body, block)
        if limit is None or len(out) <= limit:
            return out
    if not block:
        return text
    room = limit - (len(joined("", block)))
    short = shorten(body, room)
    return joined(short, block) if short else text


_SENTENCE_END = re.compile(r"[。！？!?…]|\.(?=\s)|\n")


def shorten(body: str, room: int) -> str:
    """The longest start of `body` within `room` characters, cut after a sentence where possible."""
    if room <= 0:
        return ""
    if len(body) <= room:
        return body
    head = body[: room - 1]
    ends = [m.end() for m in _SENTENCE_END.finditer(head)]
    if ends and ends[-1] >= room // 2:
        return head[: ends[-1]].rstrip()
    return head.rstrip() + "…"


_BLOCK_HEADS = (*IMPACT_LINE.values(), *DETAIL_HEAD.values())
_BLOCK_STARTS = tuple(h.split("{", 1)[0] for h in _BLOCK_HEADS)


def _block_line(line: str) -> bool:
    return line.startswith(_BLOCK_STARTS) and "newsio" in line.lower()


def strip_source_block(text: str | None) -> str | None:
    """The text without the end block (「—」 then the Newsio rating / 詳情可見 lines, in any
    language), keeping the hashtags that follow it. Used when a model rewrote a caption."""
    if not text:
        return text
    lines = text.split("\n")
    out: list[str] = []
    i = 0
    while i < len(lines):
        if lines[i].strip() == SOURCE_DIVIDER and i + 1 < len(lines) and _block_line(lines[i + 1]):
            i += 1
            while i < len(lines) and _block_line(lines[i]):
                i += 1
            continue
        if _block_line(lines[i]):  # a block line the model kept without its divider
            i += 1
            continue
        out.append(lines[i])
        i += 1
    return re.sub(r"\n{3,}", "\n\n", "\n".join(out)).strip()


def reattach_source(new: str, current: str, reference: Reference | None, limit: int | None, language: str) -> str:
    """AI 微調 rewrites whole captions and the model may drop or reword the end block: put the
    standard block back (in the post's language) when the caption had one before."""
    new = scrub_citations(new)
    if not reference or not new or not cites(current or "", reference):
        return new
    return with_source(strip_source_block(new), reference, limit, language)


_TAG_LINE = re.compile(r"^\s*(#[^\s#]+\s*)+$")


def split_hashtags(text: str) -> tuple[str, str]:
    """Body and the trailing hashtag-only lines, so the citation goes above the hashtags."""
    lines = text.split("\n")
    cut = len(lines)
    while cut > 1 and (_TAG_LINE.match(lines[cut - 1]) or (not lines[cut - 1].strip() and cut < len(lines))):
        cut -= 1
    body, tags = "\n".join(lines[:cut]).rstrip(), "\n".join(lines[cut:]).strip()
    return (body, tags) if body else (text, "")


def version_entry(changes: dict, mode: str | None) -> dict:
    return {
        "id": uuid.uuid4().hex,
        "created_at": now_iso(),
        "mode": mode,
        "title": changes["title"],
        "caption_threads": changes["caption_threads"],
        "caption_instagram": changes["caption_instagram"],
        "caption_linkedin": changes.get("caption_linkedin"),
        "canvas_json": changes["canvas_json"],
    }


VERSIONED_FIELDS = ("title", "caption_threads", "caption_instagram", "caption_linkedin")


def manual_edit_version(post: dict, versions: list[dict]) -> dict | None:
    """The post as the user left it, when that differs from the last AI version (they edited it)."""
    if not post.get("caption_threads"):
        return None  # first generation: nothing written yet
    last = versions[-1] if versions else {}
    if all((post.get(f) or "") == (last.get(f) or "") for f in VERSIONED_FIELDS):
        return None
    return version_entry(
        {
            "title": post.get("title"),
            "caption_threads": post.get("caption_threads"),
            "caption_instagram": post.get("caption_instagram"),
            "caption_linkedin": post.get("caption_linkedin"),
            "canvas_json": post.get("canvas_json"),
        },
        "manual",
    )


def make_picture(services, user_id: str, post_id: str, candidate: Candidate, design_choice: dict, step) -> tuple[str, dict]:
    """Step C. Returns (background URL, picture info for the canvas)."""
    repo, ai = services.repo, services.ai
    layout = design.LAYOUTS[design_choice["layout"]]
    scheme = design.COLOR_SCHEMES[design_choice["style"]]
    if design_choice.get("template_id"):
        # the user's own background: no AI image, reuse the stored template file
        url = design_choice["template_url"]
        repo.add_image(post_id, "template", design_choice.get("template_path") or "", url)
        return url, {"mode": "template"}

    note = design_choice.get("template_note")  # the chosen template was deleted: AI background instead
    mode = design_choice.get("image_mode") or "ai"
    reference = Reference.model_validate(design_choice["reference"]) if design_choice.get("reference") else None
    if mode in ("photo", "blend") and reference and reference.image_url:
        try:
            photo = fetch_picture(services.fetcher, reference.image_url)
            step("image")
            path = image_path(user_id, post_id, "jpg")
            photo_url = services.storage.upload(path, photo, "image/jpeg")
            repo.add_image(post_id, "reference", path, photo_url)
            language = design_choice.get("language") or "zh"
            info = {"mode": "photo", "credit": credit_of(reference, language)}
            if mode == "blend":
                blended = ai.blend(candidate, design_choice["visual_style"], layout, scheme, photo)
                step("image")
                if blended is None:
                    info["note"] = "沒有設定圖片模型（FAL_API_KEY），直接使用新聞原圖"
                    return photo_url, info
                path = image_path(user_id, post_id, "png")
                url = services.storage.upload(path, blended, "image/png")
                repo.add_image(post_id, "generated", path, url)
                return url, {"mode": "blend", "credit": f"{credit_of(reference, language)}（AI 融合）"}
            return photo_url, info
        except ResearchError as exc:
            log.warning("reference picture unusable for post %s: %s", post_id, exc)
            note = f"新聞圖片無法使用，已改用 AI 底圖（{exc}）"
            mode = "ai"
    elif mode in ("photo", "blend"):
        note = "這則參考資料沒有圖片，已改用 AI 底圖"
        mode = "ai"

    png = ai.image(candidate, design_choice["visual_style"], layout, scheme)
    step("image")  # the picture can take a while: stop here if the user gave up waiting
    path = image_path(user_id, post_id, "png")
    url = services.storage.upload(path, png, "image/png")
    repo.add_image(post_id, "generated", path, url)
    return url, {"mode": mode, "note": note}


def run_generation(
    services,
    user_id: str,
    post_id: str,
    design_choice: dict,
    mode: str | None = None,
    token: str | None = None,
) -> None:
    repo = services.repo
    hub = services.progress
    token = token or hub.start(post_id)
    post = repo.get_post(user_id, post_id)
    if not post or post["status"] != Status.GENERATING:
        hub.finish(post_id, token)
        return

    # Progress also goes to posts.generation_progress, so a stream served by another instance (AWS
    # Lambda runs this job apart from the browser's SSE request) can show the steps as they happen.
    persist = repo.supports_generation_progress()
    live = {"stage": "copy", "threads": ""}
    last_write = [0.0]

    def save_progress() -> None:
        if not persist:
            return
        last_write[0] = time.monotonic()
        try:
            row = repo.update_post(user_id, post_id, {"generation_progress": dict(live)}, expected={Status.GENERATING})
        except Exception as exc:  # noqa: BLE001 - progress is a nicety; the generation goes on
            log.warning("could not save generation progress for post %s: %s", post_id, exc)
            return
        if row is None:  # 「停止」 on another instance moved the post out of generating
            raise Cancelled()

    def step(stage: str) -> None:
        hub.update(post_id, token, stage=stage)
        live["stage"] = stage
        save_progress()

    def on_text(raw: str) -> None:
        live["threads"] = partial_field(raw, "threads")
        hub.update(post_id, token, threads=live["threads"])
        if time.monotonic() - last_write[0] >= PROGRESS_WRITE_SECONDS:
            save_progress()

    try:
        candidate = Candidate.model_validate(post["selected_prompt"])
        layout = design.LAYOUTS[design_choice["layout"]]
        scheme = design.COLOR_SCHEMES[design_choice["style"]]
        reference = Reference.model_validate(design_choice["reference"]) if design_choice.get("reference") else None
        language = design_choice.get("language") or "zh"
        ai = services.ai

        step("copy")
        captions = ai.captions(
            post["goal"], post.get("tone"), post.get("audience"), candidate, mode, on_text,
            reference=reference, language=language,
        )
        hub.update(post_id, token, threads=captions.threads)
        live["threads"] = captions.threads
        step("card")
        texts = [t.model_dump() for t in ai.card_texts(candidate, layout, scheme, language)]
        step("image")
        url, picture = make_picture(services, user_id, post_id, candidate, design_choice, step)
        step("save")

        headline = next((t["text"] for t in texts if t["textType"] == "headline"), candidate.title)
        linkedin = captions.linkedin.strip() or captions.instagram
        changes = {
            "status": Status.EDITING.value,
            "title": headline,
            "caption_threads": with_source(captions.threads, reference, THREADS_MAX_CHARS, language),
            # Instagram links are not clickable, but the address is still readable there
            "caption_instagram": with_source(captions.instagram, reference, INSTAGRAM_MAX_CHARS, language),
            "caption_linkedin": with_source(linkedin, reference, language=language),
            "canvas_json": build_canvas(design_choice, url, texts, picture),
            "generation_error": None,
        }
        if persist:
            changes["generation_progress"] = None
        versions = list(post.get("versions") or [])
        if manual := manual_edit_version(post, versions):
            versions.append(manual)  # keep the user's hand-edited copy; a rewrite must not lose it
        versions = versions[-(MAX_VERSIONS - 1) :]
        changes["versions"] = [*versions, version_entry(changes, mode)]
        repo.update_post(user_id, post_id, changes, expected={Status.GENERATING})
    except Cancelled:
        log.info("generation for post %s was stopped", post_id)
    except Exception as exc:  # noqa: BLE001 - every failure must land in generation_failed
        log.exception("generation failed for post %s", post_id)
        repo.update_post(
            user_id,
            post_id,
            {
                "status": Status.GENERATION_FAILED.value,
                "generation_error": str(exc)[:500],
                **({"generation_progress": None} if persist else {}),
            },
            expected={Status.GENERATING},
        )
    finally:
        hub.finish(post_id, token)
