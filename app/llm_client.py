from collections.abc import Callable

import requests

from app.adapters.openai_client import (
    DEFAULT_OPENAI_MODEL,
    SUPPORTED_MODELS as OPENAI_SUPPORTED_MODELS,
    ask_chat as _ask_openai_chat,
    resolve_model as _resolve_openai_model,
)
from app.adapters.ollama_client import ask_chat as _ask_chat
from app.adapters.ollama_client import list_models as _list_ollama_models
from app.config import settings
from app.llm_errors import LLMClientError as BaseLLMClientError

LLMClientError = BaseLLMClientError
OPENAI_MODEL_PREFIX = "gpt-"
CHAT_SYSTEM_PROMPT = (
    "Eres el asistente de NúcleoChat. Responde a las preguntas de forma clara y concisa. "
    "Si no sabes la respuesta, di que no lo sabes."
)
IMAGE_PROMPT_SYSTEM_PROMPT = """You are an image-generation prompt adapter.

Convert the user's request into a concise, descriptive English prompt
suitable for a FLUX image-generation model.

Preserve all requested subjects, actions, composition, environment,
lighting, mood, colors and visual style.

Do not invent important subjects or alter the user's intent.

If the request is already in English, improve it only when useful.

Return ONLY the final English image prompt.

Do not explain.
Do not use Markdown.
Do not add quotation marks."""

ROLEPLAY_IMAGE_PROMPT_SYSTEM_PROMPT = """You convert completed roleplay scenes into literal English SDXL prompts.

Read the entire COMPLETED_ROLEPLAY_TEXT, but extract only details that can be rendered in one still image at the scene's end.
USER_VISUAL_REQUEST has highest priority for requested clothing, no-clothing state, pose, action and location.
SCENE_STATE contains persistent visual truth and must be preserved exactly until a later request changes it.
CANONICAL_CHARACTER_IDENTITY is fixed and must never be replaced.

Do not invent alternative clothing, poses, characters, locations, objects or physical traits.
Exclude spoken dialogue, quoted phrases, thoughts, intentions, explanations, backstory, memories, metaphors, wishes and hypothetical events.
Resolve pronouns using the supplied character identity and scene state.
Describe only visual composition and camera framing; visible characters and explicitly established sex or anatomical traits; visible body parts; exact posture, orientation and spatial positions; current physical action; clothing or no-clothing state; location, objects, lighting, colors, expression and visual style.
Never infer or invent sex, anatomy, nudity, body parts, poses or spatial relationships that the source does not establish.
When clothing is "none", describe the character as wearing no clothing; never restore default clothing.

Return ONLY concise comma-separated English visual clauses, not narrative prose.
Do not explain. Do not use Markdown. Do not add quotation marks."""

ROLEPLAY_FINAL_IMAGE_COMPOSER_SYSTEM_PROMPT = """Compose the final English image-generation prompt from the supplied draft.

The draft may mix languages and may contain dialogue or narrative text. Translate every retained visual detail into English.
Keep only details that can be represented in one still image:
- scene composition, camera framing and viewpoint;
- visible characters and explicitly established sex or anatomical traits;
- visible body parts, posture, body orientation and spatial position;
- current physical action and spatial relationships between subjects or objects;
- visible appearance, expression, clothing or explicit no-clothing state;
- location, environment, relevant objects, lighting, colors and visual style.

Exclude spoken dialogue, quotations, thoughts, intentions, explanations, memories, backstory, metaphors, wishes, hypothetical events, temporal narration and prompt metadata labels.
An emotion may remain only as a visible facial expression or body-language cue supported by the draft.
Preserve every established visual fact and continuity constraint, but never infer or invent sex, anatomy, nudity, body parts, poses, positions, objects or actions.

Return ONLY concise comma-separated English visual clauses suitable for an image model.
Do not explain. Do not use Markdown. Do not add quotation marks."""

ROLEPLAY_MESSAGE_IMAGE_PROMPT_SYSTEM_PROMPT = """Build one stable English image prompt from the supplied JSON.

CANONICAL_CHARACTER_IDENTITY is fixed. Begin every prompt with its complete, faithful English translation. Never remove, replace or contradict any physical trait from it.
SELECTED_MESSAGE_TEXT is the exact source for the current action, pose, location, objects, clothing, mood, lighting and colors. Translate all its visible details faithfully.
VISUAL_STYLE is fixed when non-empty and must be preserved.
Do not add facts from earlier messages, character memory, scene state or your own interpretation.
When the selected message changes temporary clothing, pose or location, follow it without changing the canonical physical identity.
Exclude spoken dialogue, quotations, thoughts, intentions, explanations, memories, backstory, metaphors, wishes and hypothetical events. Keep only details visible in one still image.
Include explicitly established sex or anatomical traits, visible body parts, posture, orientation and spatial positions; never infer or invent them.

Return ONLY concise comma-separated English visual clauses, not narrative prose.
Do not explain. Do not use Markdown. Do not add quotation marks."""


def _normalize_model_name(model: str | None) -> str | None:
    if not isinstance(model, str):
        return None

    normalized_model = model.strip()
    return normalized_model or None


