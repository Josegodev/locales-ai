from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator


CharacterImageType = Literal["reference", "generated", "avatar"]


class _StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


@dataclass(frozen=True)
class CharacterImageRecord:
    id: int
    character_id: str
    filename: str
    relative_path: str
    image_type: CharacterImageType
    is_primary: bool
    mime_type: str | None
    width: int | None
    height: int | None
    file_size: int | None
    sha256: str | None
    created_at: str
    updated_at: str


@dataclass(frozen=True)
class ImageFileMetadata:
    mime_type: str
    width: int
    height: int
    file_size: int
    sha256: str
    extension: str


@dataclass(frozen=True)
class ImageGenerationContext:
    character_id: str
    character_name: str
    reference_image_id: int | None
    reference_image_path: Path | None
    output_directory: Path


class CharacterImage(_StrictModel):
    id: int
    character_id: UUID
    filename: str
    image_type: CharacterImageType
    is_primary: bool
    url: str
    mime_type: str | None = None
    width: int | None = None
    height: int | None = None
    file_size: int | None = None
    sha256: str | None = None
    created_at: datetime
    updated_at: datetime


class CharacterImageList(_StrictModel):
    character_id: UUID
    images: list[CharacterImage] = Field(default_factory=list)


class CharacterImagePatch(_StrictModel):
    is_primary: bool | None = None
    image_type: CharacterImageType | None = None

    @model_validator(mode="after")
    def validate_change(self) -> "CharacterImagePatch":
        if not self.model_fields_set:
            raise ValueError("character_image_patch_empty")
        if "is_primary" in self.model_fields_set and self.is_primary is not True:
            raise ValueError("is_primary_must_be_true")
        if self.is_primary and self.image_type not in {None, "reference"}:
            raise ValueError("primary_image_must_be_reference")
        if self.image_type == "avatar":
            raise ValueError("avatar_image_type_not_supported")
        return self


class CharacterImageSyncResult(_StrictModel):
    added: int
    removed: int
    unchanged: int


class CharacterImageDeleteResponse(_StrictModel):
    status: Literal["deleted"] = "deleted"
    id: int


class CharacterImageAudit(_StrictModel):
    characters: int = 0
    missing_files: int = 0
    orphan_files: int = 0
    orphan_folders: int = 0
    duplicate_hashes: int = 0


__all__ = [
    "CharacterImage",
    "CharacterImageAudit",
    "CharacterImageDeleteResponse",
    "CharacterImageList",
    "CharacterImagePatch",
    "CharacterImageRecord",
    "CharacterImageSyncResult",
    "CharacterImageType",
    "ImageFileMetadata",
    "ImageGenerationContext",
]
