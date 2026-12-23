from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Callable, TypeVar
from uuid import UUID

from fastapi import APIRouter, BackgroundTasks, Body, Depends, Header, HTTPException, Query, status
from fastapi.responses import StreamingResponse
from fastapi.security import HTTPAuthorizationCredentials

from app.auth import bearer_scheme, require_chat_access
from app.config import REPO_ROOT, settings
from app.roleplay.image_service import CharacterImageService
from app.roleplay.image_store import CharacterImageFileStore
from app.roleplay.schemas import (
    Character,
    CharacterCreate,
    CharacterPatch,
    DeleteResponse,
    Memory,
    MemoryCreate,
    MemoryPatch,
    Message,
    RoleplayChatRequest,
    RoleplayImage,
    RoleplayImageRequest,
    RoleplayRegenerateRequest,
    Session,
    SessionCreate,
    SessionDetail,
    SessionPatch,
)
from app.roleplay.store import (
    RoleplayBusyError,
    RoleplayConflictError,
    RoleplayNotFoundError,
    RoleplayStore,
    RoleplayStoreError,
)
from app.roleplay.service import RoleplayService


T = TypeVar("T")


def _require_access(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    authorization: str | None = Header(default=None),
) -> None:
    require_chat_access(credentials, auth_header_present=authorization is not None)


router = APIRouter(prefix="/api/roleplay", dependencies=[Depends(_require_access)])


@lru_cache(maxsize=1)
def get_roleplay_store() -> RoleplayStore:
    return RoleplayStore(settings.roleplay_db_path)


def get_roleplay_service(
    store: RoleplayStore = Depends(get_roleplay_store),
) -> RoleplayService:
    return RoleplayService(
        store,
        character_image_service=get_character_image_service(store),
    )


def get_character_image_service(
    store: RoleplayStore = Depends(get_roleplay_store),
) -> CharacterImageService:
    configured_db = Path(settings.roleplay_db_path)
    configured_db = configured_db if configured_db.is_absolute() else REPO_ROOT / configured_db
    images_root = (
        settings.roleplay_images_path()
        if store.db_path.resolve() == configured_db.resolve()
        else store.db_path.parent / "images"
    )
    return CharacterImageService(
        store,
        file_store=CharacterImageFileStore(
            images_root,
            max_bytes=settings.rolchat_image_max_mb * 1024 * 1024,
        ),
    )


def _call_store(operation: Callable[[], T]) -> T:
    error: RoleplayStoreError
    try:
        return operation()
    except RoleplayNotFoundError as exc:
        http_status = status.HTTP_404_NOT_FOUND
        error = exc
    except RoleplayConflictError as exc:
        http_status = status.HTTP_409_CONFLICT
        error = exc
    except RoleplayBusyError as exc:
        http_status = status.HTTP_409_CONFLICT
        error = exc
    except RoleplayStoreError as exc:
        http_status = status.HTTP_400_BAD_REQUEST
        error = exc
    raise HTTPException(
        status_code=http_status,
        detail={"status": "error", "code": error.code, "message": error.message},
    ) from error


@router.get("/characters", response_model=list[Character])
def list_characters(store: RoleplayStore = Depends(get_roleplay_store)) -> list[Character]:
    return _call_store(store.list_characters)


@router.post("/characters", response_model=Character, status_code=status.HTTP_201_CREATED)
def create_character(
    request: CharacterCreate,
    store: RoleplayStore = Depends(get_roleplay_store),
    image_service: CharacterImageService = Depends(get_character_image_service),
) -> Character:
    character = _call_store(lambda: store.create_character(request))
    _call_store(lambda: image_service.ensure_character_directory(str(character.id)))
    return character


@router.get("/characters/{character_id}", response_model=Character)
def get_character(
    character_id: UUID,
    store: RoleplayStore = Depends(get_roleplay_store),
) -> Character:
    return _call_store(lambda: store.get_character(str(character_id)))


@router.patch("/characters/{character_id}", response_model=Character)
def update_character(
    character_id: UUID,
    request: CharacterPatch,
    store: RoleplayStore = Depends(get_roleplay_store),
) -> Character:
    return _call_store(lambda: store.update_character(str(character_id), request))


@router.delete("/characters/{character_id}", response_model=DeleteResponse)
def delete_character(
    character_id: UUID,
    store: RoleplayStore = Depends(get_roleplay_store),
) -> DeleteResponse:
    _call_store(lambda: store.delete_character(str(character_id)))
    return DeleteResponse(id=character_id)


@router.get("/sessions", response_model=list[Session])
def list_sessions(
    character_id: UUID | None = Query(default=None),
    store: RoleplayStore = Depends(get_roleplay_store),
) -> list[Session]:
    return _call_store(
        lambda: store.list_sessions(str(character_id) if character_id is not None else None)
    )


