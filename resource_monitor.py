"""Lectura local y sin dependencias de recursos usados por NUCLEO y Ollama."""

from __future__ import annotations

import csv
import os
from pathlib import Path
import subprocess
from typing import Any

import requests


PROC_ROOT = Path("/proc")


def bytes_label(value: int | float | None) -> str:
    if not isinstance(value, (int, float)) or value < 0:
        return "n/d"
    amount = float(value)
    for unit in ("B", "KiB", "MiB", "GiB", "TiB"):
        if amount < 1024 or unit == "TiB":
            return f"{amount:.1f} {unit}"
        amount /= 1024
    return "n/d"


def parse_meminfo(text: str) -> tuple[int, int]:
    values: dict[str, int] = {}
    for line in text.splitlines():
        key, separator, raw_value = line.partition(":")
        if not separator:
            continue
        parts = raw_value.strip().split()
        if parts and parts[0].isdigit():
            values[key] = int(parts[0]) * 1024

    total = values.get("MemTotal")
    available = values.get("MemAvailable")
    if total is None or available is None or available > total:
        raise ValueError("/proc/meminfo no contiene memoria válida")
    return total, total - available


def parse_cpu_line(text: str) -> tuple[int, int]:
    first_line = text.splitlines()[0] if text else ""
    fields = first_line.split()
    if not fields or fields[0] != "cpu" or len(fields) < 5:
        raise ValueError("/proc/stat no contiene CPU válida")
    values = [int(value) for value in fields[1:]]
    idle = values[3] + (values[4] if len(values) > 4 else 0)
    return sum(values), idle


def cpu_percent(previous: tuple[int, int] | None, current: tuple[int, int]) -> float | None:
    if previous is None:
        return None
    total_delta = current[0] - previous[0]
    idle_delta = current[1] - previous[1]
    if total_delta <= 0:
        return None
    used = 100 * (total_delta - idle_delta) / total_delta
    return round(max(0.0, min(100.0, used)), 1)


def classify_process(command: str, *, own_pid: bool = False) -> str | None:
    lowered = command.casefold()
    if own_pid:
        return "Interfaz"
    if "ollama" in lowered:
        return "Ollama"
    if "localesp" in lowered and ("uvicorn" in lowered or "app.main:app" in lowered):
        return "LocalEsp backend"
    if "uvicorn" in lowered or "app.main:app" in lowered:
        return "NUCLEO backend"
    return None


def parse_running_models(payload: Any) -> list[dict[str, Any]]:
    if not isinstance(payload, dict) or not isinstance(payload.get("models"), list):
        raise ValueError("Ollama devolvió una lista de modelos inválida")

    models: list[dict[str, Any]] = []
    for raw_model in payload["models"]:
        if not isinstance(raw_model, dict):
            continue
        name = raw_model.get("name") or raw_model.get("model")
        size = raw_model.get("size")
        size_vram = raw_model.get("size_vram")
        if not isinstance(name, str) or not name.strip():
            continue
        if not isinstance(size, int) or size < 0:
            size = None
        if not isinstance(size_vram, int) or size_vram < 0:
            size_vram = None
        ram_estimated = None
        if size is not None and size_vram is not None:
            ram_estimated = max(0, size - size_vram)
        models.append(
            {
                "name": name.strip(),
                "size": size,
                "size_vram": size_vram,
                "ram_estimated": ram_estimated,
                "context_length": raw_model.get("context_length"),
            }
        )
    return sorted(models, key=lambda item: item["name"].casefold())


def parse_nvidia_gpu_row(text: str) -> dict[str, Any]:
    rows = list(csv.reader(line for line in text.splitlines() if line.strip()))
    if not rows or len(rows[0]) != 7:
        raise ValueError("nvidia-smi devolvió datos inesperados")
    index, name, memory_total, memory_used, utilization, temperature, power = (
        value.strip() for value in rows[0]
    )
    return {
        "index": int(index),
        "name": name,
        "memory_total_bytes": int(memory_total) * 1024 * 1024,
        "memory_used_bytes": int(memory_used) * 1024 * 1024,
        "utilization_percent": float(utilization),
        "temperature_c": float(temperature),
        "power_w": float(power),
    }


