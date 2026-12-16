"""Newsio Partner API backend: request shape, mapping, errors, takedown sync (no network)."""
from datetime import datetime, timezone

import httpx
import pytest

from app.config import Settings
from app.services.newsio import (
    TAKEDOWN_NOTE,
    NewsioClient,
    NewsioResearch,
    article_id,
    sync_takedowns,
)
from app.services.research import ResearchError, build_research

from .conftest import USER, create_post

KEY = "nk_test_" + "a" * 48
NEWS_ID = "dadb953c-302d-437d-af07-adb24652d866"
ROW = {
    "id": NEWS_ID,
    "url": f"https://newsio.io/zh-TW/n/{NEWS_ID}",
    "lang": "zh-TW",
    "kind": "official",
    "headline": "台灣團隊推出可本地運行的高能效 AI 晶片",
    "summary": ["國立臺灣大學團隊打造兩代 Transformer 晶片。", "第一代晶片能量效率達每瓦 99.2 兆次運算。"],
    "published_at": "2026-11-25T03:00:00+00:00",
    "sectors": ["semiconductor", "genai"],
    "event": {"type": "science.research", "status": "happened"},
    "entities": [],
    "timeline_ids": [],
    "attribution": "Newsio",
    "analysis": {"label": "Newsio 分析", "impact": {"level": 4, "basis": "estimate"}, "hook": "不能出現在文案"},
}
IMPACT = "Newsio 評級這份報導為第 4 級影響力等級（共 6 級）"
DETAIL = f"詳情可見 newsio.io/zh-TW/n/{NEWS_ID}"


def make_client(handler, sleeps=None):
    return NewsioClient(KEY, transport=httpx.MockTransport(handler), sleep=(sleeps.append if sleeps is not None else lambda s: None))


def ok(data, cursor=None):
    return httpx.Response(200, json={"data": data, "meta": {"count": len(data), "next_cursor": cursor}})


def test_search_sends_key_in_header_only_and_documented_params():
    seen = []

    def handler(request):
        seen.append(request)
        return ok([ROW])

    refs = NewsioResearch(make_client(handler)).search("  台積電 ", 8)
    req = seen[0]
    assert req.url.path == "/v1/search" and req.headers["Authorization"] == f"Bearer {KEY}"
    assert KEY not in str(req.url)  # §3: never in the URL
    params = dict(req.url.params)
    assert set(params) == {"q", "lang", "sortby", "max", "fields", "from"}  # §6: unknown params are a 400
    assert params["q"] == "台積電" and params["lang"] == "zh-TW" and params["fields"] == "analysis"
    assert params["from"].endswith("Z")
    assert len(refs) == 1
    ref = refs[0]
    assert ref.title == ROW["headline"] and ref.url == ROW["url"] and ref.source == "Newsio"
    assert ref.published == "2026-11-25" and ref.image_url is None
    assert "兩代 Transformer" in ref.summary and "99.2" in ref.summary


def test_search_caps_max_to_plan_and_falls_back_to_all_history_when_recent_is_empty():
    seen = []

    def handler(request):
        seen.append(dict(request.url.params))
        return ok([]) if "from" in request.url.params else ok([ROW])

    refs = NewsioResearch(make_client(handler), plan_max=10).search("old topic", 12)
    assert [("from" in p) for p in seen] == [True, False] and seen[0]["max"] == "10"
    assert len(refs) == 1


def test_sandbox_stays_inside_its_history_and_does_not_fall_back():
    seen = []

    def handler(request):
        seen.append(dict(request.url.params))
        return ok([])

    research = NewsioResearch(make_client(handler), days=90, plan_max=10, plan_days=29)
    assert research.days == 29 and research.search("x", 5) == []
    assert len(seen) == 1
    start = datetime.fromisoformat(seen[0]["from"].replace("Z", "+00:00"))
    assert (datetime.now(timezone.utc) - start).days <= 29
    assert NewsioResearch(make_client(handler), days=0, plan_days=29).days == 29


