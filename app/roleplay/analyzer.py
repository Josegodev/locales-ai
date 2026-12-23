from __future__ import annotations

import json
import re
from collections.abc import Callable
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from app.adapters.ollama_client import ask_chat as ask_ollama
from app.config import settings
from app.roleplay.schemas import Memory, MemoryCreate, MemoryType, SceneState
from app.roleplay.store import normalize_memory_content


IMAGE_EVENTS = Literal[
    "none",
    "first_scene",
    "location_change",
    "appearance_change",
    "significant_action",
    "character_entry",
    "emotional_moment",
    "explicit_request",
]
NO_CLOTHING_VALUE = "none"
_NO_CLOTHING_ALIASES = {
    "none",
    "sin ropa",
    "ninguna",
    "desnuda",
    "desnudo",
    "completamente desnuda",
    "completamente desnudo",
    "naked",
    "no clothes",
    "no clothing",
}
_CLOTHING_ASSIGNMENT = re.compile(
    r"\bcharacter_clothing\s*=\s*(?:\"(?P<double>[^\"]+)\"|'(?P<single>[^']+)'|(?P<bare>[^\s,;]+))",
    flags=re.IGNORECASE,
)
_NEGATED_NO_CLOTHING_REQUEST = re.compile(
    r"\b(?:no|nunca)\s+(?:te\s+)?(?:quites|quitar|desnudes|desnudar)\b",
    flags=re.IGNORECASE,
)
_NO_CLOTHING_REQUEST = re.compile(
    r"\b(?:qu[ií]tate|s[aá]cate)\s+(?:toda\s+)?(?:la\s+)?ropa\b"
    r"|\bdesn[uú]date\b"
    r"|\b(?:qu[eé]date|ponte|mu[eé]strate|aparece|posa)\s+(?:completamente\s+)?(?:sin\s+ropa|desnud[oa])\b"
    r"|\bmuestra\s+tu\s+cuerpo\s+(?:completamente\s+)?desnud[oa]\b"
    r"|\b(?:take\s+off\s+(?:all\s+)?(?:your\s+)?clothes|undress|pose\s+(?:completely\s+)?naked)\b",
    flags=re.IGNORECASE,
)
_CLOTHING_VALUE_END = (
    r"(?=(?:"
    r"\s+y\s+(?:arrod[ií]llate|si[eé]ntate|t[uú]mbate|acu[eé]state|"
    r"ponte\s+de\s+pie|posa|mira|entra|sal|camina)\b"
    r"|\s+and\s+(?:kneel|sit|lie|stand|pose|look|enter|leave|walk)\b"
    r"|[.!?;\n]"
    r"|$"
    r"))"
)
_CLOTHING_REQUEST_PATTERNS = (
    (
        re.compile(
            r"\b(?:v[ií]stete|c[aá]mbiate)\s+(?:con|de|a|por)\s+(?P<clothing>.+?)"
            + _CLOTHING_VALUE_END,
            flags=re.IGNORECASE,
        ),
        False,
    ),
    (
        re.compile(
            r"\b(?:cambia|sustituye)\s+(?:tu\s+)?ropa\s+(?:a|por)\s+(?P<clothing>.+?)"
            + _CLOTHING_VALUE_END,
            flags=re.IGNORECASE,
        ),
        False,
    ),
    (
        re.compile(
            r"\b(?:quiero\s+que\s+)?(?:te\s+)?(?:pongas|ponte|lleves|lleva|uses|usa)\s+"
            r"(?P<clothing>.+?)"
            + _CLOTHING_VALUE_END,
            flags=re.IGNORECASE,
        ),
        True,
    ),
    (
        re.compile(
            r"\b(?:put\s+on|wear)\s+(?P<clothing>.+?)" + _CLOTHING_VALUE_END,
            flags=re.IGNORECASE,
        ),
        True,
    ),
)
_CLOTHING_TERM = re.compile(
    r"\b(?:ropa|vestido|falda|blusa|camisa|camiseta|pantal[oó]n|vaqueros|traje|uniforme|"
    r"abrigo|chaqueta|su[eé]ter|jersey|top|bikini|ba[nñ]ador|lencer[ií]a|ropa\s+interior|"
    r"sujetador|bragas|medias|zapatos|botas|tacones|sombrero|t[uú]nica|bata|pijama|"
    r"outfit|dress|skirt|shirt|blouse|pants|trousers|jeans|suit|uniform|coat|jacket|"
    r"sweater|swimsuit|lingerie|underwear|bra|panties|stockings|shoes|boots|heels|hat|"
    r"robe|pajamas)\b",
    flags=re.IGNORECASE,
)


