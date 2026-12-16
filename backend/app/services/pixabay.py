"""「找圖片」: keyword photo search on Pixabay (https://pixabay.com/api/docs/).

Replaces Pexels as the default stock-photo source (the Pexels key was suspended, 2026-11-29).
Pixabay content is free to use under the Pixabay Content License (commercial use and modification
allowed, attribution not required but appreciated). The API rules we follow:

- Show users where the images are from whenever search results are displayed → the picker links
  pixabay.com and each photo page; the card credits "<user> · Pixabay".
- Cache requests for 24 hours → an in-process TTL cache keyed by (query, lang, limit).
- No permanent hotlinking → result URLs are only shown in the picker; the chosen photo is
  downloaded by the server (SafeFetcher) and baked into the 1080² card. webformatURL / largeImageURL
  links expire after ~24 hours, which is fine because the card is generated right after picking.
- Auth: `key` query parameter, server-side only (never sent to the browser).
- Limits: 100 requests / 60 s per key by default; over it → 429.
"""
import logging
import re
import threading
import time
from urllib.parse import quote

import httpx

from .research import ResearchError

log = logging.getLogger(__name__)


class _RedactKey(logging.Filter):
    """httpx logs every request URL at INFO, and Pixabay's key is a query parameter: mask it."""

    _pattern = re.compile(r"([?&]key=)[^&\s\"']+")

    def filter(self, record: logging.LogRecord) -> bool:
        if "key=" in str(record.msg) or any("key=" in str(a) for a in (record.args or ())):
            record.msg = self._pattern.sub(r"\1***", record.getMessage())
            record.args = None
        return True


logging.getLogger("httpx").addFilter(_RedactKey())

SEARCH_URL = "https://pixabay.com/api/"
QUERY_MAX = 100  # Pixabay rejects longer queries with HTTP 400
CACHE_SECONDS = 24 * 3600
CACHE_MAX = 500
CREDIT = {"name": "Pixabay", "url": "https://pixabay.com/"}
_MSG_CONFIG = "圖片搜尋暫時無法使用（Pixabay 金鑰設定有問題），請通知管理員"
_MSG_DOWN = "圖片搜尋服務暫時無法使用，請稍後再試"


class PixabayPictures:
    name = "pixabay"
    credit = CREDIT

    def __init__(self, api_key: str, lang: str = "zh", timeout: float = 10, transport=None, clock=time.monotonic) -> None:
        self._key = api_key
        self.lang = lang
        self.timeout = timeout
        self.transport = transport
        self._clock = clock
        self._cache: dict[tuple, tuple[float, list[dict]]] = {}
        self._lock = threading.Lock()

    def _cached(self, key: tuple) -> list[dict] | None:
        with self._lock:
            hit = self._cache.get(key)
            if hit and self._clock() - hit[0] < CACHE_SECONDS:
                return hit[1]
            self._cache.pop(key, None)
            return None

    def _store(self, key: tuple, value: list[dict]) -> None:
        with self._lock:
            if len(self._cache) >= CACHE_MAX:
                oldest = min(self._cache, key=lambda k: self._cache[k][0])
                self._cache.pop(oldest, None)
            self._cache[key] = (self._clock(), value)

    def search(self, query: str, limit: int = 12) -> list[dict]:
        q = " ".join(query.split())[:QUERY_MAX]
        limit = max(1, min(limit, 30))
        cache_key = (q.lower(), self.lang, limit)
        cached = self._cached(cache_key)
        if cached is not None:
            return cached
        params = {
            "key": self._key,
            "q": q,
            "lang": self.lang,
            "image_type": "photo",
            "safesearch": "true",
            "per_page": str(max(3, limit)),  # Pixabay minimum is 3
        }
        try:
            with httpx.Client(timeout=self.timeout, transport=self.transport) as client:
                resp = client.get(SEARCH_URL, params=params)
        except httpx.HTTPError as exc:
            log.warning("Pixabay search failed: %s", type(exc).__name__)  # the URL holds the key: never log it
            raise ResearchError(_MSG_DOWN) from exc
        if resp.status_code == 429:
            raise ResearchError("圖片搜尋太頻繁（Pixabay 每分鐘 100 次），請稍後再試")
        if resp.status_code in (400, 401, 403) and "key" in resp.text.lower():
            log.warning("Pixabay refused the key: HTTP %s", resp.status_code)
            raise ResearchError(_MSG_CONFIG)
        if resp.status_code != 200:
            log.warning("Pixabay search → HTTP %s", resp.status_code)
            raise ResearchError(_MSG_DOWN)
        try:
            hits = resp.json().get("hits") or []
        except ValueError as exc:
            raise ResearchError(_MSG_DOWN) from exc
        out = []
        for hit in hits:
            image = hit.get("largeImageURL") or hit.get("webformatURL")
            page = hit.get("pageURL") or ""
            if not (isinstance(image, str) and image.startswith("https://") and isinstance(page, str) and page.startswith("https://")):
                continue
            user = str(hit.get("user") or "").strip()[:80]
            user_id = hit.get("user_id")
            out.append(
                {
                    "image_url": image,
                    "thumb_url": hit.get("webformatURL") or hit.get("previewURL") or image,
                    "image_source": f"{user} · Pixabay" if user else "Pixabay",
                    "image_page": page,
                    "photographer": user,
                    "photographer_url": f"https://pixabay.com/users/{quote(user)}-{user_id}/" if user and isinstance(user_id, int) else None,
                    "alt": str(hit.get("tags") or "")[:200],
                }
            )
        out = out[:limit]
        self._store(cache_key, out)
        return out
