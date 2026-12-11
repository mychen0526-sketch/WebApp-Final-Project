import json

import httpx
import pytest

from app.schemas import Reference
from app.services import design
from app.services.images import FluxImageAI
from app.services.platforms import linkedin as li
from app.services.research import normalize_picture
from app.services.webfetch import FetchError, SafeFetcher

from .conftest import PNG, CANDIDATE, FakeFetcher, connect, create_post, export_card, jpeg_bytes, to_approved

PHOTO = "https://news.example.com/lead.jpg"
REFERENCE = {
    "title": "AI 新創拚 90 天拿下付費案",
    "url": "https://news.example.com/story/1",
    "source": "示範新聞網",
    "summary": "AI 新創可用 90 天完成客戶願意付費的應用。",
    "image_url": PHOTO,
}


# ---------------------------------------------------------------- LinkedIn
def test_little_text_escapes_reserved_and_keeps_hashtags():
    text = "新功能 (beta) 上線 @團隊 #AI #產業趨勢\n價格 [待定] a_b"
    out = li.little_text(text)
    assert "\\(beta\\)" in out and "\\@團隊" in out and "\\[待定\\]" in out and "a\\_b" in out
    assert "{hashtag|\\#|AI}" in out and "{hashtag|\\#|產業趨勢}" in out
    assert li.little_text("C# 很好") == "C\\# 很好"  # not a hashtag: no space before #


def test_linkedin_publish_uploads_image_then_posts(monkeypatch):
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append((request.method, str(request.url)))
        if request.url.path == "/rest/images":
            assert request.headers["LinkedIn-Version"] == "202605"
            body = json.loads(request.content)
            assert body["initializeUploadRequest"]["owner"] == "urn:li:person:abc"
            return httpx.Response(200, json={"value": {"uploadUrl": "https://upload.example.com/u", "image": "urn:li:image:9"}})
        if request.url.host == "upload.example.com":
            assert request.content == PNG and request.headers["content-type"] == "image/png"
            return httpx.Response(201)
        if request.url.path == "/rest/posts":
            body = json.loads(request.content)
            assert body["author"] == "urn:li:person:abc"
            assert body["content"]["media"]["id"] == "urn:li:image:9"
            assert "{hashtag|\\#|AI}" in body["commentary"]
            return httpx.Response(201, headers={"x-restli-id": "urn:li:share:123"})
        return httpx.Response(404)

    real_client = httpx.Client
    monkeypatch.setattr(li.httpx, "Client", lambda **kw: real_client(transport=httpx.MockTransport(handler), **kw))
    fetcher = FakeFetcher()
    fetcher.add("https://cdn.example.com/card.png", PNG, "image/png")
    publisher = li.LinkedInPublisher("id", "secret", "http://cb", fetcher=fetcher)
    result = publisher.publish(
        {"platform_user_id": "abc", "access_token": "tok"}, "第一行\n#AI", "https://cdn.example.com/card.png"
    )
    assert result.external_post_id == "urn:li:share:123"
    assert result.permalink == "https://www.linkedin.com/feed/update/urn:li:share:123/"
    assert [m for m, _ in seen] == ["POST", "PUT", "POST"]
    assert fetcher.calls == ["https://cdn.example.com/card.png"]  # downloaded via the SSRF-safe fetcher


def test_linkedin_publish_error_message(monkeypatch):
    def handler(request):
        return httpx.Response(422, json={"message": "Content is a duplicate", "status": 422})

    real_client = httpx.Client
    monkeypatch.setattr(li.httpx, "Client", lambda **kw: real_client(transport=httpx.MockTransport(handler), **kw))
    with pytest.raises(li.PublishError, match="duplicate"):
        li.LinkedInPublisher("id", "s", "cb").publish({"platform_user_id": "a", "access_token": "t"}, "hi", None)


def test_linkedin_authorize_url_scopes():
    url = li.LinkedInPublisher("cid", "s", "http://127.0.0.1:8000/api/accounts/linkedin/callback").authorize_url("st")
    assert url.startswith(li.AUTH_URL) and "w_member_social" in url and "openid" in url and "state=st" in url


