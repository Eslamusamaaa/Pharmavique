"""The picture of a product, served from the stored files (see `bootstrap/images.py`)."""

from pathlib import Path, PurePosixPath
from typing import Annotated, Protocol

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import FileResponse, RedirectResponse, Response

from pharmavique.bootstrap.settings import get_settings
from pharmavique.catalog.infrastructure.persistence.pictures import StoredPicture

router = APIRouter(prefix="/v1", tags=["pictures"])


class PictureLookup(Protocol):
    async def find(self, market: str, register_number: str) -> StoredPicture | None: ...


def picture_key(stored: str) -> str | None:
    """The path of a stored picture inside the media folder (and the name of its file in a bucket).

    Paths were written on Windows (backslashes) relative to the project folder, for example
    `data\\media\\images\\products\\SA\1\a.jpg`; only the part after `images/` is kept.
    """
    relative = PurePosixPath(stored.replace("\\", "/"))
    parts = relative.parts
    if "images" in parts:
        parts = parts[parts.index("images") + 1 :]
    if not parts or relative.is_absolute() or ".." in parts:
        return None
    return str(PurePosixPath(*parts))


def resolve_picture_file(root: Path, stored: str) -> Path | None:
    """The file a stored path points at, only if it exists inside `root` (the media folder)."""
    key = picture_key(stored)
    if key is None:
        return None
    base = (root / "images").resolve()
    target = (base / PurePosixPath(key)).resolve()
    if base not in target.parents or not target.is_file():
        return None
    return target


def get_pictures(request: Request) -> PictureLookup:
    pictures: PictureLookup | None = request.app.state.pictures
    if pictures is None:
        raise HTTPException(status_code=503, detail="pictures are not configured")
    return pictures


_KEEP = {"Cache-Control": "public, max-age=86400"}  # pictures change at most once a day


def _no_picture() -> HTTPException:
    """A cacheable 404: a list asks for one picture per row, and most products have none."""
    return HTTPException(status_code=404, detail="no picture for this product", headers=_KEEP)


# the box, its shop page or the registration it was stored under is another strength or variant of
# the brand: given only to who asks for a close picture, and says so next to it
_CLOSE = {"strength_conflict", "page_conflict", "same_brand"}
# a person who looked at the picture found another product, set by hand in the verification file
_NOT_THIS_PRODUCT = "wrong_product"


@router.get(
    "/products/{register_number}/picture",
    response_class=FileResponse,
    summary="The product's picture (404 when there is none)",
)
async def product_picture(
    register_number: str,
    pictures: Annotated[PictureLookup, Depends(get_pictures)],
    close: Annotated[
        bool,
        Query(
            description="Also give the box of another strength or variant of the same brand. "
            "Say next to it that the picture is approximate."
        ),
    ] = False,
) -> Response:
    stored = await pictures.find("SA", register_number)
    # A generated card is not the box: the app draws its own placeholder instead.
    if stored is None or stored.kind != "real" or stored.verification == _NOT_THIS_PRODUCT:
        raise _no_picture()
    if stored.verification in _CLOSE and not close:
        raise _no_picture()
    settings = get_settings()
    if settings.picture_base_url:
        # The files live in a public bucket (a host such as Vercel has no media folder).
        key = picture_key(stored.file_path)
        if key is None:
            raise _no_picture()
        return RedirectResponse(
            f"{settings.picture_base_url.rstrip('/')}/{key}",
            status_code=307,
            headers=_KEEP,
        )
    file = resolve_picture_file(Path(settings.media_dir), stored.file_path)
    if file is None:
        raise _no_picture()
    return FileResponse(
        file,
        media_type=stored.content_type,
        headers={**_KEEP, "X-Picture-Status": stored.status or ""},
    )
