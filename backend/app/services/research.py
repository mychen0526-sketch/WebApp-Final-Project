"""趨勢情報: news search, and downloading the picture a post uses.

Backends (SEARCH_BACKEND):
- newsio — Newsio Partner API (needs NEWSIO_API_KEY), see services/newsio.py. Newsio's own
           headlines and summaries, credited "Newsio"; no pictures, no article-page reads.
- mock   — fixed demo results, no network (tests, MOCK_AI).
- off    — search disabled.

The Tavily and Bing News RSS fallbacks were removed on 2026-11-29: they showed publishers'
share pictures (copyright risk) and Bing's terms only allow displaying results. Pictures now
come only from keyword stock photos (services/pictures.py).

The picture is downloaded only when a post actually uses it (`fetch_picture`), and is then
normalized to a 1080×1080 JPEG so every platform accepts it and the canvas can export it.
"""
import html
import io
import logging
import re
from typing import Protocol

from ..schemas import Reference
from .webfetch import FetchError, Fetcher, sniff_image

log = logging.getLogger(__name__)

PICTURE_BYTES = 12 * 1024 * 1024
PICTURE_SIZE = 1080
MIN_PICTURE_SIDE = 320


class ResearchError(RuntimeError):
    pass


class Research(Protocol):
    name: str

    def search(self, query: str, limit: int = 8) -> list[Reference]: ...


def _clip(text: str, size: int) -> str:
    text = re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", text or ""))).strip()
    return text if len(text) <= size else text[: size - 1] + "…"


class MockResearch:
    name = "mock"

    def search(self, query, limit=8):
        topic = query.strip()[:30]
        rows = [
            ("生成式 AI 加速企業產品開發", "示範新聞網", "整理企業如何用生成式 AI 加快開發、設計與業務流程。"),
            ("AI Agent 在新創的應用機會", "示範科技報", "Agent 技術如何幫中小型團隊擴大交付能力。"),
            ("2026 科技新創產業趨勢觀察", "示範市場研究", "市場轉向速度、AI 商業化與小團隊策略。"),
        ]
        return [
            Reference(
                title=f"{title}：{topic}",
                url=f"https://example.com/news/{index}",
                source=source,
                published="2026-11-18",
                summary=summary,
                image_url=f"https://picsum.photos/seed/orbit{index}/1200/800",
            )
            for index, (title, source, summary) in enumerate(rows[:limit], start=1)
        ]


def build_research(settings) -> Research | None:
    mode = settings.search_mode
    if mode == "mock":
        return MockResearch()
    if mode != "newsio":
        if mode != "off":
            log.warning("SEARCH_BACKEND=%s is not supported (only newsio / mock / off): news search is off", mode)
        return None
    if not settings.newsio_api_key:
        log.warning("NEWSIO_API_KEY is empty: news search is off")
        return None
    from .newsio import NewsioClient, NewsioResearch

    client = NewsioClient(settings.newsio_api_key, settings.newsio_base_url)
    sandbox = settings.newsio_api_key.startswith("nk_test_")  # §5: max 10 per call, 30 days of history
    return NewsioResearch(client, settings.newsio_lang, settings.newsio_days, 10 if sandbox else 100, 29 if sandbox else 0)


# ---------------------------------------------------------------- the picture itself
def normalize_picture(data: bytes, size: int = PICTURE_SIZE) -> bytes:
    """Any JPEG/PNG/WebP → centre-cropped size×size RGB JPEG."""
    from PIL import Image, ImageOps, UnidentifiedImageError

    if not sniff_image(data):
        raise ResearchError("這不是 JPEG / PNG / WebP 圖片")
    try:
        with Image.open(io.BytesIO(data)) as img:
            img = ImageOps.exif_transpose(img)
            if min(img.size) < MIN_PICTURE_SIDE:
                raise ResearchError(f"圖片太小（{img.size[0]}×{img.size[1]}），至少要 {MIN_PICTURE_SIDE} px")
            img = ImageOps.fit(img.convert("RGB"), (size, size), Image.Resampling.LANCZOS, centering=(0.5, 0.42))
            out = io.BytesIO()
            img.save(out, "JPEG", quality=88, optimize=True)
            return out.getvalue()
    except (UnidentifiedImageError, OSError) as exc:
        raise ResearchError(f"圖片無法讀取：{exc}") from exc


def fetch_picture(fetcher: Fetcher, url: str) -> bytes:
    try:
        got = fetcher.get(url, PICTURE_BYTES, accept=("image/", "application/octet-stream", "binary/octet-stream"))
    except FetchError as exc:
        raise ResearchError(f"下載新聞圖片失敗：{exc}") from exc
    return normalize_picture(got.data)