def test_rows_without_headline_or_https_url_are_skipped():
    bad = [{**ROW, "headline": ""}, {**ROW, "url": "javascript:alert(1)"}, ROW, ROW]
    refs = NewsioResearch(make_client(lambda r: ok(bad))).search("AI", 8)
    assert [r.url for r in refs] == [ROW["url"]]


def test_429_short_retry_after_is_retried_once():
    calls, sleeps = [], []

    def handler(request):
        calls.append(1)
        if len(calls) == 1:
            return httpx.Response(429, headers={"Retry-After": "2"}, json={"error": {"code": "rate_limited"}})
        return ok([ROW])

    assert len(NewsioResearch(make_client(handler, sleeps)).search("AI", 3)) == 1
    assert sleeps == [2]


@pytest.mark.parametrize(
    ("status", "body", "words"),
    [
        (429, {"error": {"code": "rate_limited"}}, "秒後再試"),
        (401, {"error": {"code": "invalid_key"}}, "金鑰"),
        (403, {"error": {"code": "scope_missing"}}, "金鑰"),
        (400, {"error": {"code": "query_too_long"}}, "200 字"),
        (403, {"error": {"code": "history_out_of_plan"}}, "NEWSIO_DAYS"),
        (400, {"error": {"code": "invalid_parameter", "message": "Unknown parameter"}}, "換個寫法"),
        (500, {"error": {"code": "internal_error"}}, "稍後再試"),
        (503, {"error": {"code": "unavailable"}}, "換個關鍵字"),
    ],
)
def test_errors_become_chinese_messages(status, body, words):
    headers = {"Retry-After": "60"} if status == 429 else {}
    with pytest.raises(ResearchError) as info:
        NewsioResearch(make_client(lambda r: httpx.Response(status, headers=headers, json=body))).search("AI", 3)
    assert words in str(info.value) and KEY not in str(info.value)


def test_query_timeout_503_is_not_retried():
    calls, sleeps = [], []

    def handler(request):
        calls.append(1)
        return httpx.Response(503, json={"error": {"code": "unavailable"}})

    with pytest.raises(ResearchError, match="逾時"):
        NewsioResearch(make_client(handler, sleeps), days=0).search("AI", 3)
    assert len(calls) == 1 and sleeps == []


def test_other_503_is_still_retried_once():
    calls, sleeps = [], []

    def handler(request):
        calls.append(1)
        return httpx.Response(503, json={"error": {"code": "maintenance"}}) if len(calls) == 1 else ok([ROW])

    assert len(NewsioResearch(make_client(handler, sleeps), days=0).search("AI", 3)) == 1
    assert len(calls) == 2 and sleeps == [2]


def test_all_history_fallback_timeout_returns_no_results():
    seen = []

    def handler(request):
        seen.append("from" in request.url.params)
        if "from" in request.url.params:
            return ok([])  # the recent search answers, with nothing
        return httpx.Response(503, json={"error": {"code": "unavailable"}})

    assert NewsioResearch(make_client(handler)).search("巴菲特過世", 8) == []
    assert seen == [True, False]  # one fallback request, no retry


def test_recent_search_failure_is_still_an_error():
    def handler(request):
        return httpx.Response(503, json={"error": {"code": "unavailable"}})

    with pytest.raises(ResearchError, match="逾時"):
        NewsioResearch(make_client(handler)).search("AI", 3)


def test_firewall_html_403_is_a_config_error():
    with pytest.raises(ResearchError, match="金鑰"):
        NewsioResearch(make_client(lambda r: httpx.Response(403, text="<html>Forbidden</html>"))).search("AI", 3)


def test_network_error_is_retried_then_reported():
    calls = []

    def handler(request):
        calls.append(1)
        raise httpx.ConnectError("down", request=request)

    with pytest.raises(ResearchError, match="稍後再試"):
        NewsioResearch(make_client(handler)).search("AI", 3)
    assert len(calls) == 2


