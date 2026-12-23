from __future__ import annotations

from typing import Any

from app.image_errors import ImageClientError


MODEL_DEFAULTS: dict[str, dict[str, str | float]] = {
    "flux": {
        "cfg": 1.0,
        "sampler": "euler",
        "scheduler": "simple",
    },
    "sdxl": {
        "cfg": 7.0,
        "sampler": "euler",
        "scheduler": "normal",
    },
    "anime": {
        "cfg": 7.0,
        "sampler": "euler",
        "scheduler": "normal",
    },
}


def build_image_workflow(
    *,
    model: str,
    checkpoint: str,
    prompt: str,
    negative_prompt: str | None,
    width: int,
    height: int,
    steps: int,
    cfg: float | None,
    seed: int,
    sampler: str | None,
    scheduler: str | None,
    reference_image_name: str | None = None,
) -> dict[str, dict[str, Any]]:
    defaults = MODEL_DEFAULTS.get(model)
    if defaults is None:
        raise ImageClientError("image_model_not_found", f"Modelo de imagen no soportado: {model}")
    if not checkpoint.strip():
        raise ImageClientError("image_model_not_found", f"Checkpoint no configurado para: {model}")

    selected_cfg = float(defaults["cfg"] if cfg is None else cfg)
    selected_sampler = sampler or str(defaults["sampler"])
    selected_scheduler = scheduler or str(defaults["scheduler"])
    loader = (
        {
            "class_type": "DiffusersLoader",
            "inputs": {"model_path": checkpoint.strip()},
        }
        if model == "anime"
        else {
            "class_type": "CheckpointLoaderSimple",
            "inputs": {"ckpt_name": checkpoint.strip()},
        }
    )

    workflow: dict[str, dict[str, Any]] = {
        "3": {
            "class_type": "KSampler",
            "inputs": {
                "seed": seed,
                "steps": steps,
                "cfg": selected_cfg,
                "sampler_name": selected_sampler,
                "scheduler": selected_scheduler,
                "denoise": 0.65 if reference_image_name else 1.0,
                "model": ["4", 0],
                "positive": ["6", 0],
                "negative": ["7", 0],
                "latent_image": ["12", 0] if reference_image_name else ["5", 0],
            },
        },
        "4": loader,
        "5": {
            "class_type": "EmptyLatentImage",
            "inputs": {"width": width, "height": height, "batch_size": 1},
        },
        "6": {
            "class_type": "CLIPTextEncode",
            "inputs": {"text": prompt, "clip": ["4", 1]},
        },
        "7": {
            "class_type": "CLIPTextEncode",
            "inputs": {"text": negative_prompt or "", "clip": ["4", 1]},
        },
        "8": {
            "class_type": "VAEDecode",
            "inputs": {"samples": ["3", 0], "vae": ["4", 2]},
        },
        "9": {
            "class_type": "SaveImage",
            "inputs": {"filename_prefix": f"NUCLEO/{model}", "images": ["8", 0]},
        },
    }
    if reference_image_name:
        workflow.update(
            {
                "10": {
                    "class_type": "LoadImage",
                    "inputs": {"image": reference_image_name},
                },
                "11": {
                    "class_type": "ImageScale",
                    "inputs": {
                        "upscale_method": "lanczos",
                        "width": width,
                        "height": height,
                        "crop": "center",
                        "image": ["10", 0],
                    },
                },
                "12": {
                    "class_type": "VAEEncode",
                    "inputs": {"pixels": ["11", 0], "vae": ["4", 2]},
                },
            }
        )
    return workflow


__all__ = ["MODEL_DEFAULTS", "build_image_workflow"]
