"""「找圖片」: which keyword stock-photo source to use (Newsio articles have no pictures).

PICTURE_SEARCH:
- auto (default): Pixabay when PIXABAY_API_KEY is set, else Pexels when PEXELS_API_KEY is set, else off
- pixabay / pexels: force one (off when its key is missing)
- off: hide the feature

Every source returns the same result shape and has `name` and `credit` ({name, url}); the picker
shows `credit` as the "where the images are from" link that both Pixabay and Pexels require.
"""
from .pexels import PexelsPictures
from .pixabay import PixabayPictures


class MockPictures:
    name = "mock"
    credit = {"name": "Pixabay", "url": "https://pixabay.com/"}

    def search(self, query: str, limit: int = 12) -> list[dict]:
        return [
            {
                "image_url": f"https://cdn.pixabay.com/photo/2026/01/0{i}/demo_1280.jpg",
                "thumb_url": f"https://cdn.pixabay.com/photo/2026/01/0{i}/demo_640.jpg",
                "image_source": f"示範攝影師{i} · Pixabay",
                "image_page": f"https://pixabay.com/photos/demo-{i}/",
                "photographer": f"示範攝影師{i}",
                "photographer_url": None,
                "alt": query[:50],
            }
            for i in range(1, min(limit, 3) + 1)
        ]


def build_pictures(settings):
    mode = (settings.picture_search or "auto").strip().lower()
    if mode == "off" or settings.search_backend == "off":
        return None
    if settings.search_mode == "mock" and not (settings.pixabay_api_key or settings.pexels_api_key):
        return MockPictures()
    if mode in ("auto", "pixabay") and settings.pixabay_api_key:
        return PixabayPictures(settings.pixabay_api_key, settings.pixabay_lang)
    if mode in ("auto", "pexels") and settings.pexels_api_key:
        return PexelsPictures(settings.pexels_api_key, settings.pexels_locale)
    return None