def test_auto_uses_newsio_only():
    settings = Settings(_env_file=None, newsio_api_key=KEY, mock_ai=False)
    assert settings.search_mode == "newsio"
    research = build_research(settings)
    assert research.name == "newsio" and research.plan_max == 10 and research.days == 29  # nk_test_ = Sandbox
    # no Newsio key → search is off (the Tavily / Bing RSS fallbacks were removed)
    assert build_research(Settings(_env_file=None, mock_ai=False)) is None
    assert build_research(Settings(_env_file=None, search_backend="newsio", newsio_api_key="")) is None
    # old settings that named a removed backend turn search off instead of silently using it
    for old in ("tavily", "rss"):
        assert build_research(Settings(_env_file=None, search_backend=old, newsio_api_key=KEY, mock_ai=False)) is None
    assert build_research(Settings(_env_file=None, mock_ai=True)).name == "mock"


def test_research_endpoint_without_newsio_key(client, services):
    services.research = None
    resp = client.post("/api/research", json={"query": "AI"})
    assert resp.status_code == 503 and "NEWSIO_API_KEY" in resp.json()["message"]


def test_pictures_work_without_news_search():
    from app.services.pictures import build_pictures
    from app.services.pixabay import PixabayPictures

    assert isinstance(build_pictures(Settings(_env_file=None, mock_ai=False, pixabay_api_key="k")), PixabayPictures)
    assert build_pictures(Settings(_env_file=None, mock_ai=False, pixabay_api_key="k", search_backend="off")) is None


def test_research_endpoint_with_newsio(client, services):
    services.research = NewsioResearch(make_client(lambda r: ok([ROW])))
    body = client.post("/api/research", json={"query": "AI 晶片"}).json()
    assert body["backend"] == "newsio" and body["with_images"] == 0
    assert body["results"][0]["source"] == "Newsio"


def test_post_from_newsio_reference_credits_newsio_and_uses_ai_background(client):
    ref = NewsioResearch(make_client(lambda r: ok([ROW]))).search("AI", 1)[0].model_dump()
    post = create_post(client, reference=ref, image_mode="photo")  # no picture → AI background
    assert post["canvas_json"]["image_mode"] == "ai"
    assert f"—\n{IMPACT}\n{DETAIL}" in post["caption_linkedin"] and "https://newsio.io" not in post["caption_linkedin"]
    assert DETAIL in post["caption_threads"] and len(post["caption_threads"]) <= 500
    assert DETAIL in post["caption_instagram"]
    for caption in (post["caption_threads"], post["caption_instagram"], post["caption_linkedin"]):
        assert "引用來源" not in caption and "根據" not in caption and "不能出現在文案" not in caption


def test_article_id():
    assert article_id(ROW["url"]) == NEWS_ID
    assert article_id(f"https://newsio.io/n/{NEWS_ID.upper()}") == NEWS_ID
    assert article_id("https://example.com/news/1") is None and article_id(None) is None


def test_takedown_sync_removes_stored_copy_only_for_removed_articles(client, services):
    ref = NewsioResearch(make_client(lambda r: ok([ROW]))).search("AI", 1)[0].model_dump()
    other_id = "11111111-2222-3333-4444-555555555555"
    cited = create_post(client, reference=ref)
    kept = create_post(client, reference={**ref, "url": f"https://newsio.io/zh-TW/n/{other_id}"})
    plain = create_post(client)

    pages = {
        None: {"data": [{"id": NEWS_ID, "change": "removed", "at": "2026-11-27T01:00:00Z"}], "meta": {"next_cursor": "c2"}},
        "c2": {"data": [{"id": other_id, "change": "updated", "at": "2026-11-27T02:00:00Z"}], "meta": {"next_cursor": None}},
    }
    seen = []

    def handler(request):
        assert request.url.path == "/v1/changes"
        seen.append(dict(request.url.params))
        return httpx.Response(200, json=pages[request.url.params.get("cursor")])

    services.research = NewsioResearch(make_client(handler))
    now = datetime(2026, 11, 28, 0, 0, tzinfo=timezone.utc)
    assert sync_takedowns(services, now) == 1
    assert seen[0]["since"] == "2026-11-26T22:00:00Z" and seen[1]["cursor"] == "c2"

    full = client.get(f"/api/posts/{cited['id']}").json()
    after = full["canvas_json"]
    assert after["reference"] is None and after["reference_note"] == TAKEDOWN_NOTE
    assert all((v.get("canvas_json") or {}).get("reference") is None for v in full["versions"])
    assert client.get(f"/api/posts/{kept['id']}").json()["canvas_json"]["reference"]["url"].endswith(other_id)
    assert client.get(f"/api/posts/{plain['id']}").json()["canvas_json"].get("reference_note") is None
    assert sync_takedowns(services, now) == 0  # idempotent: the overlapping rerun changes nothing
    assert services.repo.get_post(USER, cited["id"])["canvas_json"]["reference"] is None


