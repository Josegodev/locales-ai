from __future__ import annotations

import re
import hashlib
import time
import uuid
from pathlib import Path
from typing import Any, Callable
from urllib.parse import quote

import requests

from app.config import settings
from app.image_errors import ImageClientError


_PROMPT_ID_PATTERN = re.compile(r"^[A-Za-z0-9_-]{1,128}$")
_OUTPUT_FILENAME_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,254}$")
_ALLOWED_OUTPUT_SUFFIXES = {".png", ".jpg", ".jpeg", ".webp"}
_ALLOWED_IMAGE_MEDIA_TYPES = {"image/png", "image/jpeg", "image/webp"}
_OUTPUT_SUBFOLDER = "NUCLEO"


def _url(path: str, settings_obj=settings) -> str:
    return f"{settings_obj.comfyui_api_base_url()}{path}"


def _timeout_seconds(settings_obj=settings, timeout_seconds: float | None = None) -> float:
    if timeout_seconds is not None:
        return timeout_seconds
    return settings_obj.effective_comfyui_timeout_seconds()


def _request(
    method: str,
    path: str,
    *,
    requests_module=requests,
    settings_obj=settings,
    timeout_seconds: float | None = None,
    **kwargs: Any,
) -> requests.Response:
    try:
        request_fn: Callable[..., requests.Response] = getattr(requests_module, method)
        return request_fn(
            _url(path, settings_obj),
            timeout=_timeout_seconds(settings_obj, timeout_seconds),
            **kwargs,
        )
    except requests.exceptions.ConnectionError as exc:
        raise ImageClientError(
            "image_backend_unavailable",
            "ComfyUI no está disponible",
        ) from exc
    except requests.exceptions.Timeout as exc:
        raise ImageClientError(
            "image_timeout",
            "ComfyUI ha agotado el tiempo de respuesta",
        ) from exc
    except requests.exceptions.RequestException as exc:
        raise ImageClientError("image_backend_unavailable", str(exc)) from exc


def _json_object(response: requests.Response) -> dict[str, Any]:
    try:
        payload = response.json()
    except ValueError as exc:
        raise ImageClientError(
            "image_invalid_response",
            "ComfyUI devolvió JSON inválido",
        ) from exc
    if not isinstance(payload, dict):
        raise ImageClientError(
            "image_invalid_response",
            "ComfyUI devolvió una respuesta no válida",
        )
    return payload


def _error_message(payload: dict[str, Any], status_code: int) -> str:
    raw_error = payload.get("error")
    if isinstance(raw_error, str) and raw_error.strip():
        return raw_error.strip()
    if isinstance(raw_error, dict):
        for key in ("message", "details", "type"):
            value = raw_error.get(key)
            if isinstance(value, str) and value.strip():
                return value.strip()
    raw_message = payload.get("message")
    if isinstance(raw_message, str) and raw_message.strip():
        return raw_message.strip()
    return f"ComfyUI devolvió HTTP {status_code}"


def _raise_for_status(response: requests.Response, *, workflow_request: bool = False) -> None:
    if response.status_code == 200:
        return
    try:
        payload = _json_object(response)
    except ImageClientError:
        payload = {}
    message = _error_message(payload, response.status_code)
    lowered = message.casefold()
    if "ckpt_name" in lowered or ("model" in lowered and "not found" in lowered):
        code = "image_model_not_found"
    elif workflow_request and response.status_code in {400, 422}:
        code = "image_invalid_workflow"
    elif response.status_code >= 500:
        code = "image_generation_failed"
    else:
        code = "image_invalid_response"
    raise ImageClientError(code, message)


def health(*, requests_module=requests, settings_obj=settings) -> dict[str, Any]:
    response = _request(
        "get",
        "/system_stats",
        requests_module=requests_module,
        settings_obj=settings_obj,
    )
    if response.status_code != 200:
        raise ImageClientError(
            "image_backend_unavailable",
            f"ComfyUI devolvió HTTP {response.status_code}",
        )
    _json_object(response)
    return {"status": "ok", "provider": "comfyui"}


