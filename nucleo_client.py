"""Cliente local de inventario y revisión supervisada de NUCLEO."""

import json
import os
import re
from datetime import timedelta
from http.client import HTTPConnection, HTTPException
from typing import Literal
from uuid import uuid4

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, NonNegativeInt, PositiveInt, model_validator


_PATH = "/agent/v1/inventory"
_CODE = "/agent/v1/code"
_UUID = r"[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}"
_MAX_RESPONSE = 128 * 1024


class NucleoError(RuntimeError):
    """Solo se muestran mensajes locales, sin credenciales ni errores internos."""

    def __init__(self, message: str, code: str = "client_error"):
        super().__init__(message)
        self.code = code


class NucleoUnconfirmed(NucleoError):
    """Se desconoce el resultado de una petición. Solo procede consultar."""


class _WireModel(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid", str_min_length=1)


class _Limits(_WireModel):
    max_files: PositiveInt
    max_scanned: PositiveInt
    max_bytes: PositiveInt
    timeout_ms: PositiveInt
    exclusions: list[str]


class _Capabilities(_WireModel):
    version: Literal["inventory.v1"]
    resource: Literal["NUCLEO"]
    root: str = Field(pattern=r"^/[^/]+")
    tool: Literal["project_inventory"]
    limits: _Limits
    ttl_seconds: PositiveInt


class _Entry(_WireModel):
    path: str
    depth: PositiveInt
    size_bytes: NonNegativeInt


class _Result(_WireModel):
    files: list[_Entry]
    count: NonNegativeInt
    truncated: bool
    skipped_symlinks: NonNegativeInt
    skipped: NonNegativeInt
    scanned: NonNegativeInt
    limit_reason: Literal["max_scanned", "max_files", "timeout_ms", "max_bytes"] | None
    duration_ms: NonNegativeInt


class _Snapshot(_Capabilities):
    request_id: str = Field(pattern=f"^{_UUID}$")
    trace_id: str = Field(pattern=f"^trace-{_UUID}$")
    max_depth: int = Field(ge=1, le=5)
    state: Literal["PROPOSED", "APPROVED", "EXECUTED", "REJECTED", "DENIED", "EXPIRED", "ERROR"]
    policy: Literal["allow", "deny", "unknown"]
    reason: str
    expires_at: AwareDatetime
    revision: Literal["inventory.v1"]
    approval_required: bool
    result: _Result | None

    @model_validator(mode="after")
    def coherent_snapshot(self):
        if not self.approval_required or self.expires_at.utcoffset() != timedelta(0):
            raise ValueError("invalid approval")
        if self.state in {"PROPOSED", "APPROVED", "EXECUTED"} and self.policy != "allow":
            raise ValueError("invalid policy")
        result = self.result
        if (result is not None) != (self.state == "EXECUTED"):
            raise ValueError("invalid result state")
        if result is None:
            return self
        paths = [entry.path for entry in result.files]
        if (
            paths != sorted(set(paths))
            or result.count != len(paths)
            or result.count > self.limits.max_files
            or not result.count <= result.scanned <= self.limits.max_scanned
            or result.truncated != (result.limit_reason is not None)
        ):
            raise ValueError("invalid inventory")
        for entry in result.files:
            parts = entry.path.split("/")
            if (
                not entry.path.isprintable()
                or "\\" in entry.path
                or any(part in {"", ".", ".."} for part in parts)
                or len(parts) != entry.depth
                or entry.depth > self.max_depth
            ):
                raise ValueError("invalid relative path")
        return self


class _CodeSnapshot(_WireModel):
    version: Literal["code.v1"]
    request_id: str = Field(pattern=f"^{_UUID}$")
    inventory_id: str = Field(pattern=f"^{_UUID}$")
    trace_id: str = Field(pattern=f"^trace-{_UUID}$")
    path: str = Field(max_length=512)
    model: str = Field(max_length=256)
    state: Literal["ANALYZING", "ANALYZED", "PROPOSED", "APPLYING", "APPLIED",
                   "REJECTED", "DENIED", "EXPIRED", "CONFLICT", "ERROR"]
    reason: str
    analysis: str = Field(min_length=0, max_length=6000)
    diff: str = Field(min_length=0, max_length=49152)
    expires_at: AwareDatetime | None
    backup: str | None

    @model_validator(mode="after")
    def coherent(self):
        if self.state in {"ANALYZED", "PROPOSED", "APPLYING", "APPLIED"} and not self.analysis.strip():
            raise ValueError("missing review")
        if self.state in {"PROPOSED", "APPLYING", "APPLIED"}:
            if not self.diff.startswith(f"--- a/{self.path}\n+++ b/{self.path}\n@@") or not self.expires_at:
                raise ValueError("missing diff")
        if (self.state == "APPLIED") != bool(self.backup):
            raise ValueError("missing backup")
        return self


def _http_error(status: int, data: bytes) -> NucleoError:
    if status == 404:
        try:
            if json.loads(data)["detail"]["code"] == "unknown_request":
                return NucleoError("Propuesta desconocida o de otra sesión.", "unknown_request")
        except (ValueError, KeyError, TypeError, RecursionError):
            pass
        return NucleoError("El servicio no admite esta operación de NUCLEO v1.", "incompatible")
    if status == 401:
        return NucleoError("NUCLEO rechazó la clave de acceso (401).", "invalid_key")
    if status == 403:
        return NucleoError(
            "NUCLEO denegó el acceso (403). Comprueba el origen local de la conexión y los permisos.",
            "denied",
        )
    if status == 409:
        return NucleoError("La propuesta ha cambiado. Consulta su estado.", "conflict")
    if status in {400, 413, 422}:
        return NucleoError("NUCLEO rechazó los datos de la solicitud.", "invalid_request")
    if status == 503:
        return NucleoError("El recurso de NUCLEO no está disponible.", "unavailable")
    return NucleoError(f"Respuesta inesperada de NUCLEO (HTTP {status}).", "invalid_response")


def _validate_id(request_id: str) -> None:
    if not isinstance(request_id, str) or not re.fullmatch(_UUID, request_id):
        raise NucleoError("Identificador de solicitud inválido.")


def tasks_enabled() -> bool:
    return os.getenv("NUCLEO_TASKS_ENABLED") == "1"


def code_edit_enabled() -> bool:
    return bool(os.getenv("NUCLEO_CODE_SESSION")) and os.getenv("NUCLEO_EDIT_ENABLED") == "1"


class NucleoClient:
    def __init__(self, base_url: str, api_key: str, timeout: float = 5):
        match = re.fullmatch(r"http://127\.0\.0\.1:([1-9][0-9]{0,4})/?", base_url)
        if not match or int(match[1]) > 65535:
            raise NucleoError("NUCLEO_BASE_URL debe usar http://127.0.0.1 y un puerto válido.")
        if not re.fullmatch(r"[!-~]{1,2048}", api_key):
            raise NucleoError("Configura NUCLEO_API_KEY para usar las tareas.")
        if not 0 < timeout <= 60:
            raise NucleoError("NUCLEO_TIMEOUT_SECONDS debe ser positivo y de hasta 60 segundos.")
        self._port = int(match[1])
        self._timeout = timeout
        self._headers = {"Authorization": f"Bearer {api_key}", "X-Nucleo-Session": str(uuid4())}

    def with_api_key(self, api_key: str):
        """Crea otra sesión en el mismo servidor sin modificar el entorno."""
        return NucleoClient(f"http://127.0.0.1:{self._port}", api_key, self._timeout)

    @classmethod
    def from_env(cls):
        if not tasks_enabled():
            return None
        try:
            timeout = float(os.getenv("NUCLEO_TIMEOUT_SECONDS", "5"))
        except ValueError:
            raise NucleoError("NUCLEO_TIMEOUT_SECONDS debe ser un número.") from None
        return cls(os.getenv("NUCLEO_BASE_URL", "http://127.0.0.1:8010"), os.getenv("NUCLEO_API_KEY", ""), timeout)

    def capabilities(self) -> dict:
        return self._request()

    def prepare(self, request_id: str, resource: str, max_depth: int) -> dict:
        if resource != "NUCLEO" or type(max_depth) is not int or not 1 <= max_depth <= 5:
            raise NucleoError("Selecciona NUCLEO y una profundidad de 1 a 5.")
        return self._write(request_id, {"resource": resource, "max_depth": max_depth})

    def status(self, request_id: str) -> dict:
        _validate_id(request_id)
        return self._request(request_id)

    def decide(self, request_id: str, trace_id: str, approved: bool) -> dict:
        if not isinstance(trace_id, str) or not re.fullmatch("trace-" + _UUID, trace_id) or type(approved) is not bool:
            raise NucleoError("La referencia o la decisión de la propuesta no son válidas.")
        return self._write(request_id, {"trace_id": trace_id, "approved": approved})

    def code_review(self, request_id: str, inventory_id: str, path: str, model: str,
                    instruction: str, propose: bool) -> dict:
        _validate_id(inventory_id)
        if not instruction.strip() or len(instruction) > 1000 or not model.strip() or type(propose) is not bool:
            raise NucleoError("Elige modelo y escribe una instrucción de hasta 1000 caracteres.")
        return self._write(request_id, {
            "inventory_id": inventory_id, "path": path, "model": model,
            "instruction": instruction, "propose": propose,
        }, code=True)

    def code_status(self, request_id: str) -> dict:
        _validate_id(request_id)
        return self._request(request_id, code=True)

    def code_decide(self, request_id: str, trace_id: str, approved: bool) -> dict:
        if not isinstance(trace_id, str) or not re.fullmatch("trace-" + _UUID, trace_id) or type(approved) is not bool:
            raise NucleoError("La referencia o la decisión de la propuesta no son válidas.")
        return self._write(request_id, {"trace_id": trace_id, "approved": approved}, code=True)

    def _write(self, request_id: str, body: dict, *, code=False) -> dict:
        _validate_id(request_id)
        # Tras un fallo ambiguo, solo se permite consultar el identificador original.
        for payload in (body, None):
            try:
                data = self._request(request_id, payload, code=code)
            except NucleoError as exc:
                if payload is not None and exc.code not in {"unavailable", "invalid_response"}:
                    raise
                continue
            if "trace_id" in body:
                if data["trace_id"] == body["trace_id"] and data["state"] != "PROPOSED":
                    return data
            elif code:
                if all(data[k] == body[k] for k in ("inventory_id", "path", "model")):
                    return data
            elif data["max_depth"] == body["max_depth"]:
                return data
        raise NucleoUnconfirmed("Consulta la solicitud sin reenviarla.", "unconfirmed")

    def _request(self, request_id: str | None = None, payload: dict | None = None, *, code=False) -> dict:
        path = _CODE if code else _PATH
        headers = self._headers.copy()
        if code:
            session = os.getenv("NUCLEO_CODE_SESSION", "")
            if not re.fullmatch(r"[a-f0-9]{64}", session):
                raise NucleoError("Abre el escritorio con locales-run --nucleo para revisar código.")
            headers["X-Nucleo-Code"] = session
        if request_id is not None:
            if payload is not None and "trace_id" not in payload:
                headers["X-Idempotency-Key"] = request_id
            else:
                path += "/" + request_id
        body = None
        if payload is not None:
            headers["Content-Type"] = "application/json"
            body = json.dumps(payload, ensure_ascii=False).encode()

        # Conexión directa a la IP literal, sin proxies, redirecciones ni reintentos.
        timeout = 135 if code and payload and "instruction" in payload else self._timeout
        conn = HTTPConnection("127.0.0.1", self._port, timeout=timeout)
        try:
            conn.request("GET" if body is None else "POST", path, body, headers)
            with conn.getresponse() as response:
                raw = response.read(_MAX_RESPONSE + 1)
                if len(raw) > _MAX_RESPONSE or response.length:
                    raise ValueError("invalid response length")
                if response.status != 200:
                    raise _http_error(response.status, raw)
            schema = _CodeSnapshot if code else (_Snapshot if request_id is not None else _Capabilities)
            data = schema.model_validate_json(raw).model_dump(mode="json")
            if request_id is not None and data["request_id"] != request_id:
                raise ValueError("mismatched request")
            return data
        except (OSError, HTTPException):
            raise NucleoError("No se pudo contactar con NUCLEO. Comprueba el servicio local.", "unavailable") from None
        except ValueError:
            raise NucleoError("Respuesta inválida o incompatible con NUCLEO v1.", "invalid_response") from None
        finally:
            conn.close()