def test_takedown_sync_also_clears_saved_versions(client, services):
    ref = NewsioResearch(make_client(lambda r: ok([ROW]))).search("AI", 1)[0].model_dump()
    post = create_post(client, reference=ref)
    client.post(f"/api/posts/{post['id']}/generate", json={"reference": None})  # current canvas drops it
    before = client.get(f"/api/posts/{post['id']}").json()
    assert before["canvas_json"]["reference"] is None
    assert any((v.get("canvas_json") or {}).get("reference") for v in before["versions"])

    removed = {"data": [{"id": NEWS_ID, "change": "removed", "at": "2026-11-27T01:00:00Z"}], "meta": {"next_cursor": None}}
    services.research = NewsioResearch(make_client(lambda r: httpx.Response(200, json=removed)))
    assert sync_takedowns(services) == 1
    after = client.get(f"/api/posts/{post['id']}").json()
    assert all((v.get("canvas_json") or {}).get("reference") is None for v in after["versions"])
    assert after["canvas_json"].get("reference_note") is None  # the current canvas did not cite it


def test_takedown_sync_is_a_noop_without_newsio(services):
    assert sync_takedowns(services) == 0  # MockResearch in tests


# ---------------------------------------------------------------- citation block layout
def _ref(**kw):
    from app.schemas import Reference

    return Reference(title=kw.get("title", ROW["headline"]), url=ROW["url"], source="Newsio", impact_level=kw.get("impact_level"))


def test_citation_block_goes_above_trailing_hashtags():
    from app.services.generation import with_source

    out = with_source("正文第一段。\n\n#AI #半導體", _ref(impact_level=4))
    assert out == f"正文第一段。\n\n—\n{IMPACT}\n{DETAIL}\n\n#AI #半導體"
    assert with_source(out, _ref(impact_level=4)) == out  # never added twice


def test_citation_block_without_rating_keeps_the_link():
    from app.services.generation import with_source

    assert with_source("正文。", _ref()) == f"正文。\n\n—\n{DETAIL}"


def test_impact_level_only_from_valid_analysis():
    from app.services.newsio import to_reference

    assert to_reference(ROW).impact_level == 4
    for analysis in (None, {}, {"impact": {"level": None}}, {"impact": {"level": 9}}, {"impact": {"level": "4"}}):
        assert to_reference({**ROW, "analysis": analysis}).impact_level is None


def test_citation_block_shrinks_to_fit_threads_then_gives_up():
    from app.services.generation import with_source

    ref = _ref(impact_level=4)
    full = with_source("x" * 380, ref, 500)
    assert IMPACT in full and len(full) <= 500
    tight = with_source("x" * 420, ref, 500)
    assert IMPACT not in tight and DETAIL in tight and len(tight) <= 500
    # the link is required: when even the link-only block does not fit, the body is shortened
    body = "第一句話。" * 99
    short = with_source(body, ref, 500)
    assert DETAIL in short and IMPACT not in short and len(short) <= 500
    assert short.startswith("第一句話。") and short.split("\n\n—")[0].endswith("。")