def queue_prompt(
    workflow: dict[str, Any],
    *,
    client_id: str | None = None,
    requests_module=requests,
    settings_obj=settings,
) -> str:
    if not isinstance(workflow, dict) or not workflow:
        raise ImageClientError("image_invalid_workflow", "El workflow de imagen está vacío")

    response = _request(
        "post",
        "/prompt",
        json={"prompt": workflow, "client_id": client_id or uuid.uuid4().hex},
        requests_module=requests_module,
        settings_obj=settings_obj,
    )
    _raise_for_status(response, workflow_request=True)
    payload = _json_object(response)
    prompt_id = payload.get("prompt_id")
    if not isinstance(prompt_id, str) or not _PROMPT_ID_PATTERN.fullmatch(prompt_id):
        node_errors = payload.get("node_errors")
        if isinstance(node_errors, dict) and node_errors:
            raise ImageClientError(
                "image_invalid_workflow",
                "ComfyUI rechazó el workflow de imagen",
            )
        raise ImageClientError(
            "image_invalid_response",
            "ComfyUI no devolvió un prompt_id válido",
        )
    return prompt_id


def get_history(
    prompt_id: str,
    *,
    requests_module=requests,
    settings_obj=settings,
    timeout_seconds: float | None = None,
) -> dict[str, Any]:
    if not isinstance(prompt_id, str) or not _PROMPT_ID_PATTERN.fullmatch(prompt_id):
        raise ImageClientError("image_invalid_response", "prompt_id de ComfyUI no válido")
    response = _request(
        "get",
        f"/history/{quote(prompt_id, safe='')}",
        requests_module=requests_module,
        settings_obj=settings_obj,
        timeout_seconds=timeout_seconds,
    )
    _raise_for_status(response)
    return _json_object(response)


def wait_for_completion(
    prompt_id: str,
    *,
    requests_module=requests,
    settings_obj=settings,
    timeout_seconds: float | None = None,
    poll_interval_seconds: float = 0.25,
    monotonic_fn: Callable[[], float] = time.monotonic,
    sleep_fn: Callable[[float], None] = time.sleep,
) -> dict[str, Any]:
    timeout = _timeout_seconds(settings_obj, timeout_seconds)
    deadline = monotonic_fn() + timeout

    while True:
        remaining = deadline - monotonic_fn()
        if remaining <= 0:
            raise ImageClientError(
                "image_timeout",
                "La generación de imagen agotó el tiempo de espera",
            )

        history = get_history(
            prompt_id,
            requests_module=requests_module,
            settings_obj=settings_obj,
            timeout_seconds=remaining,
        )
        entry = history.get(prompt_id)
        if entry is None:
            if history:
                raise ImageClientError(
                    "image_invalid_response",
                    "El historial de ComfyUI no contiene el prompt solicitado",
                )
            sleep_fn(min(poll_interval_seconds, remaining))
            continue
        if not isinstance(entry, dict):
            raise ImageClientError(
                "image_invalid_response",
                "La entrada de historial de ComfyUI no es válida",
            )

        status = entry.get("status")
        if isinstance(status, dict):
            status_text = status.get("status_str")
            completed = status.get("completed")
            if status_text == "error":
                raise ImageClientError(
                    "image_generation_failed",
                    "ComfyUI informó un error durante la generación",
                )
            if completed is False:
                sleep_fn(min(poll_interval_seconds, remaining))
                continue

        outputs = entry.get("outputs")
        if not isinstance(outputs, dict):
            raise ImageClientError(
                "image_invalid_response",
                "ComfyUI completó el job sin outputs válidos",
            )
        return entry


def _extract_image_filename(entry: dict[str, Any]) -> str:
    outputs = entry.get("outputs")
    if not isinstance(outputs, dict):
        raise ImageClientError("image_invalid_response", "Outputs de ComfyUI no válidos")

    for node_id in sorted(outputs, key=str):
        node_output = outputs[node_id]
        if not isinstance(node_output, dict):
            continue
        images = node_output.get("images")
        if not isinstance(images, list):
            continue
        for image in images:
            if not isinstance(image, dict):
                continue
            filename = image.get("filename")
            if not isinstance(filename, str) or not filename.strip():
                continue
            normalized = filename.strip()
            if Path(normalized).name != normalized or "/" in normalized or "\\" in normalized:
                raise ImageClientError(
                    "image_invalid_response",
                    "ComfyUI devolvió un nombre de archivo no seguro",
                )
            return normalized

    raise ImageClientError(
        "image_invalid_response",
        "ComfyUI no devolvió ninguna imagen",
    )


def generate_image(
    workflow: dict[str, Any],
    *,
    requests_module=requests,
    settings_obj=settings,
    sleep_fn: Callable[[float], None] = time.sleep,
) -> dict[str, str]:
    prompt_id = queue_prompt(
        workflow,
        requests_module=requests_module,
        settings_obj=settings_obj,
    )
    entry = wait_for_completion(
        prompt_id,
        requests_module=requests_module,
        settings_obj=settings_obj,
        sleep_fn=sleep_fn,
    )
    return {
        "prompt_id": prompt_id,
        "image_filename": _extract_image_filename(entry),
    }