@router.post("/sessions", response_model=Session, status_code=status.HTTP_201_CREATED)
def create_session(
    request: SessionCreate,
    store: RoleplayStore = Depends(get_roleplay_store),
) -> Session:
    return _call_store(
        lambda: store.create_session(
            request,
            default_auto_image=settings.roleplay_auto_image,
            default_frequency=settings.roleplay_image_frequency,
        )
    )


@router.get("/sessions/{session_id}", response_model=SessionDetail)
def get_session(
    session_id: UUID,
    store: RoleplayStore = Depends(get_roleplay_store),
) -> SessionDetail:
    return _call_store(lambda: store.get_session_detail(str(session_id)))


@router.patch("/sessions/{session_id}", response_model=Session)
def update_session(
    session_id: UUID,
    request: SessionPatch,
    store: RoleplayStore = Depends(get_roleplay_store),
) -> Session:
    return _call_store(lambda: store.update_session(str(session_id), request))


@router.delete("/sessions/{session_id}", response_model=DeleteResponse)
def delete_session(
    session_id: UUID,
    store: RoleplayStore = Depends(get_roleplay_store),
) -> DeleteResponse:
    _call_store(lambda: store.delete_session(str(session_id)))
    return DeleteResponse(id=session_id)


@router.get("/sessions/{session_id}/messages", response_model=list[Message])
def list_messages(
    session_id: UUID,
    store: RoleplayStore = Depends(get_roleplay_store),
) -> list[Message]:
    _call_store(lambda: store.get_session(str(session_id)))
    return _call_store(lambda: store.list_messages(str(session_id)))


@router.post("/sessions/{session_id}/chat/stream")
def chat_stream(
    session_id: UUID,
    request: RoleplayChatRequest,
    service: RoleplayService = Depends(get_roleplay_service),
) -> StreamingResponse:
    prepared = _call_store(lambda: service.prepare_turn(str(session_id), request))
    return StreamingResponse(
        service.stream_prepared_turn(prepared),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.post("/messages/{message_id}/regenerate")
def regenerate_message(
    message_id: UUID,
    request: RoleplayRegenerateRequest | None = Body(default=None),
    service: RoleplayService = Depends(get_roleplay_service),
) -> StreamingResponse:
    prepared = _call_store(
        lambda: service.prepare_regeneration(
            str(message_id),
            request or RoleplayRegenerateRequest(),
        )
    )
    return StreamingResponse(
        service.stream_prepared_turn(prepared),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.post(
    "/messages/{message_id}/image",
    response_model=RoleplayImage,
    status_code=status.HTTP_202_ACCEPTED,
)
def generate_message_image(
    message_id: UUID,
    background_tasks: BackgroundTasks,
    request: RoleplayImageRequest | None = Body(default=None),
    service: RoleplayService = Depends(get_roleplay_service),
) -> RoleplayImage:
    image = _call_store(
        lambda: service.prepare_manual_image(
            str(message_id),
            request or RoleplayImageRequest(),
        )
    )
    background_tasks.add_task(service.process_image, str(image.id))
    return image


@router.post(
    "/images/{image_id}/retry",
    response_model=RoleplayImage,
    status_code=status.HTTP_202_ACCEPTED,
)
def retry_image(
    image_id: UUID,
    background_tasks: BackgroundTasks,
    service: RoleplayService = Depends(get_roleplay_service),
) -> RoleplayImage:
    image = _call_store(lambda: service.retry_image(str(image_id)))
    background_tasks.add_task(service.process_image, str(image.id))
    return image


@router.get("/images/{image_id}", response_model=RoleplayImage)
def get_image(
    image_id: UUID,
    store: RoleplayStore = Depends(get_roleplay_store),
) -> RoleplayImage:
    return _call_store(lambda: store.get_image(str(image_id)))


@router.get("/sessions/{session_id}/memories", response_model=list[Memory])
def list_memories(
    session_id: UUID,
    include_inactive: bool = Query(default=False),
    store: RoleplayStore = Depends(get_roleplay_store),
) -> list[Memory]:
    _call_store(lambda: store.get_session(str(session_id)))
    return _call_store(
        lambda: store.list_memories(str(session_id), include_inactive=include_inactive)
    )


@router.post(
    "/sessions/{session_id}/memories",
    response_model=Memory,
    status_code=status.HTTP_201_CREATED,
)
def create_memory(
    session_id: UUID,
    request: MemoryCreate,
    store: RoleplayStore = Depends(get_roleplay_store),
) -> Memory:
    return _call_store(lambda: store.create_memory(str(session_id), request))


@router.patch("/memories/{memory_id}", response_model=Memory)
def update_memory(
    memory_id: UUID,
    request: MemoryPatch,
    store: RoleplayStore = Depends(get_roleplay_store),
) -> Memory:
    return _call_store(lambda: store.update_memory(str(memory_id), request))


@router.delete("/memories/{memory_id}", response_model=DeleteResponse)
def delete_memory(
    memory_id: UUID,
    store: RoleplayStore = Depends(get_roleplay_store),
) -> DeleteResponse:
    _call_store(lambda: store.delete_memory(str(memory_id)))
    return DeleteResponse(id=memory_id)
