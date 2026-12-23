import math
import uuid
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


TEMPERATURE_DEFAULT = 0.2
TEMPERATURE_MIN = 0.0
TEMPERATURE_MAX = 1.5
TEMPERATURE_STEP = 0.1
TOP_P_DEFAULT = 0.9
TOP_P_MIN = 0.0
TOP_P_MAX = 1.0
TOP_P_STEP = 0.05
TOP_K_DEFAULT = 40
TOP_K_MIN = 1
TOP_K_MAX = 200
TOP_K_STEP = 1
RETRIEVAL_TOP_K_DEFAULT = 3
RETRIEVAL_TOP_K_MAX = 10
CONVERSATION_WINDOW_DEFAULT = 0
CONVERSATION_WINDOW_MIN = 0
CONVERSATION_WINDOW_MAX = 20
IMAGE_DIMENSION_MIN = 256
IMAGE_DIMENSION_MAX = 2048
IMAGE_STEPS_MIN = 1
IMAGE_STEPS_MAX = 100
IMAGE_CFG_MIN = 0.0
IMAGE_CFG_MAX = 30.0
IMAGE_SEED_MAX = 2**63 - 1
IMAGE_SAMPLERS = frozenset(
    {
        "ddpm",
        "dpm_2",
        "dpm_2_ancestral",
        "dpm_adaptive",
        "dpm_fast",
        "dpmpp_2m",
        "dpmpp_2m_sde",
        "dpmpp_2s_ancestral",
        "dpmpp_3m_sde",
        "dpmpp_sde",
        "euler",
        "euler_ancestral",
        "heun",
        "lcm",
        "lms",
    }
)
IMAGE_SCHEDULERS = frozenset(
    {
        "beta",
        "ddim_uniform",
        "exponential",
        "karras",
        "normal",
        "sgm_uniform",
        "simple",
    }
)


def normalize_temperature(value: Any, default: float = TEMPERATURE_DEFAULT) -> float:
    if value is None:
        normalized = float(default)
    elif isinstance(value, bool):
        raise ValueError("temperature_invalid")
    else:
        normalized = float(value)

    if not math.isfinite(normalized):
        raise ValueError("temperature_invalid")
    if normalized < TEMPERATURE_MIN or normalized > TEMPERATURE_MAX:
        raise ValueError("temperature_invalid")
    return normalized


def normalize_top_p(value: Any) -> float:
    if value is None:
        raise ValueError("top_p_invalid")
    if isinstance(value, bool):
        raise ValueError("top_p_invalid")

    normalized = float(value)
    if not math.isfinite(normalized):
        raise ValueError("top_p_invalid")
    if normalized < TOP_P_MIN or normalized > TOP_P_MAX:
        raise ValueError("top_p_invalid")
    return normalized


def normalize_top_k(value: Any, default: int = TOP_K_DEFAULT) -> int:
    if value is None:
        normalized = int(default)
    elif isinstance(value, bool):
        raise ValueError("top_k_invalid")
    else:
        normalized = int(value)

    if normalized < TOP_K_MIN or normalized > TOP_K_MAX:
        raise ValueError("top_k_invalid")
    return normalized


class CreateDocumentRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    request_id: str = Field(min_length=32, max_length=36)
    filename: str = Field(min_length=1, max_length=255)
    content: str = Field(min_length=1, max_length=100_000)
    overwrite: bool = False
    user_id: int
    chat_id: int

    @field_validator("request_id")
    @classmethod
    def validate_request_id(cls, value: str) -> str:
        request_id = value.strip()
        try:
            parsed = uuid.UUID(request_id)
        except ValueError as exc:
            raise ValueError("request_id_invalid") from exc

        if request_id not in {parsed.hex, str(parsed)}:
            raise ValueError("request_id_invalid")

        return request_id

    @field_validator("filename")
    @classmethod
    def validate_filename(cls, value: str) -> str:
        filename = value.strip()
        if not filename:
            raise ValueError("filename_required")
        if Path(filename).is_absolute() or ".." in filename or "/" in filename or "\\" in filename:
            raise ValueError("filename_invalid")
        if Path(filename).suffix.lower() != ".md":
            raise ValueError("filename_extension_invalid")
        return filename

    @field_validator("content")
    @classmethod
    def validate_content(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("content_required")
        return value


class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=4000)
    provider: str | None = None
    model: str | None = None
    max_tokens: int | None = Field(default=None, ge=1, le=2048)
    temperature: float | None = Field(default=None, validate_default=True)
    top_p: float | None = Field(default=None, validate_default=True)
    use_rag: bool | None = True
    top_k: int | None = Field(default=None, ge=TOP_K_MIN, le=TOP_K_MAX)
    trace_id: str | None = Field(default=None, min_length=32, max_length=36)
    user_id: int | None = None
    chat_id: int | None = None
    allowed_source_filenames: list[str] = Field(default_factory=list)
    active_document_id: int | None = Field(default=None, ge=1)
    active_document_title: str | None = Field(default=None, min_length=1, max_length=255)
    active_corpus: str | None = Field(default=None, min_length=1, max_length=64)
    last_source_intent: str | None = Field(default=None, min_length=1, max_length=64)
    conversation_id: str | None = Field(default=None, min_length=32, max_length=36)
    conversation_window: int = Field(
        default=CONVERSATION_WINDOW_DEFAULT,
        ge=CONVERSATION_WINDOW_MIN,
        le=CONVERSATION_WINDOW_MAX,
    )

    @field_validator("trace_id")
    @classmethod
    def validate_trace_id(cls, value: str | None) -> str | None:
        if value is None:
            return value

        trace_id = value.strip()
        try:
            parsed = uuid.UUID(trace_id)
        except ValueError as exc:
            raise ValueError("trace_id_invalid") from exc

        if trace_id not in {parsed.hex, str(parsed)}:
            raise ValueError("trace_id_invalid")

        return trace_id

    @field_validator("conversation_id")
    @classmethod
    def validate_conversation_id(cls, value: str | None) -> str | None:
        if value is None:
            return value

        conversation_id = value.strip()
        try:
            parsed = uuid.UUID(conversation_id)
        except ValueError as exc:
            raise ValueError("conversation_id_invalid") from exc

        if conversation_id not in {parsed.hex, str(parsed)}:
            raise ValueError("conversation_id_invalid")

        return conversation_id

    @field_validator("temperature")
    @classmethod
    def validate_temperature(cls, value: float | None) -> float:
        return normalize_temperature(value)

    @field_validator("top_p")
    @classmethod
    def validate_top_p(cls, value: float | None) -> float | None:
        if value is None:
            return None
        return normalize_top_p(value)

    @field_validator("top_k")
    @classmethod
    def validate_top_k(cls, value: int | None) -> int | None:
        if value is None:
            return None
        return normalize_top_k(value)

    @field_validator("allowed_source_filenames")
    @classmethod
    def validate_allowed_source_filenames(cls, value: list[str]) -> list[str]:
        normalized_filenames: list[str] = []

        for item in value:
            filename = Path(item.strip()).name
            if not filename:
                raise ValueError("allowed_source_filename_invalid")
            if filename not in normalized_filenames:
                normalized_filenames.append(filename)

        return normalized_filenames

    @field_validator("conversation_window")
    @classmethod
    def validate_conversation_window(cls, value: int) -> int:
        if isinstance(value, bool):
            raise ValueError("conversation_window_invalid")
        return value

    @model_validator(mode="after")
    def validate_conversation_contract(self) -> "ChatRequest":
        if self.conversation_window > 0 and self.conversation_id is None:
            raise ValueError("conversation_id_required")
        return self

