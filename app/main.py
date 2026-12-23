from contextlib import asynccontextmanager

from DB.chunks.document_context import build_document_prompt
from app import chat_eval_runner as chat_eval_runner
from app.api import (
    chat_router,
    chat_runs_router as api_chat_runs_router,
    evals_router,
    health_router,
    images_router,
    models_router,
    roleplay_router,
    roleplay_images_router,
    traces_router,
)
from app.chat import ChatDependencies, ChatService
from app.adapters import comfyui_client
from app.chat_runs.router import router as chat_runs_router
from app.config import settings
from app.evals.router import router as runs_router
from app import image_runtime
from app.llm_client import ask_chat, resolve_provider_model
from app.llm_client import list_chat_models as list_chat_models
from app.observability.chat_runs import clear_chat_runs as clear_chat_runs
from app.observability.chat_runs import list_chat_runs, save_chat_run
from app.observability.logging import get_logger, log_event
from app.observability.image_runs import save_image_run
from app.observability.trace import new_trace_id
from app.rag_client import query_remote_rag
from app.schemas import (
    ChatRequest,
    ChatResponse,
    ImageGenerationRequest,
    ImageGenerationResponse,
    ImageHealthResponse,
    ImageModelListResponse,
)
from app.tools.create_document import create_document_tool
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware


@asynccontextmanager
async def lifespan(_app: FastAPI):
    log_runtime_configuration()
    yield


app = FastAPI(title="Local LLM Gateway", lifespan=lifespan)

LOCAL_FRONTEND_FALLBACK_ORIGINS = [
    "http://localhost:5173",
    "http://127.0.0.1:5173",
    "http://localhost:3000",
    "http://127.0.0.1:3000",
    "http://localhost:5500",
    "http://127.0.0.1:5500",
]


def _merge_origins(*origin_lists: list[str]) -> list[str]:
    merged: list[str] = []
    for origin_list in origin_lists:
        for origin in origin_list:
            if origin not in merged:
                merged.append(origin)
    return merged


def _resolve_cors_allowed_origins() -> list[str]:
    configured_origins = settings.frontend_allowed_origins()
    if configured_origins:
        if configured_origins == ["*"]:
            return ["*"]
        app_env = settings.app_env.strip().lower()
        if app_env in {"local", "dev"}:
            return _merge_origins(configured_origins, LOCAL_FRONTEND_FALLBACK_ORIGINS)
        return configured_origins

    app_env = settings.app_env.strip().lower()
    if app_env in {"local", "dev"}:
        return LOCAL_FRONTEND_FALLBACK_ORIGINS

    return []


def _configure_cors(application: FastAPI) -> None:
    application.add_middleware(
        CORSMiddleware,
        allow_origins=_resolve_cors_allowed_origins(),
        allow_credentials=False,
        allow_methods=["GET", "POST", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["*"],
    )


_configure_cors(app)
app.include_router(runs_router, prefix="/api")
app.include_router(chat_runs_router, prefix="/api")
app.include_router(health_router)
app.include_router(images_router)
app.include_router(models_router)
app.include_router(traces_router)
app.include_router(api_chat_runs_router)
app.include_router(evals_router)
app.include_router(roleplay_router)
app.include_router(roleplay_images_router)
app.include_router(chat_router)


@app.middleware("http")
async def log_rejected_cors_preflight(request: Request, call_next):
    response = await call_next(request)

    if request.method == "OPTIONS" and response.status_code == 400:
        log_event(
            component="http.cors",
            event="cors_preflight_rejected",
            level=30,
            path=request.url.path,
            origin=request.headers.get("origin"),
            access_control_request_method=request.headers.get("access-control-request-method"),
            access_control_request_headers=request.headers.get("access-control-request-headers"),
        )

    return response


def _build_chat_dependencies() -> ChatDependencies:
    return ChatDependencies(
        ask_chat=ask_chat,
        build_document_prompt=build_document_prompt,
        query_remote_rag=query_remote_rag,
        resolve_provider_model=resolve_provider_model,
        list_chat_runs=list_chat_runs,
        save_chat_run=save_chat_run,
        log_event=log_event,
        new_trace_id=new_trace_id,
        settings=settings,
        create_document_tool=create_document_tool,
        run_image_request=image_runtime.run_image_request,
    )


def _build_chat_service() -> ChatService:
    return ChatService(_build_chat_dependencies())


def run_chat_request(
    request: ChatRequest,
    *,
    persist_trace: bool = True,
) -> ChatResponse:
    return _build_chat_service().run_chat_request(request, persist_trace=persist_trace)


def _run_chat_request(
    request: ChatRequest,
    *,
    persist_trace: bool = True,
) -> ChatResponse:
    return run_chat_request(request, persist_trace=persist_trace)


def run_image_generation(request: ImageGenerationRequest) -> ImageGenerationResponse:
    return image_runtime.run_image_request(
        request,
        generate_image_fn=comfyui_client.generate_image,
        save_image_run_fn=save_image_run,
        log_event_fn=log_event,
        new_trace_id_fn=new_trace_id,
        settings_obj=settings,
    )


def get_image_health() -> ImageHealthResponse:
    return image_runtime.image_health(
        health_fn=comfyui_client.health,
        settings_obj=settings,
    )


def get_image_output(filename: str) -> dict:
    return comfyui_client.get_output_image(filename, settings_obj=settings)


def list_image_models() -> ImageModelListResponse:
    return image_runtime.list_image_models(
        list_available_models_fn=comfyui_client.list_available_models,
        settings_obj=settings,
    )


def log_runtime_configuration() -> None:
    configured = str(bool(settings.jose_dev_token)).lower()
    get_logger().info("JOSE_DEV_TOKEN configured: %s", configured)
    get_logger().info("Gateway runtime enabled for chat and local image generation.")
    try:
        from app.roleplay.router import get_character_image_service, get_roleplay_store

        image_service = get_character_image_service(get_roleplay_store())
        image_service.discover_character_image_folders()
        image_service.audit_character_image_store()
    except Exception as exc:
        log_event(
            component="roleplay.image_store",
            event="audit_failed",
            level=30,
            error_code="image_store_audit_failed",
            error_message=str(exc),
        )
