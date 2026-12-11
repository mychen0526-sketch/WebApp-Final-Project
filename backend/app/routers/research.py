"""趨勢情報: search news (Newsio) and keyword stock photos. Stateless.

The frontend shows the results; when the user picks one, the article (and optionally a
stock picture) travels in POST /api/posts as `reference`, and generation uses it as a fact source
and a card background (see services/generation.py).
"""
from fastapi import APIRouter, Depends

from ..auth import get_current_user, get_services
from ..container import Services
from ..errors import ServiceUnavailable
from ..schemas import PicturesIn, ResearchIn
from ..services.research import ResearchError
from .candidates import GenerationFailed

router = APIRouter(prefix="/api", tags=["research"])


class SearchFailed(GenerationFailed):
    code = "search_failed"


@router.post("/research")
def research(body: ResearchIn, _: str = Depends(get_current_user), services: Services = Depends(get_services)):
    if services.research is None:
        raise ServiceUnavailable("伺服器沒有設定新聞搜尋（NEWSIO_API_KEY），或已關閉（SEARCH_BACKEND=off）")
    try:
        results = services.research.search(body.query, body.limit)
    except ResearchError as exc:
        raise SearchFailed(str(exc)) from exc
    return {
        "backend": services.research.name,
        "results": [r.model_dump() for r in results],
        "with_images": sum(1 for r in results if r.image_url),
    }


@router.post("/research/pictures")
def pictures(body: PicturesIn, _: str = Depends(get_current_user), services: Services = Depends(get_services)):
    """Keyword stock photos (Pixabay, or Pexels) for a post. The user picks one; it travels as
    `reference.image_url` with `image_source` ("<photographer> · Pixabay") / `image_page` (the
    photo page) as the card credit. `credit` is the source link the picker must show. Only the picture is used: text and citation stay with the article."""
    if services.pictures is None:
        raise ServiceUnavailable("伺服器沒有設定圖片搜尋（PIXABAY_API_KEY）")
    try:
        results = services.pictures.search(body.query, body.limit)
    except ResearchError as exc:
        raise SearchFailed(str(exc)) from exc
    return {"backend": services.pictures.name, "credit": getattr(services.pictures, "credit", None), "results": results}