def test_citation_in_english_and_without_link():
    from app.services.generation import with_source

    out = with_source("Body.", _ref(impact_level=4), language="en")
    assert "Newsio rates this story at impact level 4 of 6" in out and f"Details: newsio.io/n/{NEWS_ID}" in out
    assert "newsio.io" not in with_source("Body.", _ref(impact_level=4), link=False)


def test_banned_citation_phrases_are_removed():
    from app.services.generation import scrub_citations, with_source

    assert scrub_citations("根據 Newsio 報導，台積電擴產。") == "台積電擴產。"
    assert scrub_citations("According to Newsio, TSMC grows.") == "TSMC grows."
    assert "引用來源" not in with_source("📰 引用來源｜Newsio\n正文", _ref())
    for keep in ("論文要標清楚引用來源，避免抄襲。", "根據Newsio的資料庫，", "Super Newsio", "per Newsiox"):
        assert scrub_citations(keep) == keep


# ---------------------------------------------------------------- 找圖片: keyword stock photos (Pexels, optional)
PEXELS_PHOTO = {
    "id": 2014422,
    "url": "https://www.pexels.com/photo/brown-rocks-2014422/",
    "photographer": "Joey Farina",
    "photographer_url": "https://www.pexels.com/@joey",
    "alt": "Brown Rocks",
    "src": {
        "original": "https://images.pexels.com/photos/2014422/a.jpeg",
        "large2x": "https://images.pexels.com/photos/2014422/a.jpeg?w=940&h=650&dpr=2",
        "medium": "https://images.pexels.com/photos/2014422/a.jpeg?h=350",
    },
}


def test_pexels_search_request_and_mapping():
    from app.services.pexels import PexelsPictures

    seen = []

    def handler(request):
        seen.append(request)
        return httpx.Response(200, json={"photos": [PEXELS_PHOTO, {"url": "http://x", "src": {}}]})

    got = PexelsPictures("px-key", transport=httpx.MockTransport(handler)).search(" 半導體 晶片 ", 5)
    req = seen[0]
    assert req.headers["Authorization"] == "px-key" and "px-key" not in str(req.url)  # raw key, no Bearer
    assert dict(req.url.params) == {"query": "半導體 晶片", "per_page": "5", "orientation": "square", "locale": "zh-TW"}
    assert got == [{
        "image_url": PEXELS_PHOTO["src"]["large2x"],
        "thumb_url": PEXELS_PHOTO["src"]["medium"],
        "image_source": "Joey Farina · Pexels",
        "image_page": PEXELS_PHOTO["url"],
        "photographer": "Joey Farina",
        "photographer_url": "https://www.pexels.com/@joey",
        "alt": "Brown Rocks",
    }]


@pytest.mark.parametrize(("status", "words"), [(429, "每小時 200 次"), (401, "金鑰"), (500, "稍後再試")])
def test_pexels_errors_are_chinese(status, words):
    from app.services.pexels import PexelsPictures

    with pytest.raises(ResearchError, match=words):
        PexelsPictures("k", transport=httpx.MockTransport(lambda r: httpx.Response(status, json={}))).search("AI")


def test_pictures_endpoint(client, services):
    body = client.post("/api/research/pictures", json={"query": "半導體"}).json()
    assert body["backend"] == "mock" and len(body["results"]) == 3
    assert body["results"][0]["image_source"].endswith("· Pixabay")
    assert body["credit"] == {"name": "Pixabay", "url": "https://pixabay.com/"}
    assert client.post("/api/research/pictures", json={"query": "  "}).status_code == 422
    assert client.post("/api/research/pictures", json={"query": "x" * 201}).status_code == 422
    services.pictures = None
    resp = client.post("/api/research/pictures", json={"query": "AI"})
    assert resp.status_code == 503 and "PIXABAY_API_KEY" in resp.json()["message"]