class ResourceMonitor:
    """Toma muestras consecutivas del sistema y sus procesos relevantes."""

    def __init__(self, ollama_base_url: str = "http://127.0.0.1:11434") -> None:
        base_url = ollama_base_url.strip().rstrip("/")
        self.ollama_base_url = base_url[:-3] if base_url.endswith("/v1") else base_url
        self._previous_cpu: tuple[int, int] | None = None

    def collect(self) -> dict[str, Any]:
        warnings: list[str] = []
        current_cpu = parse_cpu_line((PROC_ROOT / "stat").read_text(encoding="utf-8"))
        sampled_cpu = cpu_percent(self._previous_cpu, current_cpu)
        self._previous_cpu = current_cpu
        memory_total, memory_used = parse_meminfo(
            (PROC_ROOT / "meminfo").read_text(encoding="utf-8")
        )

        gpu = self._read_gpu()
        if gpu.get("error"):
            warnings.append(str(gpu["error"]))

        models, model_error = self._read_running_models()
        if model_error:
            warnings.append(model_error)

        return {
            "cpu_percent": sampled_cpu,
            "memory_total_bytes": memory_total,
            "memory_used_bytes": memory_used,
            "gpu": gpu,
            "components": self._read_component_memory(),
            "models": models,
            "warnings": warnings,
        }

    def _read_gpu(self) -> dict[str, Any]:
        command = [
            "nvidia-smi",
            "--query-gpu=index,name,memory.total,memory.used,utilization.gpu,temperature.gpu,power.draw",
            "--format=csv,noheader,nounits",
        ]
        try:
            result = subprocess.run(command, capture_output=True, text=True, timeout=3, check=False)
        except FileNotFoundError:
            return {"available": False, "error": "nvidia-smi no está instalado"}
        except subprocess.TimeoutExpired:
            return {"available": False, "error": "nvidia-smi no respondió a tiempo"}
        if result.returncode != 0:
            return {
                "available": False,
                "error": "GPU NVIDIA no disponible: el controlador no responde",
            }
        try:
            gpu = parse_nvidia_gpu_row(result.stdout)
        except (ValueError, IndexError) as exc:
            return {"available": False, "error": str(exc)}
        return {"available": True, **gpu}

    def _read_running_models(self) -> tuple[list[dict[str, Any]], str | None]:
        try:
            response = requests.get(f"{self.ollama_base_url}/api/ps", timeout=3)
            response.raise_for_status()
            return parse_running_models(response.json()), None
        except requests.RequestException:
            return [], "Modelos cargados no disponibles: Ollama no responde"
        except ValueError as exc:
            return [], f"Modelos cargados no disponibles: {exc}"

    def _read_component_memory(self) -> list[dict[str, Any]]:
        totals = {
            "Interfaz": {"processes": 0, "rss_bytes": 0},
            "NUCLEO backend": {"processes": 0, "rss_bytes": 0},
            "LocalEsp backend": {"processes": 0, "rss_bytes": 0},
            "Ollama": {"processes": 0, "rss_bytes": 0},
        }
        own_pid = os.getpid()
        for process_dir in PROC_ROOT.iterdir():
            if not process_dir.name.isdigit():
                continue
            try:
                command = (process_dir / "cmdline").read_bytes().replace(b"\0", b" ").decode(
                    "utf-8", errors="replace"
                )
                component = classify_process(command, own_pid=int(process_dir.name) == own_pid)
                if component is None:
                    continue
                status = (process_dir / "status").read_text(encoding="utf-8")
                rss_kib = 0
                for line in status.splitlines():
                    if line.startswith("VmRSS:"):
                        parts = line.split()
                        rss_kib = int(parts[1]) if len(parts) > 1 else 0
                        break
            except (FileNotFoundError, PermissionError, ProcessLookupError, ValueError):
                continue
            totals[component]["processes"] += 1
            totals[component]["rss_bytes"] += rss_kib * 1024

        return [
            {"name": name, **totals[name]}
            for name in ("Interfaz", "NUCLEO backend", "LocalEsp backend", "Ollama")
        ]