def test_accounts_include_linkedin(client):
    rows = {a["platform"]: a for a in client.get("/api/accounts").json()}
    assert set(rows) == {"threads", "instagram", "linkedin"}
    connect(client, "linkedin")
    assert {a["platform"]: a for a in client.get("/api/accounts").json()}["linkedin"]["connected"]


def test_generation_writes_linkedin_caption(client):
    post = create_post(client)
    assert post["caption_linkedin"] and "#AI" in post["caption_linkedin"]
    assert post["versions"][-1]["caption_linkedin"] == post["caption_linkedin"]


def test_publish_to_linkedin_uses_its_caption(client, services):
    post = to_approved(client, ("linkedin",))
    client.post(f"/api/posts/{post['id']}/publish")
    done = client.get(f"/api/posts/{post['id']}").json()
    assert done["status"] == "published"
    pub = done["publications"][0]
    assert pub["platform"] == "linkedin" and "linkedin.com/feed/update" in pub["permalink"]
    call = services.publishers["linkedin"].calls[0]
    assert call["caption"] == done["caption_linkedin"] and call["image_url"]


def test_submit_blocks_long_linkedin_caption(client):
    connect(client, "linkedin")
    post = create_post(client)
    client.patch(f"/api/posts/{post['id']}", json={"caption_linkedin": "字" * 3001})
    resp = client.post(f"/api/posts/{post['id']}/submit", json={"platforms": ["linkedin"]})
    assert resp.status_code == 422 and "LinkedIn" in resp.json()["message"]


def test_sensitive_word_in_linkedin_caption_blocks_publish(client):
    post = to_approved(client, ("linkedin",))
    client.post(f"/api/posts/{post['id']}/reject")
    client.patch(f"/api/posts/{post['id']}", json={"caption_linkedin": "這是未公開產品的消息"})
    export_card(client, post["id"])
    # caught as early as submit now, with the word that matched
    resp = client.post(f"/api/posts/{post['id']}/submit", json={"platforms": ["linkedin"]})
    assert resp.status_code == 422 and resp.json()["code"] == "sensitive_content"
    assert resp.json()["detail"]["detected"] == ["未公開產品"]


# ---------------------------------------------------------------- research
def test_research_endpoint_returns_articles_with_pictures(client):
    resp = client.post("/api/research", json={"query": "AI 新創"})
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["backend"] == "mock" and body["with_images"] == len(body["results"]) == 3
    assert all(r["image_url"].startswith("https://") for r in body["results"])


def test_research_requires_query(client):
    assert client.post("/api/research", json={"query": "   "}).status_code == 422


def test_safe_fetcher_does_not_offer_alpn():
    # httpcore calls set_alpn_protocols(["http/1.1"]) on every connection; Bing answers that
    # TLS fingerprint with an empty / off-topic news feed, so the fetcher must ignore it.
    ctx = SafeFetcher()._tls
    ctx.set_alpn_protocols(["http/1.1"])
    assert ctx.verify_mode.name == "CERT_REQUIRED" and ctx.check_hostname


def test_safe_fetcher_refuses_private_addresses():
    fetcher = SafeFetcher(timeout=2)
    for url in ("http://127.0.0.1/admin", "http://169.254.169.254/latest/meta-data", "file:///etc/passwd", "http://10.0.0.5/", "http://[::1]/"):
        with pytest.raises(FetchError):
            fetcher.get(url, 1000)


def test_normalize_picture_crops_square_jpeg():
    from io import BytesIO

    from PIL import Image

    out = normalize_picture(jpeg_bytes(1600, 900))
    with Image.open(BytesIO(out)) as img:
        assert img.size == (1080, 1080) and img.format == "JPEG"
    with pytest.raises(Exception, match="太小"):
        normalize_picture(jpeg_bytes(200, 120))


# ---------------------------------------------------------------- real pictures on the card
def test_photo_mode_uses_news_picture_and_credits_it(client, services):
    services.fetcher.add(PHOTO, jpeg_bytes())
    post = create_post(client, reference=REFERENCE, image_mode="photo")
    assert post["status"] == "editing", post.get("generation_error")
    canvas = post["canvas_json"]
    assert canvas["image_mode"] == "photo" and canvas["credit"] == "圖片來源：示範新聞網"
    assert canvas["reference"]["url"] == REFERENCE["url"]
    sources = [i["source"] for i in post["images"]]
    assert sources == ["reference"] and canvas["image"]["url"] == post["images"][0]["public_url"]
    # the article is linked so readers can check it
    link = "—\n詳情可見 " + REFERENCE["url"].removeprefix("https://")
    assert link in post["caption_linkedin"] and "引用來源" not in post["caption_linkedin"]
    assert link in post["caption_threads"] and len(post["caption_threads"]) <= 500
    assert link in post["caption_instagram"] and "根據" not in post["caption_instagram"]


