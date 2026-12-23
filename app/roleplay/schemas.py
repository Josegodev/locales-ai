from __future__ import annotations

import re
from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


RoleplayFrequency = Literal["low", "medium", "high"]
MemoryType = Literal[
    "user_fact",
    "character_fact",
    "relationship",
    "world",
    "event",
    "preference",
]
ImageStatus = Literal["queued", "generating", "completed", "failed", "cancelled"]
MessageStatus = Literal["generating", "completed", "failed", "superseded"]
MessageRole = Literal["user", "assistant"]

NonEmptyText = Annotated[str, Field(min_length=1)]
_CONTROL_CHARACTERS = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


def _clean_text(value: str) -> str:
    return _CONTROL_CHARACTERS.sub("", value).strip()


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class SceneState(StrictModel):
    location: str = Field(default="", max_length=500)
    time_of_day: str = Field(default="", max_length=200)
    weather: str = Field(default="", max_length=200)
    characters_present: list[str] = Field(default_factory=list, max_length=50)
    character_appearance: str = Field(default="", max_length=1000)
    character_clothing: str = Field(default="", max_length=1000)
    user_visible_description: str = Field(default="", max_length=1000)
    mood: str = Field(default="", max_length=300)
    lighting: str = Field(default="", max_length=300)
    important_objects: list[str] = Field(default_factory=list, max_length=50)
    current_action: str = Field(default="", max_length=1000)
    visual_continuity_notes: list[str] = Field(default_factory=list, max_length=50)
    updated_from_message_id: UUID | None = None


class CharacterFields(StrictModel):
    name: str = Field(min_length=1, max_length=120)
    tagline: str = Field(default="", max_length=300)
    personality: str = Field(default="", max_length=8000)
    speech_style: str = Field(default="", max_length=4000)
    behavior_rules: list[str] = Field(default_factory=list, max_length=32)
    scenario: str = Field(default="", max_length=8000)
    greeting: str = Field(default="", max_length=4000)
    visual_identity: str = Field(default="", max_length=4000)
    default_clothing: str = Field(default="", max_length=2000)
    image_style: str = Field(default="", max_length=2000)
    negative_prompt: str = Field(default="", max_length=4000)
    avatar_path: str | None = Field(default=None, max_length=500)
    default_seed: int | None = Field(default=None, ge=0, le=9_223_372_036_854_775_807)

    @field_validator(
        "name",
        "tagline",
        "personality",
        "speech_style",
        "scenario",
        "greeting",
        "visual_identity",
        "default_clothing",
        "image_style",
        "negative_prompt",
    )
    @classmethod
    def clean_character_text(cls, value: str) -> str:
        return _clean_text(value)

    @field_validator("name")
    @classmethod
    def require_name(cls, value: str) -> str:
        if not value:
            raise ValueError("character_name_required")
        return value

    @field_validator("behavior_rules")
    @classmethod
    def clean_rules(cls, value: list[str]) -> list[str]:
        rules = [_clean_text(rule) for rule in value]
        if any(not rule for rule in rules):
            raise ValueError("behavior_rule_empty")
        if any(len(rule) > 1000 for rule in rules):
            raise ValueError("behavior_rule_too_long")
        return rules

    @field_validator("avatar_path")
    @classmethod
    def validate_avatar_path(cls, value: str | None) -> str | None:
        if value is None:
            return None
        normalized = _clean_text(value)
        if not normalized:
            return None
        if normalized.startswith(("/", "\\")) or ".." in normalized.replace("\\", "/").split("/"):
            raise ValueError("avatar_path_invalid")
        return normalized


class CharacterCreate(CharacterFields):
    pass


class PrimaryCharacterImage(StrictModel):
    id: int
    url: str


