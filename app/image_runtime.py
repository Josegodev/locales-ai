from __future__ import annotations

import logging
import secrets
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from fastapi import HTTPException

from app.adapters import comfyui_client
from app.config import settings
from app.image_errors import ImageClientError
from app.image_workflows import build_image_workflow
from app.observability.image_runs import save_image_run
from app.observability.logging import log_event
from app.observability.trace import new_trace_id
from app.schemas import (
    IMAGE_SEED_MAX,
    ImageGenerationRequest,
    ImageGenerationResponse,
    ImageHealthResponse,
    ImageModelListResponse,
)


SUPPORTED_IMAGE_MODELS = ("flux", "sdxl", "anime")


def _prompt_preview(prompt: str, limit: int = 200) -> str:
    normalized = " ".join(prompt.split())
    if len(normalized) <= limit:
        return normalized
    return normalized[:limit].rstrip() + "..."


def _new_seed() -> int:
    return secrets.randbelow(IMAGE_SEED_MAX + 1)


def _safe_output_filename(value: Any) -> str:
    if not isinstance(value, str):
        raise ImageClientError("image_invalid_response", "ComfyUI no devolvió image_filename")
    filename = value.strip()
    if not filename or Path(filename).name != filename or "/" in filename or "\\" in filename:
        raise ImageClientError(
            "image_invalid_response",
            "ComfyUI devolvió un nombre de archivo no seguro",
        )
    return filename


def _http_status_for_error(code: str) -> int:
    if code == "image_model_not_found":
        return 422
    if code == "image_backend_unavailable":
        return 503
    if code == "image_timeout":
        return 504
    if code in {"reference_image_invalid", "reference_image_unreadable"}:
        return 422
    if code in {"image_invalid_workflow", "image_generation_failed", "image_invalid_response"}:
        return 502
    return 500