class ChatResponse(BaseModel):
    trace_id: str | None = None
    status: str
    provider: str
    model: str
    temperature: float = TEMPERATURE_DEFAULT
    temperature_ignored: bool = False
    use_rag: bool = True
    answer: str
    latency_ms: int
    content_type: Literal["text", "image"] = "text"
    image_url: str | None = None
    image_filename: str | None = None
    image_generation_time_seconds: float | None = None
    retrieval_status: str | None = None
    answer_mode: str | None = None
    query_original: str | None = None
    query_normalized: str | None = None
    query_terms: list[str] = Field(default_factory=list)
    quoted_terms: list[str] = Field(default_factory=list)
    source_intent: str | None = None
    selected_corpus: str | None = None
    active_document_id: int | None = None
    active_document_title: str | None = None
    active_context_used: bool = False
    active_context_reason: str | None = None
    evidence_used: bool = False
    fallback_used: bool = False
    query_expansion_used: bool = False
    query_expansion_reason: str | None = None
    expanded_query_terms: list[str] = Field(default_factory=list)
    candidate_filenames: list[str] = Field(default_factory=list)
    selected_filenames: list[str] = Field(default_factory=list)
    chunks: list[str] = Field(default_factory=list)
    chunk_ids: list[int] = Field(default_factory=list)
    document_ids: list[int] = Field(default_factory=list)
    source_filenames: list[str] = Field(default_factory=list)
    scores: list[int] = Field(default_factory=list)
    ranking_scores: list[int] = Field(default_factory=list)
    warnings: list[str | dict] = Field(default_factory=list)
    prompt_eval_count: int | None = None
    eval_count: int | None = None
    prompt_eval_duration: int | None = None
    eval_duration: int | None = None
    total_duration: int | None = None
    load_duration: int | None = None
    tool_latency_ms: int | None = None
    command: str | None = None
    tool_called: str | None = None
    tool_result_status: str | None = None
    document_path: str | None = None
    document_filename: str | None = None
    chars_written: int | None = None
    overwrite_requested: bool | None = None
    overwrite_applied: bool | None = None
    overwrite_reason: str | None = None
    conversation_id: str | None = None
    conversation_window: int = CONVERSATION_WINDOW_DEFAULT
    conversation_messages_used: int = 0


class ChatModelOption(BaseModel):
    provider: str
    model: str
    label: str
    is_default: bool = False


class ImageGenerationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    prompt: str = Field(min_length=1, max_length=4000)
    negative_prompt: str | None = Field(default=None, max_length=4000)
    provider: Literal["comfyui"] = "comfyui"
    model: Literal["flux", "sdxl", "anime"] | None = None
    width: int | None = Field(
        default=None,
        ge=IMAGE_DIMENSION_MIN,
        le=IMAGE_DIMENSION_MAX,
        multiple_of=8,
        strict=True,
    )
    height: int | None = Field(
        default=None,
        ge=IMAGE_DIMENSION_MIN,
        le=IMAGE_DIMENSION_MAX,
        multiple_of=8,
        strict=True,
    )
    steps: int | None = Field(
        default=None,
        ge=IMAGE_STEPS_MIN,
        le=IMAGE_STEPS_MAX,
        strict=True,
    )
    cfg: float | None = Field(default=None, ge=IMAGE_CFG_MIN, le=IMAGE_CFG_MAX)
    seed: int | None = Field(default=None, ge=0, le=IMAGE_SEED_MAX, strict=True)
    sampler: str | None = Field(default=None, min_length=1, max_length=64)
    scheduler: str | None = Field(default=None, min_length=1, max_length=64)

    @field_validator("prompt")
    @classmethod
    def validate_prompt(cls, value: str) -> str:
        prompt = value.strip()
        if not prompt:
            raise ValueError("image_prompt_required")
        return prompt

    @field_validator("negative_prompt")
    @classmethod
    def validate_negative_prompt(cls, value: str | None) -> str | None:
        if value is None:
            return None
        prompt = value.strip()
        return prompt or None

    @field_validator("cfg")
    @classmethod
    def validate_cfg(cls, value: float | None) -> float | None:
        if value is None:
            return None
        if isinstance(value, bool) or not math.isfinite(value):
            raise ValueError("image_cfg_invalid")
        return value

    @field_validator("sampler")
    @classmethod
    def validate_sampler(cls, value: str | None) -> str | None:
        if value is None:
            return None
        sampler = value.strip().lower()
        if sampler not in IMAGE_SAMPLERS:
            raise ValueError("image_sampler_invalid")
        return sampler

    @field_validator("scheduler")
    @classmethod
    def validate_scheduler(cls, value: str | None) -> str | None:
        if value is None:
            return None
        scheduler = value.strip().lower()
        if scheduler not in IMAGE_SCHEDULERS:
            raise ValueError("image_scheduler_invalid")
        return scheduler