class CharacterPatch(StrictModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    tagline: str | None = Field(default=None, max_length=300)
    personality: str | None = Field(default=None, max_length=8000)
    speech_style: str | None = Field(default=None, max_length=4000)
    behavior_rules: list[str] | None = Field(default=None, max_length=32)
    scenario: str | None = Field(default=None, max_length=8000)
    greeting: str | None = Field(default=None, max_length=4000)
    visual_identity: str | None = Field(default=None, max_length=4000)
    default_clothing: str | None = Field(default=None, max_length=2000)
    image_style: str | None = Field(default=None, max_length=2000)
    negative_prompt: str | None = Field(default=None, max_length=4000)
    avatar_path: str | None = Field(default=None, max_length=500)
    default_seed: int | None = Field(default=None, ge=0, le=9_223_372_036_854_775_807)

    @field_validator(
        "name",
        "tagline",
        "personality",
        "speech_style",
        "scenario",
        "greeting",
        "visual_identity",
        "default_clothing",
        "image_style",
        "negative_prompt",
    )
    @classmethod
    def clean_optional_text(cls, value: str | None) -> str | None:
        return _clean_text(value) if value is not None else None

    @field_validator("behavior_rules")
    @classmethod
    def clean_optional_rules(cls, value: list[str] | None) -> list[str] | None:
        if value is None:
            return None
        return CharacterFields.clean_rules(value)

    @field_validator("avatar_path")
    @classmethod
    def validate_optional_avatar_path(cls, value: str | None) -> str | None:
        return CharacterFields.validate_avatar_path(value)

    @model_validator(mode="after")
    def reject_null_required_fields(self):
        nullable_fields = {"avatar_path", "default_seed"}
        invalid = [
            field
            for field in self.model_fields_set
            if field not in nullable_fields and getattr(self, field) is None
        ]
        if invalid:
            raise ValueError(f"character_patch_null_not_allowed: {','.join(sorted(invalid))}")
        return self


class Character(CharacterFields):
    id: UUID
    image_folder: str = ""
    primary_image: PrimaryCharacterImage | None = None
    reference_image_count: int = 0
    created_at: datetime
    updated_at: datetime


class SessionCreate(StrictModel):
    character_id: UUID
    title: str = Field(default="Nueva sesión", min_length=1, max_length=200)
    auto_image_enabled: bool | None = None
    image_frequency: RoleplayFrequency | None = None

    @field_validator("title")
    @classmethod
    def clean_title(cls, value: str) -> str:
        normalized = _clean_text(value)
        if not normalized:
            raise ValueError("session_title_required")
        return normalized


class SessionPatch(StrictModel):
    title: str | None = Field(default=None, min_length=1, max_length=200)
    summary: str | None = Field(default=None, max_length=16000)
    scene_state: SceneState | None = None
    auto_image_enabled: bool | None = None
    image_frequency: RoleplayFrequency | None = None
    active_reference_image_id: int | None = Field(default=None, ge=1)

    @field_validator("title", "summary")
    @classmethod
    def clean_optional_session_text(cls, value: str | None) -> str | None:
        return _clean_text(value) if value is not None else None

    @model_validator(mode="after")
    def reject_null_fields(self):
        invalid = [
            field
            for field in self.model_fields_set
            if field != "active_reference_image_id" and getattr(self, field) is None
        ]
        if invalid:
            raise ValueError(f"session_patch_null_not_allowed: {','.join(sorted(invalid))}")
        return self


class Session(StrictModel):
    id: UUID
    character_id: UUID
    title: str
    summary: str
    scene_state: SceneState
    turn_count: int
    auto_image_enabled: bool
    image_frequency: RoleplayFrequency
    active_reference_image_id: int | None = None
    created_at: datetime
    updated_at: datetime


class Message(StrictModel):
    id: UUID
    session_id: UUID
    role: MessageRole
    content: str
    ordinal: int
    status: MessageStatus
    metadata: dict = Field(default_factory=dict)
    created_at: datetime
    updated_at: datetime


class MemoryCreate(StrictModel):
    type: MemoryType
    content: str = Field(min_length=1, max_length=4000)
    importance: float = Field(default=0.5, ge=0, le=1)
    confidence: float = Field(default=1.0, ge=0, le=1)
    source_message_ids: list[UUID] = Field(default_factory=list, max_length=50)
    pinned: bool = False

    @field_validator("content")
    @classmethod
    def clean_content(cls, value: str) -> str:
        normalized = _clean_text(value)
        if not normalized:
            raise ValueError("memory_content_required")
        return normalized


class MemoryPatch(StrictModel):
    type: MemoryType | None = None
    content: str | None = Field(default=None, min_length=1, max_length=4000)
    importance: float | None = Field(default=None, ge=0, le=1)
    confidence: float | None = Field(default=None, ge=0, le=1)
    source_message_ids: list[UUID] | None = Field(default=None, max_length=50)
    pinned: bool | None = None
    active: bool | None = None

    @field_validator("content")
    @classmethod
    def clean_optional_content(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return MemoryCreate.clean_content(value)

    @model_validator(mode="after")
    def reject_null_fields(self):
        invalid = [field for field in self.model_fields_set if getattr(self, field) is None]
        if invalid:
            raise ValueError(f"memory_patch_null_not_allowed: {','.join(sorted(invalid))}")
        return self


class Memory(StrictModel):
    id: UUID
    session_id: UUID
    character_id: UUID | None = None
    type: MemoryType
    content: str
    importance: float
    confidence: float
    source_message_ids: list[UUID]
    pinned: bool
    active: bool
    created_at: datetime
    updated_at: datetime


class RoleplayImage(StrictModel):
    id: UUID
    session_id: UUID
    source_message_id: UUID
    job_id: str | None = None
    prompt: str
    negative_prompt: str
    workflow: str
    model: Literal["flux", "sdxl", "anime"]
    seed: int
    width: int
    height: int
    steps: int
    output_filename: str | None = None
    reference_image_id: int | None = None
    character_image_id: int | None = None
    status: ImageStatus
    error_code: str | None = None
    error_message: str | None = None
    automatic: bool
    created_at: datetime
    updated_at: datetime


class SessionDetail(Session):
    character: Character
    messages: list[Message] = Field(default_factory=list)
    memories: list[Memory] = Field(default_factory=list)
    images: list[RoleplayImage] = Field(default_factory=list)


class RoleplayChatRequest(StrictModel):
    message: str = Field(min_length=1, max_length=12000)
    model: str | None = Field(default=None, min_length=1, max_length=500)
    temperature: float = Field(default=0.7, ge=0, le=1.5)
    explicit_image: bool = False
    debug: bool = False

    @field_validator("message", "model")
    @classmethod
    def clean_chat_text(cls, value: str | None) -> str | None:
        if value is None:
            return None
        normalized = _clean_text(value)
        if not normalized:
            raise ValueError("roleplay_chat_text_required")
        return normalized


class RoleplayRegenerateRequest(StrictModel):
    model: str | None = Field(default=None, min_length=1, max_length=500)
    temperature: float = Field(default=0.7, ge=0, le=1.5)
    debug: bool = False

    @field_validator("model")
    @classmethod
    def clean_regeneration_model(cls, value: str | None) -> str | None:
        return RoleplayChatRequest.clean_chat_text(value)


class RoleplayImageRequest(StrictModel):
    prompt_en: str | None = Field(default=None, min_length=1, max_length=4000)
    negative_prompt_en: str | None = Field(default=None, max_length=4000)
    model: Literal["flux", "sdxl", "anime"] | None = None
    width: int | None = Field(default=None, ge=256, le=2048, multiple_of=8, strict=True)
    height: int | None = Field(default=None, ge=256, le=2048, multiple_of=8, strict=True)
    steps: int | None = Field(default=None, ge=1, le=100, strict=True)
    seed: int | None = Field(default=None, ge=0, le=9_223_372_036_854_775_807, strict=True)
    reference_image_id: int | None = Field(default=None, ge=1, strict=True)

    @field_validator("prompt_en", "negative_prompt_en")
    @classmethod
    def clean_image_text(cls, value: str | None) -> str | None:
        if value is None:
            return None
        normalized = _clean_text(value)
        return normalized or None


class DeleteResponse(StrictModel):
    status: Literal["deleted"] = "deleted"
    id: UUID