def run_image_request(
    request: ImageGenerationRequest,
    *,
    trace_id: str | None = None,
    source: str = "api",
    command: str | None = None,
    generate_image_fn: Callable[..., dict[str, Any]] = comfyui_client.generate_image,
    upload_reference_fn: Callable[..., str] = comfyui_client.upload_input_image,
    build_workflow_fn: Callable[..., dict[str, Any]] = build_image_workflow,
    save_image_run_fn: Callable[..., Any] = save_image_run,
    log_event_fn: Callable[..., None] = log_event,
    new_trace_id_fn: Callable[[], str] = new_trace_id,
    new_seed_fn: Callable[[], int] = _new_seed,
    monotonic_fn: Callable[[], float] = time.monotonic,
    settings_obj=settings,
    reference_image_path: str | Path | None = None,
) -> ImageGenerationResponse:
    trace_id = trace_id or new_trace_id_fn()
    started_at = monotonic_fn()
    model = request.model or settings_obj.image_default_model
    width = request.width if request.width is not None else settings_obj.image_default_width
    height = request.height if request.height is not None else settings_obj.image_default_height
    steps = request.steps if request.steps is not None else settings_obj.image_default_steps
    seed = request.seed if request.seed is not None else new_seed_fn()
    output_filename: str | None = None
    status = "error"
    error_code: str | None = None

    log_event_fn(
        component="fastapi.image",
        event="image_generation_started",
        trace_id=trace_id,
        provider="comfyui",
        model=model,
        width=width,
        height=height,
        steps=steps,
        seed=seed,
    )

    try:
        checkpoint = settings_obj.effective_image_checkpoint(model)
        if checkpoint is None:
            raise ImageClientError(
                "image_model_not_found",
                f"El modelo {model} no tiene checkpoint configurado",
            )

        workflow_options: dict[str, Any] = {
            "model": model,
            "checkpoint": checkpoint,
            "prompt": request.prompt,
            "negative_prompt": request.negative_prompt,
            "width": width,
            "height": height,
            "steps": steps,
            "cfg": request.cfg,
            "seed": seed,
            "sampler": request.sampler,
            "scheduler": request.scheduler,
        }
        if reference_image_path is not None:
            workflow_options["reference_image_name"] = upload_reference_fn(
                reference_image_path,
                settings_obj=settings_obj,
            )
        workflow = build_workflow_fn(
            **workflow_options,
        )
        result = generate_image_fn(workflow, settings_obj=settings_obj)
        if not isinstance(result, dict):
            raise ImageClientError(
                "image_invalid_response",
                "El adapter de ComfyUI devolvió una respuesta no válida",
            )
        output_filename = _safe_output_filename(result.get("image_filename"))
        status = "completed"
        generation_time_seconds = round(monotonic_fn() - started_at, 3)
        return ImageGenerationResponse(
            trace_id=trace_id,
            status="completed",
            provider="comfyui",
            model=model,
            image_filename=output_filename,
            seed=seed,
            width=width,
            height=height,
            steps=steps,
            generation_time_seconds=generation_time_seconds,
        )
    except ImageClientError as exc:
        error_code = exc.code
        raise HTTPException(
            status_code=_http_status_for_error(exc.code),
            detail={
                "trace_id": trace_id,
                "status": "error",
                "code": exc.code,
                "message": exc.message,
            },
        ) from exc
    except Exception as exc:
        error_code = "image_internal_error"
        log_event_fn(
            component="fastapi.image",
            event="image_generation_internal_error",
            trace_id=trace_id,
            level=logging.ERROR,
            error_code=error_code,
            error_message=str(exc),
        )
        raise HTTPException(
            status_code=500,
            detail={
                "trace_id": trace_id,
                "status": "error",
                "code": error_code,
                "message": "Error interno durante la generación de imagen",
            },
        ) from exc
    finally:
        generation_time_seconds = round(monotonic_fn() - started_at, 3)
        run_payload = {
            "trace_id": trace_id,
            "created_at": datetime.now(timezone.utc).isoformat(),
            "source": source,
            "command": command,
            "provider": "comfyui",
            "model": model,
            "prompt_preview": _prompt_preview(request.prompt),
            "seed": seed,
            "width": width,
            "height": height,
            "steps": steps,
            "status": status,
            "generation_time_seconds": generation_time_seconds,
            "output_filename": output_filename,
            "error_code": error_code,
            "reference_used": reference_image_path is not None,
        }
        try:
            save_image_run_fn(run_payload)
        except Exception as persist_exc:
            log_event_fn(
                component="fastapi.image.run",
                event="image_run_persist_failed",
                trace_id=trace_id,
                level=logging.WARNING,
                error_code="image_run_persist_failed",
                error_message=str(persist_exc),
            )

        log_event_fn(
            component="fastapi.image",
            event="image_generation_completed" if status == "completed" else "image_generation_failed",
            trace_id=trace_id,
            provider="comfyui",
            model=model,
            width=width,
            height=height,
            steps=steps,
            seed=seed,
            status=status,
            generation_time_seconds=generation_time_seconds,
            error_code=error_code,
        )


def image_health(
    *,
    health_fn: Callable[..., dict[str, Any]] = comfyui_client.health,
    settings_obj=settings,
) -> ImageHealthResponse:
    try:
        health_fn(settings_obj=settings_obj)
    except ImageClientError as exc:
        return ImageHealthResponse(
            status="unavailable",
            error_code=exc.code,
            error_message=exc.message,
        )
    return ImageHealthResponse(status="ok")


def list_image_models(
    *,
    list_available_models_fn: Callable[..., list[str]] = comfyui_client.list_available_models,
    settings_obj=settings,
) -> ImageModelListResponse:
    error: ImageClientError | None = None
    try:
        available_checkpoints = set(list_available_models_fn(settings_obj=settings_obj))
    except ImageClientError as exc:
        available_checkpoints = set()
        error = exc

    items: list[dict[str, Any]] = []
    for model in SUPPORTED_IMAGE_MODELS:
        checkpoint = settings_obj.effective_image_checkpoint(model)
        items.append(
            {
                "provider": "comfyui",
                "model": model,
                "label": f"{model.upper()} · {checkpoint}" if checkpoint else model.upper(),
                "checkpoint": checkpoint,
                "configured": checkpoint is not None,
                "available": None if error is not None else bool(checkpoint and checkpoint in available_checkpoints),
                "is_default": model == settings_obj.image_default_model,
            }
        )

    return ImageModelListResponse(
        status="unavailable" if error is not None else "ok",
        items=items,
        error_code=error.code if error is not None else None,
        error_message=error.message if error is not None else None,
    )
