"""趨勢情報: search news / trend reports with their real lead pictures. Stateless.

The frontend shows the results; when the user picks one, the article (and optionally its
picture) travels in POST /api/posts as `reference`, and generation uses it as a fact source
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
        raise ServiceUnavailable("伺服器已關閉新聞搜尋（SEARCH_BACKEND=off）")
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
    """Publisher pictures for a story whose article has none (Newsio). The user picks one; it then
    travels as `reference.image_url` with `image_source` / `image_page` as the photo credit.
    Only the picture is used: the text and citation stay with the original reference."""
    if services.pictures is None:
        raise ServiceUnavailable("伺服器已關閉新聞圖片搜尋（PICTURE_SEARCH=off）")
    try:
        found = services.pictures.search(body.query, body.limit + 4)  # some results have no picture
    except ResearchError as exc:
        raise SearchFailed(str(exc).replace("新聞搜尋", "新聞圖片搜尋")) from exc
    seen: set[str] = set()
    results = []
    for ref in found:
        if not ref.image_url or ref.image_url in seen:
            continue
        seen.add(ref.image_url)
        results.append({"image_url": ref.image_url, "image_source": ref.source, "image_page": ref.url, "title": ref.title})
        if len(results) >= body.limit:
            break
    return {"backend": services.pictures.name, "results": results}