def test_build_pictures_picks_the_source_by_key():
    from app.services.pexels import PexelsPictures
    from app.services.pictures import build_pictures
    from app.services.pixabay import PixabayPictures

    def build(**kw):
        return build_pictures(Settings(_env_file=None, mock_ai=False, **kw))

    assert build() is None
    assert isinstance(build(pexels_api_key="k"), PexelsPictures)
    assert isinstance(build(pixabay_api_key="k"), PixabayPictures)
    assert isinstance(build(pixabay_api_key="k", pexels_api_key="k2"), PixabayPictures)  # Pixabay first
    assert isinstance(build(pixabay_api_key="k", pexels_api_key="k2", picture_search="pexels"), PexelsPictures)
    assert build(pexels_api_key="k", picture_search="pixabay") is None  # forced source without its key
    assert build(pixabay_api_key="k", picture_search="off") is None


# ---------------------------------------------------------------- 找圖片: Pixabay (default source)
PIXABAY_HIT = {
    "id": 195893,
    "pageURL": "https://pixabay.com/photos/chip-circuit-195893/",
    "tags": "chip, circuit, semiconductor",
    "previewURL": "https://cdn.pixabay.com/photo/2013/10/15/09/12/chip-195893_150.jpg",
    "webformatURL": "https://pixabay.com/get/abc_640.jpg",
    "largeImageURL": "https://pixabay.com/get/abc_1280.jpg",
    "user_id": 1234,
    "user": "Hans",
}


def _pixabay(handler, **kw):
    from app.services.pixabay import PixabayPictures

    return PixabayPictures("pb-key", transport=httpx.MockTransport(handler), **kw)


def test_pixabay_search_request_and_mapping():
    seen = []

    def handler(request):
        seen.append(request)
        return httpx.Response(200, json={"total": 2, "totalHits": 2, "hits": [PIXABAY_HIT, {"pageURL": "http://x", "largeImageURL": "http://y"}]})

    got = _pixabay(handler).search(" 半導體   晶片 " + "x" * 200, 2)
    params = dict(seen[0].url.params)
    assert params["key"] == "pb-key" and params["lang"] == "zh" and params["image_type"] == "photo"
    assert params["safesearch"] == "true" and params["per_page"] == "3"  # Pixabay minimum is 3
    assert params["q"].startswith("半導體 晶片 x") and len(params["q"]) == 100
    assert got == [{
        "image_url": PIXABAY_HIT["largeImageURL"],
        "thumb_url": PIXABAY_HIT["webformatURL"],
        "image_source": "Hans · Pixabay",
        "image_page": PIXABAY_HIT["pageURL"],
        "photographer": "Hans",
        "photographer_url": "https://pixabay.com/users/Hans-1234/",
        "alt": "chip, circuit, semiconductor",
    }]


def test_pixabay_caches_24_hours():
    calls = []
    now = [0.0]

    def handler(request):
        calls.append(request)
        return httpx.Response(200, json={"hits": [PIXABAY_HIT]})

    pictures = _pixabay(handler, clock=lambda: now[0])
    first = pictures.search("AI", 5)
    assert pictures.search("ai", 5) == first and len(calls) == 1  # same keyword: no new request
    pictures.search("AI chip", 5)
    assert len(calls) == 2
    now[0] = 24 * 3600 + 1
    pictures.search("AI", 5)
    assert len(calls) == 3  # expired


@pytest.mark.parametrize(
    ("status", "text", "words"),
    [(429, "", "每分鐘 100 次"), (400, "[ERROR 400] Invalid or missing API key", "金鑰"), (400, "bad", "稍後再試"), (500, "", "稍後再試")],
)
def test_pixabay_errors_are_chinese_and_hide_the_key(status, text, words, caplog):
    with pytest.raises(ResearchError, match=words):
        _pixabay(lambda r: httpx.Response(status, text=text)).search("AI")
    assert "pb-key" not in caplog.text


def test_pixabay_network_error_does_not_log_the_key(caplog):
    def handler(request):
        raise httpx.ConnectError("boom", request=request)

    with pytest.raises(ResearchError, match="稍後再試"):
        _pixabay(handler).search("AI")
    assert "pb-key" not in caplog.text