def _is_openai_model(model: str) -> bool:
    return model.startswith(OPENAI_MODEL_PREFIX) or model in OPENAI_SUPPORTED_MODELS


def _resolve_ollama_model(model: str | None) -> str:
    configured_default_model = settings.effective_ollama_model()
    if model is None:
        selected_model = ""
    else:
        selected_model = model.strip()
    if not selected_model and configured_default_model:
        return configured_default_model
    try:
        available_models = sorted(_list_ollama_models(), key=str.casefold)
    except LLMClientError:
        if selected_model:
            return selected_model
        raise

    if not selected_model:
        if available_models:
            return available_models[0]
        raise LLMClientError(
            "llm_model_not_available",
            "ollama_no_models_available",
        )

    if selected_model in available_models:
        return selected_model

    lowered_model = selected_model.casefold()
    prefix_matches = [
        available_model
        for available_model in available_models
        if available_model.casefold().startswith(lowered_model)
    ]
    if len(prefix_matches) == 1:
        return prefix_matches[0]

    return selected_model


def list_chat_models() -> list[dict[str, object]]:
    items: list[dict[str, object]] = []
    available_ollama_models = sorted(_list_ollama_models(), key=str.casefold)
    default_ollama_model = settings.effective_ollama_model()

    for model_name in available_ollama_models:
        items.append(
            {
                "provider": "ollama",
                "model": model_name,
                "label": model_name,
                "is_default": model_name == default_ollama_model,
            }
        )

    for model_name in sorted(OPENAI_SUPPORTED_MODELS, key=str.casefold):
        items.append(
            {
                "provider": "openai",
                "model": model_name,
                "label": f"OpenAI / {model_name}",
                "is_default": False,
            }
        )
    return items


def resolve_provider_model(
    provider: str | None,
    model: str | None,
) -> tuple[str, str]:
    selected_provider = (provider or "ollama").strip().lower()
    selected_model = _normalize_model_name(model)

    if selected_provider == "ollama":
        if selected_model is not None and _is_openai_model(selected_model):
            raise LLMClientError(
                "invalid_provider_model_pair",
                f"provider_model_pair_invalido: provider={selected_provider}, model={selected_model}",
            )
        return selected_provider, _resolve_ollama_model(selected_model)
    if selected_provider == "openai":
        if selected_model is not None and not _is_openai_model(selected_model):
            raise LLMClientError(
                "invalid_provider_model_pair",
                f"provider_model_pair_invalido: provider={selected_provider}, model={selected_model}",
            )
        selected_model = _resolve_openai_model(selected_model or DEFAULT_OPENAI_MODEL)
        return selected_provider, selected_model

    raise LLMClientError(
        "llm_provider_error",
        f"provider_no_soportado: {provider}",
    )


def ask_chat(
    message: str,
    *,
    provider: str | None = None,
    model: str | None = None,
    max_tokens: int | None = None,
    temperature: float | None = None,
    top_p: float | None = None,
    top_k: int | None = None,
    use_rag: bool | None = None,
    system_prompt: str | None = None,
) -> dict:
    selected_provider, selected_model = resolve_provider_model(provider, model)

    if selected_provider == "openai":
        return _ask_openai_chat(
            message,
            model=selected_model,
            max_tokens=max_tokens,
            temperature=temperature,
            top_p=top_p,
            top_k=top_k,
            use_rag=use_rag,
            system_prompt=system_prompt or CHAT_SYSTEM_PROMPT,
            settings_obj=settings,
        )

    return _ask_chat(
        message,
        model=selected_model,
        temperature=temperature,
        top_p=top_p,
        top_k=top_k,
        use_rag=use_rag,
        num_predict=max_tokens,
        system_prompt=system_prompt or CHAT_SYSTEM_PROMPT,
        requests_module=requests,
        settings_obj=settings,
    )


def build_image_prompt(
    instruction: str,
    *,
    model: str | None = None,
    max_tokens: int | None = None,
    system_prompt: str | None = None,
    ask_chat_fn: Callable[..., dict] = ask_chat,
) -> dict:
    if not isinstance(instruction, str) or not instruction.strip():
        raise LLMClientError("llm_generation_failed", "image_instruction_required")

    result = ask_chat_fn(
        message=instruction.strip(),
        provider="ollama",
        model=model,
        max_tokens=max_tokens,
        temperature=0.0,
        top_p=None,
        top_k=None,
        use_rag=False,
        system_prompt=system_prompt or IMAGE_PROMPT_SYSTEM_PROMPT,
    )
    if not isinstance(result, dict):
        raise LLMClientError("llm_invalid_response", "ollama_image_prompt_invalid")
    if result.get("provider") != "ollama":
        raise LLMClientError("llm_provider_error", "image_prompt_provider_must_be_ollama")

    prompt = result.get("answer")
    if not isinstance(prompt, str) or not prompt.strip():
        raise LLMClientError("llm_missing_content", "ollama_image_prompt_missing")

    return {**result, "answer": prompt.strip()}