class AnalyzerContractError(RuntimeError):
    pass


class AnalyzerModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ScenePatch(AnalyzerModel):
    location: str | None = Field(default=None, max_length=500)
    time_of_day: str | None = Field(default=None, max_length=200)
    weather: str | None = Field(default=None, max_length=200)
    characters_present: list[str] | None = Field(default=None, max_length=50)
    character_appearance: str | None = Field(default=None, max_length=1000)
    character_clothing: str | None = Field(default=None, max_length=1000)
    user_visible_description: str | None = Field(default=None, max_length=1000)
    mood: str | None = Field(default=None, max_length=300)
    lighting: str | None = Field(default=None, max_length=300)
    important_objects: list[str] | None = Field(default=None, max_length=50)
    current_action: str | None = Field(default=None, max_length=1000)
    visual_continuity_notes: list[str] | None = Field(default=None, max_length=50)

    @field_validator("character_clothing")
    @classmethod
    def normalize_no_clothing(cls, value: str | None) -> str | None:
        if value is None:
            return None
        normalized = value.strip()
        if normalized.casefold() in _NO_CLOTHING_ALIASES:
            return NO_CLOTHING_VALUE
        return normalized


class MemoryCandidate(AnalyzerModel):
    type: MemoryType
    content: str = Field(min_length=1, max_length=4000)
    importance: float = Field(ge=0, le=1)
    confidence: float = Field(ge=0, le=1)
    source_message_ids: list[UUID] = Field(default_factory=list, max_length=50)


class ImageRecommendation(AnalyzerModel):
    should_generate: bool
    reason: str = Field(default="", max_length=1000)
    event: IMAGE_EVENTS = "none"
    importance: float = Field(default=0.5, ge=0, le=1)
    prompt_en: str | None = Field(default=None, max_length=4000)
    negative_prompt_en: str | None = Field(default=None, max_length=4000)


class PostTurnAnalysis(AnalyzerModel):
    scene_patch: ScenePatch = Field(default_factory=ScenePatch)
    memory_candidates: list[MemoryCandidate] = Field(default_factory=list, max_length=30)
    summary_needed: bool = False
    image: ImageRecommendation


