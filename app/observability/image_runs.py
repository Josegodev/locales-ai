from __future__ import annotations

import json
import os
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.config import settings


REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_IMAGE_RUNS_PATH = REPO_ROOT / "IMAGE_RUNS"
IMAGE_RUN_VERSION = "image_run.v1"


class ImageRunRecord(BaseModel):
    model_config = ConfigDict(extra="forbid")

    version: str = IMAGE_RUN_VERSION
    trace_id: str
    created_at: str
    source: Literal["api", "chat"] = "api"
    command: Literal["image", "anime"] | None = None
    provider: Literal["comfyui"] = "comfyui"
    model: Literal["flux", "sdxl", "anime"]
    prompt_preview: str = Field(max_length=203)
    seed: int
    width: int
    height: int
    steps: int
    status: Literal["completed", "error"]
    generation_time_seconds: float
    output_filename: str | None = None
    error_code: str | None = None

    @field_validator("output_filename")
    @classmethod
    def validate_output_filename(cls, value: str | None) -> str | None:
        if value is None:
            return None
        filename = value.strip()
        if not filename or Path(filename).name != filename or "/" in filename or "\\" in filename:
            raise ValueError("image_output_filename_invalid")
        return filename


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _safe_trace_id(trace_id: str) -> str:
    normalized = re.sub(r"[^A-Za-z0-9_-]+", "_", trace_id.strip())
    return normalized or "trace"


def resolve_image_runs_path(path: Path | None = None, *, settings_obj=settings) -> Path:
    if path is not None:
        return path

    for env_name in ("IMAGE_RUNS_DIR", "IMAGE_RUNS_PATH"):
        raw_value = os.getenv(env_name)
        if isinstance(raw_value, str) and raw_value.strip():
            candidate = Path(raw_value.strip())
            return candidate if candidate.is_absolute() else REPO_ROOT / candidate

    configured = settings_obj.image_runs_path.strip()
    candidate = Path(configured or "IMAGE_RUNS")
    return candidate if candidate.is_absolute() else REPO_ROOT / candidate


def save_image_run(
    payload: dict[str, Any],
    *,
    path: Path | None = None,
    settings_obj=settings,
) -> Path:
    normalized_payload = dict(payload)
    normalized_payload.setdefault("created_at", _utc_now().isoformat())
    record = ImageRunRecord(**normalized_payload)
    output_dir = resolve_image_runs_path(path, settings_obj=settings_obj)
    output_dir.mkdir(parents=True, exist_ok=True)
    timestamp = _utc_now().strftime("%Y%m%dT%H%M%S%fZ")
    output_path = output_dir / f"image_run_{timestamp}_{_safe_trace_id(record.trace_id)}.json"
    output_path.write_text(
        json.dumps(record.model_dump(), ensure_ascii=True, indent=2) + "\n",
        encoding="utf-8",
    )
    return output_path


__all__ = [
    "DEFAULT_IMAGE_RUNS_PATH",
    "IMAGE_RUN_VERSION",
    "ImageRunRecord",
    "resolve_image_runs_path",
    "save_image_run",
]
