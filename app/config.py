from pathlib import Path
from typing import Literal

from pydantic import AliasChoices, Field
from pydantic_settings import BaseSettings, SettingsConfigDict


REPO_ROOT = Path(__file__).resolve().parents[1]
ENV_FILE = REPO_ROOT / ".env"
DEFAULT_UNCENSORED_ROLEPLAY_MODEL = (
    "hf.co/mradermacher/Ektome-Qwen3-VL-8Bi-PristinelyUncensored-GGUF:Q4_K_M"
)
DEFAULT_UNCENSORED_ANALYZER_MODEL = (
    "hf.co/mradermacher/gemma-4-E4B-it-uncensored-continued-GGUF:Q8_0"
)
DEFAULT_UNCENSORED_ROLEPLAY_MODELS = ",".join(
    [DEFAULT_UNCENSORED_ROLEPLAY_MODEL, DEFAULT_UNCENSORED_ANALYZER_MODEL]
)


class Settings(BaseSettings):
    app_env: str = "local"
    frontend_allowed_origins_raw: str = Field(
        default="",
        validation_alias=AliasChoices("FRONTEND_ALLOWED_ORIGINS"),
    )
    backend_url: str = Field(
        default="http://127.0.0.1:8000",
        validation_alias=AliasChoices("BACKEND_URL", "BACKEND_BASE_URL"),
    )
    ollama_base_url: str = "http://127.0.0.1:11434"
    ollama_model: str = DEFAULT_UNCENSORED_ROLEPLAY_MODEL
    ollama_timeout_seconds: float = 45.0
    llm_timeout_seconds: float = 60.0

    roleplay_db_path: str = "DB/roleplay.sqlite"
    rolchat_images_dir: str = "data/roleplay/images"
    rolchat_image_max_mb: int = Field(default=20, ge=1, le=200)
    roleplay_model: str = DEFAULT_UNCENSORED_ROLEPLAY_MODEL
    roleplay_analyzer_model: str = DEFAULT_UNCENSORED_ANALYZER_MODEL
    roleplay_allowed_models_raw: str = Field(
        default=DEFAULT_UNCENSORED_ROLEPLAY_MODELS,
        validation_alias=AliasChoices("ROLEPLAY_ALLOWED_MODELS"),
    )
    roleplay_recent_messages: int = Field(default=16, ge=4, le=100)
    roleplay_memory_limit: int = Field(default=12, ge=1, le=100)
    roleplay_summary_trigger_tokens: int = Field(default=3000, ge=256, le=100000)
    roleplay_auto_image: bool = True
    roleplay_image_frequency: Literal["low", "medium", "high"] = "medium"
    roleplay_image_cooldown_turns: int = Field(default=3, ge=0, le=100)
    roleplay_analyzer_timeout_seconds: float = Field(default=45.0, gt=0, le=600)

    comfyui_base_url: str = "http://127.0.0.1:8188"
    comfyui_timeout_seconds: float = Field(default=180.0, gt=0, le=3600)
    comfyui_output_dir: str = ""
    image_runs_path: str = "IMAGE_RUNS"
    image_default_model: Literal["flux", "sdxl", "anime"] = "flux"
    image_default_width: int = Field(default=1024, ge=256, le=2048, multiple_of=8)
    image_default_height: int = Field(default=1024, ge=256, le=2048, multiple_of=8)
    image_default_steps: int = Field(default=25, ge=1, le=100)
    image_prompt_model: str = DEFAULT_UNCENSORED_ROLEPLAY_MODEL
    image_model_flux_checkpoint: str = ""
    image_model_sdxl_checkpoint: str = ""
    image_model_anime_checkpoint: str = ""

    max_prompt_chars: int = 4000
    max_tokens: int = 512
    temperature: float = 0.2

    openai_api_key: str | None = None
    documents_db_path: str = "DB/chunks/documents.sqlite"
    use_remote_rag: bool = False
    rag_service_url: str = "http://127.0.0.1:9000"
    rag_timeout_seconds: float = 10.0
    rag_top_k: int = 5
    chat_runs_path: str = Field(
        default="CHAT_RUNS",
        validation_alias=AliasChoices("CHAT_RUNS_PATH", "CHAT_TRACE_PATH"),
    )
    operation_timeout_ms: int = Field(default=10000, validation_alias=AliasChoices("OPERATION_TIMEOUT_MS"))
    jose_dev_token: str | None = None
    chat_auth_mode: Literal["local_open", "bearer_required", "disabled"] = "local_open"

    model_config = SettingsConfigDict(
        env_file=str(ENV_FILE),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    def backend_base_url(self) -> str:
        return self.backend_url.rstrip("/")

    def frontend_allowed_origins(self) -> list[str]:
        return [
            origin.strip()
            for origin in self.frontend_allowed_origins_raw.split(",")
            if origin.strip()
        ]

    def rag_service_base_url(self) -> str:
        return self.rag_service_url.rstrip("/")

    def ollama_api_base_url(self) -> str:
        base_url = self.ollama_base_url.rstrip("/")
        if base_url.endswith("/v1"):
            return base_url[:-3]
        return base_url

    def ollama_v1_base_url(self) -> str:
        base_url = self.ollama_api_base_url()
        if base_url.endswith("/v1"):
            return base_url
        return f"{base_url}/v1"

    def effective_ollama_model(self) -> str | None:
        normalized_model = self.ollama_model.strip()
        return normalized_model or None

    def effective_ollama_timeout_seconds(self) -> float:
        return self.ollama_timeout_seconds

    def effective_roleplay_model(self) -> str | None:
        configured = self.roleplay_model.strip()
        return configured or self.effective_ollama_model()

    def effective_roleplay_analyzer_model(self) -> str | None:
        configured = self.roleplay_analyzer_model.strip()
        return configured or self.effective_roleplay_model()

    def effective_roleplay_allowed_models(self) -> tuple[str, ...]:
        return tuple(
            model
            for model in (item.strip() for item in self.roleplay_allowed_models_raw.split(","))
            if model
        )

    def roleplay_images_path(self) -> Path:
        configured = Path(self.rolchat_images_dir)
        return configured if configured.is_absolute() else REPO_ROOT / configured

    def comfyui_api_base_url(self) -> str:
        return self.comfyui_base_url.rstrip("/")

    def effective_comfyui_timeout_seconds(self) -> float:
        return self.comfyui_timeout_seconds

    def effective_image_prompt_model(self) -> str | None:
        configured = self.image_prompt_model.strip()
        return configured or self.effective_ollama_model()

    def effective_image_checkpoint(self, model: str) -> str | None:
        checkpoints = {
            "flux": self.image_model_flux_checkpoint,
            "sdxl": self.image_model_sdxl_checkpoint,
            "anime": self.image_model_anime_checkpoint,
        }
        configured = checkpoints.get(model, "").strip()
        return configured or None


settings = Settings()