def test_unreachable_picture_falls_back_to_ai_background(client):
    post = create_post(client, reference=REFERENCE, image_mode="photo")  # FakeFetcher → 404
    canvas = post["canvas_json"]
    assert post["status"] == "editing"
    assert canvas["image_mode"] == "ai" and "改用 AI 底圖" in canvas["image_note"]
    assert [i["source"] for i in post["images"]] == ["generated"]


def test_blend_without_image_model_keeps_photo(client, services):
    services.fetcher.add(PHOTO, jpeg_bytes())
    post = create_post(client, reference=REFERENCE, image_mode="blend")
    canvas = post["canvas_json"]
    assert canvas["image_mode"] == "photo" and "FAL_API_KEY" in canvas["image_note"]


def test_blend_with_image_model(client, services):
    class FakeFal:
        def __init__(self):
            self.prompts = []

        def generate(self, prompt):
            return b"\x89PNG\r\n\x1a\nAI"

        def blend(self, prompt, photo):
            self.prompts.append(prompt)
            assert photo.startswith(b"\xff\xd8\xff")
            return b"\x89PNG\r\n\x1a\nBLEND"

    fal = FakeFal()
    services.ai = FluxImageAI(services.ai, fal)
    services.fetcher.add(PHOTO, jpeg_bytes())
    post = create_post(client, reference=REFERENCE, image_mode="blend")
    canvas = post["canvas_json"]
    assert canvas["image_mode"] == "blend" and canvas["credit"].endswith("（AI 融合）")
    assert [i["source"] for i in post["images"]] == ["reference", "generated"]
    assert "news photograph" in fal.prompts[0]


def test_reference_kept_on_regenerate_and_dropped_with_null(client, services):
    services.fetcher.add(PHOTO, jpeg_bytes())
    post = create_post(client, reference=REFERENCE, image_mode="photo")
    client.post(f"/api/posts/{post['id']}/generate", json={"mode": "short"})
    again = client.get(f"/api/posts/{post['id']}").json()
    assert again["canvas_json"]["image_mode"] == "photo" and again["canvas_json"]["reference"]["title"] == REFERENCE["title"]
    client.post(f"/api/posts/{post['id']}/generate", json={"reference": None})
    dropped = client.get(f"/api/posts/{post['id']}").json()
    assert dropped["canvas_json"]["image_mode"] == "ai" and dropped["canvas_json"]["reference"] is None


def test_reference_rejects_non_http_urls(client):
    bad = {**REFERENCE, "image_url": "file:///etc/passwd"}
    body = {"goal": "x", "selected": CANDIDATE, "reference": bad}
    assert client.post("/api/posts", json=body).status_code == 422


def test_resolve_ignores_image_mode_without_reference():
    assert design.resolve(None, None, None, "photo", None)["image_mode"] == "ai"
    ref = Reference.model_validate(REFERENCE).model_dump()
    assert design.resolve(None, None, None, None, ref)["image_mode"] == "photo"


def test_sensitive_word_in_card_subtitle_blocks_submit(client):
    """圖卡副標 lives in canvas_json.ui (there may be no highlight element to copy it into)."""
    connect(client, "threads")
    post = create_post(client)
    canvas = dict(post.get("canvas_json") or {})
    canvas["texts"] = [t for t in canvas.get("texts") or [] if t.get("textType") != "highlight"]
    canvas["ui"] = {"title": post["title"], "subtitle": "下一季的未公開產品", "font": 30}
    client.patch(f"/api/posts/{post['id']}", json={"canvas_json": canvas})
    export_card(client, post["id"])
    resp = client.post(f"/api/posts/{post['id']}/submit", json={"platforms": ["threads"]})
    assert resp.status_code == 422 and resp.json()["detail"]["detected"] == ["未公開產品"]
