from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile, status
from fastapi.responses import FileResponse

from app.roleplay.image_models import (
    CharacterImage,
    CharacterImageDeleteResponse,
    CharacterImageList,
    CharacterImagePatch,
    CharacterImageSyncResult,
)
from app.roleplay.image_service import CharacterImageService
from app.roleplay.router import _call_store, _require_access, get_character_image_service


router = APIRouter(prefix="/api/roleplay", dependencies=[Depends(_require_access)])


@router.get("/characters/{character_id}/images", response_model=CharacterImageList)
def list_character_images(
    character_id: UUID,
    service: CharacterImageService = Depends(get_character_image_service),
) -> CharacterImageList:
    images = _call_store(lambda: service.list_character_images(str(character_id)))
    return CharacterImageList(character_id=character_id, images=images)


@router.post(
    "/characters/{character_id}/images",
    response_model=CharacterImage,
    status_code=status.HTTP_201_CREATED,
)
async def add_character_image(
    character_id: UUID,
    file: UploadFile = File(...),
    image_type: str = Form(default="reference"),
    is_primary: bool = Form(default=False),
    service: CharacterImageService = Depends(get_character_image_service),
) -> CharacterImage:
    if image_type != "reference":
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={
                "status": "error",
                "code": "image_type_not_supported",
                "message": "La subida manual solo admite imágenes de referencia",
            },
        )
    content = await file.read(service.file_store.max_bytes + 1)
    await file.close()
    try:
        return _call_store(
            lambda: service.add_reference_image(
                str(character_id),
                content=content,
                original_filename=file.filename or "",
                declared_mime=file.content_type,
                is_primary=is_primary,
            )
        )
    except HTTPException as exc:
        detail = exc.detail if isinstance(exc.detail, dict) else {}
        if detail.get("code") == "image_too_large":
            exc.status_code = status.HTTP_413_CONTENT_TOO_LARGE
        raise


@router.post(
    "/characters/{character_id}/images/sync",
    response_model=CharacterImageSyncResult,
)
def sync_character_images(
    character_id: UUID,
    service: CharacterImageService = Depends(get_character_image_service),
) -> CharacterImageSyncResult:
    return _call_store(lambda: service.sync_character_images(str(character_id)))


@router.patch(
    "/characters/{character_id}/images/{image_id}",
    response_model=CharacterImage,
)
def update_character_image(
    character_id: UUID,
    image_id: int,
    request: CharacterImagePatch,
    service: CharacterImageService = Depends(get_character_image_service),
) -> CharacterImage:
    image: CharacterImage | None = None
    if request.image_type is not None:
        image = _call_store(
            lambda: service.set_image_type(
                str(character_id),
                image_id,
                request.image_type,
            )
        )
    if request.is_primary:
        image = _call_store(
            lambda: service.set_primary_image(str(character_id), image_id)
        )
    if image is None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={
                "status": "error",
                "code": "character_image_patch_empty",
                "message": "No se indicó ningún cambio de imagen",
            },
        )
    return image


@router.delete(
    "/characters/{character_id}/images/{image_id}",
    response_model=CharacterImageDeleteResponse,
)
def delete_character_image(
    character_id: UUID,
    image_id: int,
    service: CharacterImageService = Depends(get_character_image_service),
) -> CharacterImageDeleteResponse:
    _call_store(lambda: service.delete_character_image(str(character_id), image_id))
    return CharacterImageDeleteResponse(id=image_id)


@router.get("/images/{character_id}/{image_id}", response_class=FileResponse)
def serve_character_image(
    character_id: UUID,
    image_id: int,
    service: CharacterImageService = Depends(get_character_image_service),
) -> FileResponse:
    path, media_type = _call_store(
        lambda: service.resolve_image_file(str(character_id), image_id)
    )
    return FileResponse(path, media_type=media_type)


__all__ = ["router"]