def upload_input_image(
    path: str | Path,
    *,
    requests_module=requests,
    settings_obj=settings,
) -> str:
    source = Path(path)
    if not source.is_file() or source.suffix.casefold() not in _ALLOWED_OUTPUT_SUFFIXES:
        raise ImageClientError(
            "reference_image_invalid",
            "La imagen de referencia local no es válida",
        )
    try:
        content = source.read_bytes()
    except OSError as exc:
        raise ImageClientError(
            "reference_image_unreadable",
            "No se pudo leer la imagen de referencia",
        ) from exc
    if not content:
        raise ImageClientError(
            "reference_image_invalid",
            "La imagen de referencia está vacía",
        )
    upload_name = (
        f"roleplay_reference_{hashlib.sha256(content).hexdigest()[:16]}"
        f"{source.suffix.casefold()}"
    )
    media_type = {
        ".png": "image/png",
        ".jpg": "image/jpeg",
        ".jpeg": "image/jpeg",
        ".webp": "image/webp",
    }[source.suffix.casefold()]
    response = _request(
        "post",
        "/upload/image",
        files={"image": (upload_name, content, media_type)},
        data={"type": "input", "overwrite": "true"},
        requests_module=requests_module,
        settings_obj=settings_obj,
    )
    _raise_for_status(response)
    payload = _json_object(response)
    returned_name = payload.get("name", upload_name)
    if not isinstance(returned_name, str):
        raise ImageClientError(
            "image_invalid_response",
            "ComfyUI no confirmó la referencia subida",
        )
    return _validate_output_filename(returned_name)


def _validate_output_filename(filename: str) -> str:
    if not isinstance(filename, str):
        raise ImageClientError("image_invalid_filename", "Nombre de imagen no válido")
    normalized = filename.strip()
    if (
        not normalized
        or "\x00" in normalized
        or ".." in normalized
        or Path(normalized).is_absolute()
        or Path(normalized).name != normalized
        or "/" in normalized
        or "\\" in normalized
        or not _OUTPUT_FILENAME_PATTERN.fullmatch(normalized)
        or Path(normalized).suffix.casefold() not in _ALLOWED_OUTPUT_SUFFIXES
    ):
        raise ImageClientError("image_invalid_filename", "Nombre de imagen no válido")
    return normalized


def get_output_image(
    filename: str,
    *,
    requests_module=requests,
    settings_obj=settings,
) -> dict[str, Any]:
    normalized = _validate_output_filename(filename)
    response = _request(
        "get",
        "/view",
        params={
            "filename": normalized,
            "subfolder": _OUTPUT_SUBFOLDER,
            "type": "output",
        },
        requests_module=requests_module,
        settings_obj=settings_obj,
    )
    if response.status_code == 404:
        raise ImageClientError("image_output_not_found", "Imagen no encontrada")
    if response.status_code != 200:
        raise ImageClientError(
            "image_invalid_response",
            f"ComfyUI devolvió HTTP {response.status_code} al recuperar la imagen",
        )

    media_type = response.headers.get("content-type", "").split(";", maxsplit=1)[0].strip().casefold()
    if media_type not in _ALLOWED_IMAGE_MEDIA_TYPES or not response.content:
        raise ImageClientError(
            "image_invalid_response",
            "ComfyUI no devolvió una imagen válida",
        )
    return {"content": response.content, "media_type": media_type}


def list_available_models(
    *,
    requests_module=requests,
    settings_obj=settings,
) -> list[str]:
    model_sources: set[str] = set()
    for node_name, input_name in (
        ("CheckpointLoaderSimple", "ckpt_name"),
        ("DiffusersLoader", "model_path"),
    ):
        response = _request(
            "get",
            f"/object_info/{node_name}",
            requests_module=requests_module,
            settings_obj=settings_obj,
        )
        _raise_for_status(response)
        payload = _json_object(response)
        try:
            raw_choices = payload[node_name]["input"]["required"][input_name][0]
        except (KeyError, IndexError, TypeError) as exc:
            raise ImageClientError(
                "image_invalid_response",
                f"ComfyUI no devolvió el catálogo de {node_name} esperado",
            ) from exc
        if not isinstance(raw_choices, list):
            raise ImageClientError(
                "image_invalid_response",
                f"El catálogo de {node_name} de ComfyUI no es válido",
            )
        model_sources.update(
            item.strip()
            for item in raw_choices
            if isinstance(item, str) and item.strip()
        )

    return sorted(
        model_sources,
        key=str.casefold,
    )