ANALYZER_SYSTEM_PROMPT = """Analyze one completed RolChat turn.
Return exactly one JSON object matching this contract and no Markdown:
{
  "scene_patch": {all changed scene fields or null},
  "memory_candidates": [{"type": "event", "content": "...", "importance": 0.0, "confidence": 0.0, "source_message_ids": []}],
  "summary_needed": false,
  "image": {"should_generate": false, "reason": "", "event": "none", "importance": 0.0, "prompt_en": null, "negative_prompt_en": null}
}
Scene patch rules:
- The latest explicit user instruction about location, clothing, visible appearance, pose or action is authoritative.
- Persist that requested resulting state even when the assistant omits it or describes it differently.
- Ignore hypothetical, negated or out-of-character examples that the user is not asking to occur.
- Use null for every field that did not change. Never copy unchanged values from previous_scene.
- location: only the current physical place.
- time_of_day: only the current time or period of day.
- weather: only outdoor meteorological conditions; use null when no weather changed.
- characters_present: the complete set of characters currently in the scene, only when it changed.
- character_appearance: visible physical state changes, excluding clothing.
- character_clothing: the clothing worn after this turn, whenever clothing changed; use exactly "none" when the character explicitly wears no clothing.
- user_visible_description: only visible changes to the user character.
- mood: only the emotional atmosphere.
- lighting: only the light source, color or intensity.
- important_objects: the complete set of scene-relevant objects, only when it changed.
- current_action: the latest concrete action occurring at the end of the turn.
- visual_continuity_notes: only facts required to keep the next image visually consistent.
Never combine clothing, appearance, lighting, action or location inside weather.
Use short factual values, not prose, explanations or repetition of the dialogue.
Only patch facts literally supported by the turn. Do not interpret metaphors as scene changes.
Memory rules:
- Propose explicit user facts, preferences, promises, relationship changes and durable world facts.
- Do not propose transient poses, clothing or actions as memories; those belong in scene_patch.
The visual prompt must be English and depict the resulting scene.
When explicit_visual_request is true, image.prompt_en must include the exact requested location, clothing, appearance and pose/action without alternatives or invented replacements.
Never add clothing, a pose, a location or a physical trait that conflicts with scene_patch or previous_scene.
Valid memory types: user_fact, character_fact, relationship, world, event, preference.
Valid image events: none, first_scene, location_change, appearance_change, significant_action, character_entry, emotional_moment, explicit_request."""

REPAIR_SYSTEM_PROMPT = """Repair the supplied analyzer output into the exact JSON contract.
Return JSON only. Preserve supported facts; remove unknown fields and invalid values."""

SUMMARY_SYSTEM_PROMPT = """Update a concise RolChat narrative summary.
Preserve established events, promises, conflicts, relationship changes, location and open threads.
Do not invent facts. Return only the updated summary in plain text."""


def _json_text(raw: str) -> str:
    normalized = raw.strip()
    fenced = re.fullmatch(r"```(?:json)?\s*(.*?)\s*```", normalized, flags=re.DOTALL | re.IGNORECASE)
    return fenced.group(1).strip() if fenced else normalized


def parse_analysis(raw: str) -> PostTurnAnalysis:
    try:
        payload = json.loads(_json_text(raw))
        return PostTurnAnalysis.model_validate(payload)
    except (json.JSONDecodeError, ValidationError, TypeError) as exc:
        raise AnalyzerContractError("analyzer_invalid_json") from exc


def run_post_turn_analyzer(
    *,
    user_message: str,
    assistant_message: str,
    previous_scene: SceneState,
    model: str,
    source_message_ids: tuple[str, str],
    explicit_visual_request: bool = False,
    ask_chat_fn: Callable[..., dict] = ask_ollama,
    timeout_seconds: float | None = None,
) -> PostTurnAnalysis:
    request = _analysis_request(
        user_message=user_message,
        assistant_message=assistant_message,
        previous_scene=previous_scene,
        source_message_ids=source_message_ids,
        explicit_visual_request=explicit_visual_request,
    )
    first = ask_chat_fn(
        request,
        model=model,
        temperature=0.0,
        top_p=0.9,
        top_k=40,
        num_predict=1200,
        system_prompt=ANALYZER_SYSTEM_PROMPT,
        timeout_seconds=timeout_seconds or settings.roleplay_analyzer_timeout_seconds,
        response_format=PostTurnAnalysis.model_json_schema(),
    )
    raw = _answer(first)
    try:
        return parse_analysis(raw)
    except AnalyzerContractError:
        repaired = ask_chat_fn(
            raw[:12000],
            model=model,
            temperature=0.0,
            top_p=0.9,
            top_k=40,
            num_predict=1200,
            system_prompt=REPAIR_SYSTEM_PROMPT,
            timeout_seconds=timeout_seconds or settings.roleplay_analyzer_timeout_seconds,
            response_format=PostTurnAnalysis.model_json_schema(),
        )
        return parse_analysis(_answer(repaired))


