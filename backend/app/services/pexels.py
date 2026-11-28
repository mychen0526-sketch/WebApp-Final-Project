"""「找圖片」: keyword photo search on Pexels (https://www.pexels.com/api/documentation/).

Newsio articles carry no pictures, so the user can pick a stock photo for the keyword instead.
Pexels photos are free to use (commercial use included); the API guidelines ask us to show a
prominent link to Pexels and to credit the photographer ("Photo by X on Pexels" with a link to
the photo page). The card credit therefore reads "<photographer> · Pexels" and the picker links
both the photo page and pexels.com.

- Auth: the raw key in the `Authorization` header (no "Bearer"), server-side only.
- Limits: 200 requests / hour, 20,000 / month by default; over it → 429.
"""
import logging

import httpx

from .research import ResearchError

log = logging.getLogger(__name__)

SEARCH_URL = "https://api.pexels.com/v1/search"
QUERY_MAX = 200
_MSG_CONFIG = "圖片搜尋暫時無法使用（Pexels 金鑰設定有問題），請通知管理員"
_MSG_DOWN = "圖片搜尋服務暫時無法使用，請稍後再試"


class PexelsPictures:
    name = "pexels"

    def __init__(self, api_key: str, locale: str = "zh-TW", timeout: float = 10, transport=None) -> None:
        self._headers = {"Authorization": api_key}
        self.locale = locale
        self.timeout = timeout
        self.transport = transport

    def search(self, query: str, limit: int = 12) -> list[dict]:
        params = {
            "query": query.strip()[:QUERY_MAX],
            "per_page": str(max(1, min(limit, 80))),
            "orientation": "square",  # the card is 1080×1080
            "locale": self.locale,
        }
        try:
            with httpx.Client(timeout=self.timeout, transport=self.transport) as client:
                resp = client.get(SEARCH_URL, params=params, headers=self._headers)
        except httpx.HTTPError as exc:
            log.warning("Pexels search failed: %s", exc)
            raise ResearchError(_MSG_DOWN) from exc
        if resp.status_code == 429:
            raise ResearchError("圖片搜尋太頻繁（Pexels 每小時 200 次），請稍後再試")
        if resp.status_code in (401, 403):
            log.warning("Pexels refused the key: HTTP %s", resp.status_code)
            raise ResearchError(_MSG_CONFIG)
        if resp.status_code != 200:
            log.warning("Pexels search → HTTP %s", resp.status_code)
            raise ResearchError(_MSG_DOWN)
        try:
            photos = resp.json().get("photos") or []
        except ValueError as exc:
            raise ResearchError(_MSG_DOWN) from exc
        out = []
        for photo in photos:
            src = photo.get("src") or {}
            image = src.get("large2x") or src.get("original")
            page = photo.get("url") or ""
            if not (isinstance(image, str) and image.startswith("https://") and page.startswith("https://")):
                continue
            photographer = (photo.get("photographer") or "").strip()[:80]
            out.append(
                {
                    "image_url": image,
                    "thumb_url": src.get("medium") or src.get("small") or image,
                    "image_source": f"{photographer} · Pexels" if photographer else "Pexels",
                    "image_page": page,
                    "photographer": photographer,
                    "photographer_url": photo.get("photographer_url") if str(photo.get("photographer_url", "")).startswith("https://") else None,
                    "alt": (photo.get("alt") or "")[:200],
                }
            )
        return out[:limit]


class MockPictures:
    name = "mock"

    def search(self, query: str, limit: int = 12) -> list[dict]:
        return [
            {
                "image_url": f"https://images.pexels.com/photos/{i}/demo.jpeg",
                "thumb_url": f"https://images.pexels.com/photos/{i}/demo-small.jpeg",
                "image_source": f"示範攝影師{i} · Pexels",
                "image_page": f"https://www.pexels.com/photo/demo-{i}/",
                "photographer": f"示範攝影師{i}",
                "photographer_url": None,
                "alt": query[:50],
            }
            for i in range(1, min(limit, 3) + 1)
        ]


def build_pictures(settings):
    """PICTURE_SEARCH: auto = Pexels when PEXELS_API_KEY is set (off otherwise); off hides it."""
    if settings.picture_search == "off" or settings.search_mode == "off":
        return None
    if settings.search_mode == "mock" and not settings.pexels_api_key:
        return MockPictures()
    if settings.pexels_api_key:
        return PexelsPictures(settings.pexels_api_key, settings.pexels_locale)
    return None