def test_newsio_text_with_a_pixabay_photo_credits_both(client, services):
    from .conftest import jpeg_bytes

    photo = PIXABAY_HIT["largeImageURL"]
    services.fetcher.add(photo, jpeg_bytes())
    ref = NewsioResearch(make_client(lambda r: ok([ROW]))).search("AI", 1)[0].model_dump()
    ref.update(image_url=photo, image_source="Hans · Pixabay", image_page=PIXABAY_HIT["pageURL"])
    post = create_post(client, reference=ref, image_mode="photo")
    assert post["canvas_json"]["credit"] == "圖片來源：Hans · Pixabay"
    assert [i["source"] for i in post["images"]] == ["reference"]  # downloaded and stored, not hotlinked
    assert DETAIL in post["caption_linkedin"] and "Pixabay" not in post["caption_linkedin"]


def test_newsio_text_with_a_pexels_photo_credits_both(client, services):
    from .conftest import jpeg_bytes

    photo = PEXELS_PHOTO["src"]["large2x"]
    services.fetcher.add(photo, jpeg_bytes())
    ref = NewsioResearch(make_client(lambda r: ok([ROW]))).search("AI", 1)[0].model_dump()
    ref.update(image_url=photo, image_source="Joey Farina · Pexels", image_page=PEXELS_PHOTO["url"])
    post = create_post(client, reference=ref, image_mode="photo")
    canvas = post["canvas_json"]
    assert canvas["image_mode"] == "photo" and canvas["credit"] == "圖片來源：Joey Farina · Pexels"
    assert [i["source"] for i in post["images"]] == ["reference"]
    assert DETAIL in post["caption_linkedin"]  # the text still links to Newsio
    assert "Pexels" not in post["caption_linkedin"]

    blend = create_post(client, reference=ref, image_mode="blend")
    assert blend["canvas_json"]["credit"].startswith("圖片來源：Joey Farina · Pexels")


def test_picture_page_must_be_http(client):
    from .conftest import CANDIDATE

    ref = {"title": "t", "url": ROW["url"], "source": "Newsio", "image_url": "https://cdn.example.com/a.jpg", "image_page": "file:///etc/passwd"}
    resp = client.post("/api/posts", json={"goal": "x", "selected": CANDIDATE, "reference": ref})
    assert resp.status_code == 422


# ---------------------------------------------------------------- English posts / AI 微調 keep the block
EN_IMPACT = "Newsio rates this story at impact level 4 of 6"
EN_DETAIL = f"Details: newsio.io/n/{NEWS_ID}"


def test_english_block_is_english_and_links_the_english_page():
    from app.services.generation import with_source

    out = with_source("Body.\n\n#AI", _ref(impact_level=4), 500, "en")
    assert out == f"Body.\n\n—\n{EN_IMPACT}\n{EN_DETAIL}\n\n#AI"
    assert "評級" not in out and "詳情可見" not in out
    assert with_source(out, _ref(impact_level=4), 500, "en") == out  # the English page counts as cited


def test_english_link_is_not_the_404_en_page():
    """newsio.io/en/n/<id> is a 404; the English page is newsio.io/n/<id>. Older posts that carry
    the /en/ link count as cited (no second block) and get the working link."""
    from app.services.generation import fix_newsio_links, link_for, with_source
    from app.services.publishing import caption_for

    assert link_for(_ref(), "en") == f"https://newsio.io/n/{NEWS_ID}"
    assert link_for(_ref(), "zh") == link_for(_ref(), "both") == f"https://newsio.io/zh-TW/n/{NEWS_ID}"
    assert link_for(_ref().model_copy(update={"url": f"https://newsio.io/n/{NEWS_ID}"}), "en") == f"https://newsio.io/n/{NEWS_ID}"

    old = f"Body.\n\n—\n{EN_IMPACT}\nDetails: newsio.io/en/n/{NEWS_ID}"
    fixed = f"Body.\n\n—\n{EN_IMPACT}\n{EN_DETAIL}"
    assert fix_newsio_links(old) == fixed
    assert fix_newsio_links(f"https://www.newsio.io/en/n/{NEWS_ID}") == f"https://www.newsio.io/n/{NEWS_ID}"
    assert fix_newsio_links("see example.com/en/n/1 and newsio.io/zh-TW/n/1") == "see example.com/en/n/1 and newsio.io/zh-TW/n/1"
    assert with_source(old, _ref(impact_level=4), 500, "en") == fixed
    assert caption_for({"caption_linkedin": old}, "linkedin") == fixed