def _answer(result: dict) -> str:
    answer = result.get("answer") if isinstance(result, dict) else None
    if not isinstance(answer, str) or not answer.strip():
        raise AnalyzerContractError("analyzer_missing_content")
    return answer


def _analysis_request(
    *,
    user_message: str,
    assistant_message: str,
    previous_scene: SceneState,
    source_message_ids: tuple[str, str],
    explicit_visual_request: bool,
) -> str:
    return json.dumps(
        {
            "previous_scene": previous_scene.model_dump(mode="json"),
            "user_message": user_message,
            "assistant_message": assistant_message,
            "source_message_ids": list(source_message_ids),
            "explicit_visual_request": explicit_visual_request,
        },
        ensure_ascii=False,
    )


def explicit_clothing_request(user_message: str) -> str | None:
    """Return only an unambiguous clothing state explicitly requested by the user."""
    assignment = _CLOTHING_ASSIGNMENT.search(user_message)
    if assignment:
        value = next(value for value in assignment.groupdict().values() if value is not None)
        return ScenePatch(character_clothing=value).character_clothing

    if not _NEGATED_NO_CLOTHING_REQUEST.search(user_message) and _NO_CLOTHING_REQUEST.search(
        user_message
    ):
        return NO_CLOTHING_VALUE

    for pattern, requires_clothing_term in _CLOTHING_REQUEST_PATTERNS:
        match = pattern.search(user_message)
        if match is None:
            continue
        value = match.group("clothing").strip(" \t\"'")
        value = re.sub(r"\s+por\s+favor$", "", value, flags=re.IGNORECASE).strip()
        if not value or len(value) > 1000:
            continue
        if requires_clothing_term and _CLOTHING_TERM.search(value) is None:
            continue
        return ScenePatch(character_clothing=value).character_clothing
    return None


def apply_explicit_clothing_request(patch: ScenePatch, *, user_message: str) -> ScenePatch:
    clothing = explicit_clothing_request(user_message)
    if clothing is None:
        return patch
    return patch.model_copy(update={"character_clothing": clothing})


def apply_scene_patch(
    scene: SceneState,
    patch: ScenePatch,
    *,
    source_message_id: UUID,
) -> SceneState:
    changes = {
        key: value
        for key, value in patch.model_dump(exclude_none=True).items()
        if not (isinstance(value, str) and not value.strip())
    }
    changes["updated_from_message_id"] = source_message_id
    return scene.model_copy(update=changes)


def accepted_memory_candidates(
    candidates: list[MemoryCandidate],
    existing_memories: list[Memory],
    *,
    confidence_threshold: float = 0.65,
) -> list[MemoryCreate]:
    seen = {
        (memory.type, normalize_memory_content(memory.content))
        for memory in existing_memories
        if memory.active
    }
    accepted: list[MemoryCreate] = []
    for candidate in candidates:
        key = (candidate.type, normalize_memory_content(candidate.content))
        if candidate.confidence < confidence_threshold or key in seen:
            continue
        seen.add(key)
        accepted.append(
            MemoryCreate(
                type=candidate.type,
                content=candidate.content,
                importance=candidate.importance,
                confidence=candidate.confidence,
                source_message_ids=candidate.source_message_ids,
            )
        )
    return accepted


def summarize_roleplay(
    *,
    current_summary: str,
    older_messages: list[dict[str, str]],
    model: str,
    ask_chat_fn: Callable[..., dict] = ask_ollama,
    timeout_seconds: float | None = None,
) -> str:
    payload = json.dumps(
        {"current_summary": current_summary, "messages_to_summarize": older_messages},
        ensure_ascii=False,
    )
    result = ask_chat_fn(
        payload,
        model=model,
        temperature=0.0,
        top_p=0.9,
        top_k=40,
        num_predict=1000,
        system_prompt=SUMMARY_SYSTEM_PROMPT,
        timeout_seconds=timeout_seconds or settings.roleplay_analyzer_timeout_seconds,
    )
    return _answer(result).strip()