class ImageGenerationResponse(BaseModel):
    trace_id: str
    status: Literal["completed", "error"]
    provider: Literal["comfyui"]
    model: Literal["flux", "sdxl", "anime"]
    image_filename: str | None = None
    seed: int
    width: int
    height: int
    steps: int
    generation_time_seconds: float
    error_code: str | None = None
    error_message: str | None = None


class ImageModelOption(BaseModel):
    provider: Literal["comfyui"] = "comfyui"
    model: Literal["flux", "sdxl", "anime"]
    label: str
    checkpoint: str | None = None
    configured: bool
    available: bool | None = None
    is_default: bool = False


class ImageModelListResponse(BaseModel):
    status: Literal["ok", "unavailable"]
    items: list[ImageModelOption] = Field(default_factory=list)
    error_code: str | None = None
    error_message: str | None = None


class ImageHealthResponse(BaseModel):
    status: Literal["ok", "unavailable"]
    provider: Literal["comfyui"] = "comfyui"
    error_code: str | None = None
    error_message: str | None = None


class ChatModelListResponse(BaseModel):
    status: str
    items: list[ChatModelOption] = Field(default_factory=list)


class ChatTemperaturePreset(BaseModel):
    value: float
    label: str


class ChatTemperatureOptions(BaseModel):
    default: float
    min: float
    max: float
    presets: list[ChatTemperaturePreset] = Field(default_factory=list)


class ChatGenerationTemperatureOptions(ChatTemperatureOptions):
    step: float


class ChatConversationWindowPreset(BaseModel):
    value: int
    label: str


class ChatConversationWindowOptions(BaseModel):
    default: int
    min: int
    max: int
    presets: list[ChatConversationWindowPreset] = Field(default_factory=list)


class ChatGenerationFloatOptions(BaseModel):
    default: float
    min: float
    max: float
    step: float


class ChatGenerationIntOptions(BaseModel):
    default: int
    min: int
    max: int
    step: int


class ChatGenerationOptions(BaseModel):
    temperature: ChatGenerationTemperatureOptions
    top_p: ChatGenerationFloatOptions
    top_k: ChatGenerationIntOptions


class ChatOptionsResponse(BaseModel):
    status: str
    temperature: ChatTemperatureOptions
    conversation: ChatConversationWindowOptions
    generation: ChatGenerationOptions


class ErrorResponse(BaseModel):
    status: str
    code: str
    message: str