def test_english_threads_budget_leaves_room_for_the_block():
    from app.services import ai
    from app.services.generation import with_source

    # a Threads caption right at the prompt's English limit still gets the whole block
    limit = int(ai.LANGUAGE_RULES["en"]["threads"].split(" ", 1)[0])
    out = with_source("x" * limit, _ref(impact_level=4), 500, "en")
    assert EN_IMPACT in out and EN_DETAIL in out and len(out) <= 500
    both = int(ai.LANGUAGE_RULES["both"]["threads"].split("總長不超過 ", 1)[1].split(" ", 1)[0])
    out = with_source("x" * both, _ref(impact_level=4), 500, "both")
    assert IMPACT in out and EN_IMPACT in out and len(out) <= 500


def test_strip_source_block_any_language_keeps_hashtags():
    from app.services.generation import strip_source_block

    zh = f"正文。\n\n—\n{IMPACT}\n{DETAIL}\n\n#AI #半導體"
    en = f"Body.\n\n—\n{EN_IMPACT}\n{EN_DETAIL}"
    assert strip_source_block(zh) == "正文。\n\n#AI #半導體"
    assert strip_source_block(en) == "Body."
    assert strip_source_block(f"正文。\n{DETAIL}") == "正文。"  # divider dropped by the model
    assert strip_source_block("Details: the chip ships in 2027.") == "Details: the chip ships in 2027."


def _post_citing(client, services, language):
    ref = NewsioResearch(make_client(lambda r: ok([ROW]))).search("AI", 1)[0].model_dump()
    post = create_post(client, language=language, reference=ref, image_mode="ai")
    assert post["canvas_json"]["reference"]["url"] == ROW["url"]
    return post


@pytest.mark.parametrize("language, impact, detail", [("zh", IMPACT, DETAIL), ("en", EN_IMPACT, EN_DETAIL)])
def test_adjust_puts_back_the_block_the_model_dropped(client, services, monkeypatch, language, impact, detail):
    from app.schemas import Adjustment

    post = _post_citing(client, services, language)
    current = post["caption_threads"]
    assert detail in current
    # Nova on Bedrock rewrites the caption without the end block (and sometimes translates it)
    monkeypatch.setattr(
        services.ai, "adjust",
        lambda body, language="zh": Adjustment(reply="ok", threads="短一點的版本。", linkedin=f"正式版。\n—\n{IMPACT}\n{DETAIL}\n\n#AI"),
    )
    body = {"instruction": "縮短", "current": {"threads": current, "linkedin": post["caption_linkedin"]}}
    data = client.post(f"/api/posts/{post['id']}/adjust", json=body).json()
    assert data["threads"].startswith("短一點的版本。\n\n—\n") and detail in data["threads"]
    assert data["linkedin"].endswith(f"\n\n#AI") and detail in data["linkedin"]
    assert data["linkedin"].count("—") == 1
    if language == "en":
        assert "詳情可見" not in data["linkedin"] and "評級" not in data["linkedin"]


def test_adjust_does_not_add_a_block_the_user_removed(client, services, monkeypatch):
    from app.schemas import Adjustment

    post = _post_citing(client, services, "zh")
    monkeypatch.setattr(services.ai, "adjust", lambda body, language="zh": Adjustment(reply="ok", threads="新版本。"))
    body = {"instruction": "縮短", "current": {"threads": "我自己刪掉了連結。"}}
    assert client.post(f"/api/posts/{post['id']}/adjust", json=body).json()["threads"] == "新版本。"
