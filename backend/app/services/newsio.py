"""Newsio Partner API v1 (https://api.newsio.io/v1): news search, plus the takedown sync the
partner agreement requires.

What the agreement / spec asks of us, and where it is handled:
- The key is server-side only and goes in `Authorization: Bearer`, never in the URL (§3).
- Newsio's text may be shown with the credit "資料來源：Newsio" / "Source: Newsio" and a link to
  the article's `url` (§10): every result carries `source = attribution` ("Newsio") and the
  Newsio `url`; generation ends each caption with Newsio's impact rating and "詳情可見 <url>".
- No media pictures are ever provided (§4), so results have `image_url = None` and the UI offers
  「只用內容」 (AI background). We do not scrape the Newsio page for a picture either.
- `analysis` must never be shown as fact (§10): we request `fields=analysis` and keep only
  `impact.level`, which is always worded as Newsio's rating ("Newsio 評級…"). The rest of the
  analysis (hook / why / next) is dropped and never reaches the model. Keys without the
  news:analysis scope just get no `analysis` group (§4), so the rating line is left out.
- Removed articles must be deleted from stored copies within 24 h, and /changes must be synced at
  least every 24 h (§8, §10): `sync_takedowns` runs hourly from the scheduler and drops the stored
  `canvas_json.reference` of any post that cites a removed article.
- Only documented parameters are sent (unknown ones are a 400, §6); 429 honours Retry-After (§5).
"""
import logging
import re
import time
from datetime import datetime, timedelta, timezone

import httpx

from ..schemas import Reference
from .research import ResearchError, _clip

log = logging.getLogger(__name__)

BASE_URL = "https://api.newsio.io/v1"
QUERY_MAX = 200  # §8: q is at most 200 characters
TAKEDOWN_LOOKBACK_HOURS = 26  # each sweep re-reads a little over a day: idempotent, survives restarts
MAX_RETRY_AFTER_SECONDS = 5  # longer waits are reported to the user instead of blocking the request
ARTICLE_ID = re.compile(r"newsio\.io/(?:[A-Za-z-]+/)?n/([0-9a-fA-F-]{36})")

# User-facing messages (Chinese, as QA BUG-19 asks). Details go to the log, never the key.
_MSG_CONFIG = "新聞搜尋暫時無法使用（Newsio 金鑰或權限設定有問題），請通知管理員"
_MSG_DOWN = "新聞搜尋服務暫時無法使用，請稍後再試"


def article_id(url: str | None) -> str | None:
    """Newsio article id from its page URL (https://newsio.io/zh-TW/n/<uuid>)."""
    match = ARTICLE_ID.search(url or "")
    return match.group(1).lower() if match else None