class ChatRunResponse(BaseModel):
    version: str | None = None
    trace_id: str | None = None
    created_at: str | None = None
    timestamp: str | None = None
    source: str | None = None
    endpoint: str | None = None
    input: str | None = None
    response: str | None = None
    content_type: str | None = None
    image_trace_id: str | None = None
    image_filename: str | None = None
    image_generation_time_seconds: float | None = None
    provider: str | None = None
    requested_model: str | None = None
    model: str | None = None
    temperature: float | None = None
    max_tokens: int | None = None
    top_p: float | None = None
    top_k: int | None = None
    generation_config: dict[str, Any] | None = None
    status: str | None = None
    retrieval_status: str | None = None
    chunk_ids: list[int] = Field(default_factory=list)
    document_ids: list[int] = Field(default_factory=list)
    source_filenames: list[str] = Field(default_factory=list)
    source_intent: str | None = None
    selected_corpus: str | None = None
    active_document_id: int | None = None
    active_document_title: str | None = None
    active_context_used: bool | None = None
    ranking_scores: list[int] = Field(default_factory=list)
    tokens_input: float | None = None
    tokens_output: float | None = None
    tokens_total: float | None = None
    prompt_eval_count: float | None = None
    eval_count: float | None = None
    prompt_eval_duration: float | None = None
    eval_duration: float | None = None
    total_duration: float | None = None
    load_duration: float | None = None
    output_tokens_per_second: float | None = None
    latency_ms: float | None = None
    generation_latency_ms: float | None = None
    retrieval_latency_ms: float | None = None
    tool_latency_ms: float | None = None
    error_code: str | None = None
    error_message: str | None = None
    warnings: list[str] = Field(default_factory=list)
    use_rag: bool | None = None
    evidence_used: bool | None = None
    fallback_used: bool | None = None
    fallback_reason: str | None = None
    answer_mode: str | None = None
    command: str | None = None
    tool_called: str | None = None
    tool_result_status: str | None = None
    document_path: str | None = None
    document_filename: str | None = None
    chars_written: int | None = None
    overwrite_requested: bool | None = None
    overwrite_applied: bool | None = None
    overwrite_reason: str | None = None
    error_type: str | None = None


class ChatTraceResponse(ChatRunResponse):
    pass


class ChatRunListResponse(BaseModel):
    status: str
    items: list[ChatRunResponse] = Field(default_factory=list)
    count: int


class ChatTraceListResponse(BaseModel):
    status: str
    items: list[ChatTraceResponse] = Field(default_factory=list)
    count: int


class ChatTraceResetResponse(BaseModel):
    status: str
    removed_count: int


class ChatEvalListResponse(BaseModel):
    items: list[ChatTraceResponse] = Field(default_factory=list)
    count: int
    limit: int


class ChatSavedRunResponse(ChatTraceResponse):
    pass


class ChatRunsStatsResponse(BaseModel):
    status: str = "ok"
    total_runs: int
    ok_runs: int
    error_runs: int
    error_rate: float | None = None
    avg_latency_ms: float | None = None
    p95_latency_ms: float | None = None
    avg_tokens_per_second: float | None = None
    rag_hit_rate: float | None = None
    fallback_rate: float | None = None
    models: dict[str, int] = Field(default_factory=dict)
    providers: dict[str, int] = Field(default_factory=dict)


class ChatEvalFailure(BaseModel):
    name: str
    expected: Any = None
    actual: Any = None


class ChatEvalResultResponse(BaseModel):
    case_id: str | None = None
    status: str
    chat_status: str | None = None
    passed: bool
    failures: list[ChatEvalFailure] = Field(default_factory=list)
    retrieval_status: str | None = None
    source_filenames: list[str] = Field(default_factory=list)
    chunk_ids: list[int] = Field(default_factory=list)
    latency_ms: float | None = None
    response_preview: str = ""
    error_code: str | None = None
    error_message: str | None = None


class ChatEvalRunSummary(BaseModel):
    total: int
    passed: int
    failed: int
    errors: int
    pass_rate: float


class ChatEvalSavedRunItem(BaseModel):
    run_id: str | None = None
    created_at: str | None = None
    source: str | None = None
    cases_file: str | None = None
    baseline_file: str | None = None
    summary: ChatEvalRunSummary
    run_path: str | None = None


class ChatEvalRunsListResponse(BaseModel):
    status: str
    total_runs: int
    total_cases: int
    total_passed: int
    total_failed: int
    avg_pass_rate: float
    items: list[ChatEvalSavedRunItem] = Field(default_factory=list)


class ChatEvalRunResponse(BaseModel):
    status: str
    run_id: str
    run_path: str
    source: str
    cases_file: str
    baseline_file: str
    summary: ChatEvalRunSummary
    results: list[ChatEvalResultResponse] = Field(default_factory=list)