class NewsioClient:
    def __init__(self, api_key: str, base_url: str = BASE_URL, timeout: float = 15, transport=None, sleep=time.sleep) -> None:
        if not api_key.startswith(("nk_live_", "nk_test_")):
            log.warning("NEWSIO_API_KEY does not look like a Newsio key (nk_live_… / nk_test_…)")
        self._headers = {"Authorization": f"Bearer {api_key}", "Accept": "application/json"}
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self.transport = transport
        self.sleep = sleep

    def get(self, path: str, params: dict) -> dict:
        """GET one endpoint. One retry on 429 (short Retry-After) and on 500/503 / network errors."""
        last = _MSG_DOWN
        for attempt in range(2):
            try:
                with httpx.Client(timeout=self.timeout, transport=self.transport, follow_redirects=False) as client:
                    resp = client.get(f"{self.base_url}{path}", params=params, headers=self._headers)
            except httpx.HTTPError as exc:
                log.warning("Newsio %s failed: %s", path, exc)
                if attempt == 0:
                    self.sleep(1)
                    continue
                raise ResearchError(_MSG_DOWN) from exc
            if resp.status_code == 200:
                try:
                    return resp.json()
                except ValueError as exc:
                    raise ResearchError(_MSG_DOWN) from exc
            code, request_id = _error_of(resp)
            log.warning("Newsio %s → HTTP %s %s (request_id=%s)", path, resp.status_code, code, request_id)
            if resp.status_code == 429:
                wait = _retry_after(resp)
                if attempt == 0 and wait <= MAX_RETRY_AFTER_SECONDS:
                    self.sleep(wait)
                    continue
                raise ResearchError(f"新聞搜尋太頻繁，請 {max(wait, 1)} 秒後再試")
            if resp.status_code == 503 and code == "unavailable":
                # The query itself ran out of time on Newsio's side: the same query would time out
                # again, so report it now instead of doubling the wait.
                raise ResearchError("新聞搜尋逾時，請縮短或換個關鍵字再試")
            if resp.status_code in (500, 503):
                if attempt == 0:
                    self.sleep(2)
                    continue
                raise ResearchError(last)
            if code == "history_out_of_plan":
                raise ResearchError("查詢的時間範圍超出 Newsio 方案可查的歷史，請通知管理員調整 NEWSIO_DAYS")
            if code == "query_too_long":
                raise ResearchError(f"搜尋關鍵字最多 {QUERY_MAX} 字")
            if resp.status_code == 400:
                raise ResearchError("搜尋關鍵字的格式不被接受，請換個寫法再試")
            if resp.status_code in (401, 403):
                raise ResearchError(_MSG_CONFIG)
            raise ResearchError(_MSG_DOWN)
        raise ResearchError(last)


def _error_of(resp: httpx.Response) -> tuple[str, str]:
    try:
        err = resp.json().get("error") or {}
        return str(err.get("code") or ""), str(err.get("request_id") or resp.headers.get("X-Request-Id") or "")
    except (ValueError, AttributeError):  # the firewall's 403 is an HTML page (§3)
        return "", resp.headers.get("X-Request-Id", "")


def _retry_after(resp: httpx.Response) -> int:
    try:
        return max(0, int(float(resp.headers.get("Retry-After", "1"))))
    except ValueError:
        return 1


def _iso(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def to_reference(row: dict) -> Reference | None:
    url = row.get("url") or ""
    headline = (row.get("headline") or "").strip()
    if not url.startswith("https://") or not headline:
        return None
    summary = row.get("summary") or []
    if isinstance(summary, str):
        summary = [summary]
    return Reference(
        title=_clip(headline, 300),
        url=url,
        source=_clip(row.get("attribution") or "Newsio", 120),  # §10: the credit must stay visible
        published=(row.get("published_at") or "")[:10] or None,
        summary=_clip("\n".join(f"・{s.strip()}" for s in summary if isinstance(s, str) and s.strip()), 1500),
        image_url=None,  # Newsio never provides media pictures (§4)
        impact_level=_impact_level(row),
    )


def _impact_level(row: dict) -> int | None:
    analysis = row.get("analysis")
    impact = analysis.get("impact") if isinstance(analysis, dict) else None
    level = impact.get("level") if isinstance(impact, dict) else None
    return level if isinstance(level, int) and not isinstance(level, bool) and 1 <= level <= 6 else None


class NewsioResearch:
    """GET /v1/search: keyword search over Newsio's own headlines and summaries (zh-TW and en)."""

    name = "newsio"

    def __init__(self, client: NewsioClient, lang: str = "zh-TW", days: int = 90, plan_max: int = 100, plan_days: int = 0) -> None:
        self.client = client
        self.lang = lang if lang in ("en", "zh-TW") else "zh-TW"
        # plan_days: history the plan can query (Sandbox 30 days, §5; 0 = no limit). Asking for more
        # is a 403 history_out_of_plan, so stay inside it and never fall back to "all history".
        self.plan_max = plan_max
        self.plan_days = max(0, plan_days)
        days = max(0, days)
        self.days = min(days or self.plan_days, self.plan_days) if self.plan_days else days

    def _params(self, query: str, limit: int, recent: bool) -> dict:
        params = {
            "q": query.strip()[:QUERY_MAX],
            "lang": self.lang,
            "sortby": "relevance",
            "max": str(max(1, min(limit, self.plan_max))),
            "fields": "analysis",  # only for impact.level, shown as Newsio's rating (§10)
        }
        if recent and self.days:
            params["from"] = _iso(datetime.now(timezone.utc) - timedelta(days=self.days))
        return params

    def search(self, query, limit=8):
        body = self.client.get("/search", self._params(query, limit, recent=True))
        rows = body.get("data") or []
        if not rows and self.days and not self.plan_days:  # nothing recent: older coverage beats an empty page
            try:
                rows = self.client.get("/search", self._params(query, limit, recent=False)).get("data") or []
            except ResearchError as exc:
                # The recent search did answer (with nothing); an all-history search often times out
                # on Newsio's side. "No results" is the truthful answer, not an error.
                log.info("Newsio all-history fallback failed, returning no results: %s", exc)
                rows = []
        refs, seen = [], set()
        for row in rows:
            ref = to_reference(row)
            if ref and ref.url not in seen:
                seen.add(ref.url)
                refs.append(ref)
        return refs[:limit]


def removed_since(client: NewsioClient, since: datetime) -> set[str]:
    """IDs of articles removed since `since` (GET /v1/changes; does not count against the quota)."""
    params = {"since": _iso(since), "max": "1000"}
    removed: set[str] = set()
    for _ in range(50):  # 50 000 changes is far more than a day can produce
        body = client.get("/changes", params)
        for row in body.get("data") or []:
            if row.get("change") == "removed" and row.get("id"):
                removed.add(str(row["id"]).lower())
        cursor = (body.get("meta") or {}).get("next_cursor")
        if not cursor:
            break
        params = {"since": params["since"], "max": "1000", "cursor": cursor}
    return removed


TAKEDOWN_NOTE = "引用的 Newsio 新聞已被 Newsio 下架，參考資料已移除"


def article_urls(news_id: str) -> list[str]:
    """The URL forms a Newsio article page can have (it depends on `lang`, §7)."""
    return [f"https://newsio.io/{lang}/n/{news_id}" for lang in ("zh-TW", "en")] + [f"https://newsio.io/n/{news_id}"]


def _scrub(canvas: dict | None, news_id: str) -> dict | None:
    """The canvas without its copy of the removed article, or None when it does not cite it."""
    if not canvas or article_id((canvas.get("reference") or {}).get("url")) != news_id:
        return None
    return {**canvas, "reference": None, "reference_note": TAKEDOWN_NOTE}


def sync_takedowns(services, now: datetime | None = None) -> int:
    """Drop stored copies of removed Newsio articles from posts (current canvas and saved versions).
    Returns how many posts changed."""
    client = getattr(services.research, "client", None)
    if not isinstance(client, NewsioClient):
        return 0
    now = now or datetime.now(timezone.utc)
    removed = removed_since(client, now - timedelta(hours=TAKEDOWN_LOOKBACK_HOURS))
    changed = 0
    for news_id in sorted(removed):
        for post in services.repo.list_posts_citing(news_id, article_urls(news_id)):
            changes: dict = {}
            if canvas := _scrub(post.get("canvas_json"), news_id):
                changes["canvas_json"] = canvas
            versions = list(post.get("versions") or [])
            scrubbed = [{**v, "canvas_json": c} if (c := _scrub(v.get("canvas_json"), news_id)) else v for v in versions]
            if scrubbed != versions:
                changes["versions"] = scrubbed
            if changes and services.repo.update_post(post["user_id"], post["id"], changes):
                changed += 1
    if changed:
        log.info("Newsio takedown sync: removed the article copy from %s post(s)", changed)
    return changed
