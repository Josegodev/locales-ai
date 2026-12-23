from __future__ import annotations

import logging
import uuid
from collections.abc import Callable
from datetime import datetime, timezone
from pathlib import Path

from app.config import settings
from app.observability.logging import log_event
from app.roleplay.image_models import (
    CharacterImage,
    CharacterImageAudit,
    CharacterImageRecord,
    CharacterImageSyncResult,
    ImageGenerationContext,
)
from app.roleplay.image_store import CharacterImageFileError, CharacterImageFileStore
from app.roleplay.store import (
    RoleplayConflictError,
    RoleplayNotFoundError,
    RoleplayStore,
    RoleplayStoreError,
)


class CharacterImageService:
    def __init__(
        self,
        store: RoleplayStore,
        *,
        file_store: CharacterImageFileStore | None = None,
        settings_obj=settings,
        now_fn: Callable[[], datetime] | None = None,
        token_fn: Callable[[], str] | None = None,
    ) -> None:
        self.store = store
        images_root = (
            settings_obj.roleplay_images_path()
            if hasattr(settings_obj, "roleplay_images_path")
            else store.db_path.parent / "images"
        )
        max_mb = int(getattr(settings_obj, "rolchat_image_max_mb", 20))
        self.file_store = file_store or CharacterImageFileStore(
            images_root,
            max_bytes=max_mb * 1024 * 1024,
        )
        self.now = now_fn or (lambda: datetime.now(timezone.utc))
        self.new_token = token_fn or (lambda: uuid.uuid4().hex[:6])

    @staticmethod
    def _raise_file_error(exc: CharacterImageFileError) -> None:
        raise RoleplayStoreError(exc.code, exc.message) from exc

    @staticmethod
    def _view(record: CharacterImageRecord) -> CharacterImage:
        return CharacterImage(
            id=record.id,
            character_id=record.character_id,
            filename=record.filename,
            image_type=record.image_type,
            is_primary=record.is_primary,
            url=f"/api/roleplay/images/{record.character_id}/{record.id}",
            mime_type=record.mime_type,
            width=record.width,
            height=record.height,
            file_size=record.file_size,
            sha256=record.sha256,
            created_at=record.created_at,
            updated_at=record.updated_at,
        )

    def ensure_character_directory(self, character_id: str) -> Path:
        character = self.store.get_character(character_id)
        try:
            return self.file_store.create_character_directory(character.image_folder)
        except CharacterImageFileError as exc:
            self._raise_file_error(exc)

    def list_character_images(self, character_id: str) -> list[CharacterImage]:
        return [
            self._view(record)
            for record in self.store.list_character_image_records(character_id)
        ]

    def add_reference_image(
        self,
        character_id: str,
        *,
        content: bytes,
        original_filename: str,
        declared_mime: str | None,
        is_primary: bool,
    ) -> CharacterImage:
        character = self.store.get_character(character_id)
        extension = Path(original_filename or "").suffix.casefold()
        try:
            metadata = self.file_store.inspect_image_bytes(
                content,
                extension=extension,
                declared_mime=declared_mime,
            )
        except CharacterImageFileError as exc:
            self._raise_file_error(exc)

        duplicate = self.store.find_character_image_by_sha256(character_id, metadata.sha256)
        if duplicate is not None:
            raise RoleplayConflictError(
                "image_already_exists",
                "La misma imagen ya está registrada para este personaje",
            )

        existing_images = self.store.list_character_image_records(character_id)
        filename = self.file_store.next_reference_filename(
            character.image_folder,
            metadata.extension,
            reserved_filenames={record.filename for record in existing_images},
        )
        try:
            self.file_store.write_image(character.image_folder, filename, content)
        except CharacterImageFileError as exc:
            self._raise_file_error(exc)

        existing_references = [
            record for record in existing_images if record.image_type == "reference"
        ]
        make_primary = is_primary or not existing_references
        try:
            record = self.store.create_character_image_record(
                character_id=character_id,
                filename=filename,
                relative_path=filename,
                image_type="reference",
                is_primary=make_primary,
                mime_type=metadata.mime_type,
                width=metadata.width,
                height=metadata.height,
                file_size=metadata.file_size,
                sha256=metadata.sha256,
            )
        except Exception:
            try:
                self.file_store.delete_image(character.image_folder, filename)
            except CharacterImageFileError:
                pass
            raise
        return self._view(record)

    def delete_character_image(self, character_id: str, image_id: int) -> CharacterImageRecord:
        character = self.store.get_character(character_id)
        record = self.store.get_character_image_record(image_id, character_id=character_id)
        try:
            self.file_store.delete_image(character.image_folder, record.relative_path)
        except CharacterImageFileError as exc:
            self._raise_file_error(exc)
        return self.store.delete_character_image_record(character_id, image_id)

    def set_primary_image(self, character_id: str, image_id: int) -> CharacterImage:
        return self._view(self.store.set_primary_character_image(character_id, image_id))

    def set_image_type(
        self,
        character_id: str,
        image_id: int,
        image_type: str,
    ) -> CharacterImage:
        record = self.store.set_character_image_type(character_id, image_id, image_type)
        references = self.store.list_character_image_records(character_id, image_type="reference")
        if image_type == "reference" and not any(item.is_primary for item in references):
            record = self.store.set_primary_character_image(character_id, image_id)
        return self._view(record)

    def sync_character_images(self, character_id: str) -> CharacterImageSyncResult:
        character = self.store.get_character(character_id)
        try:
            scanned_paths = self.file_store.scan_reference_images(character.image_folder)
        except CharacterImageFileError as exc:
            self._raise_file_error(exc)

        existing = self.store.list_character_image_records(character_id, image_type="reference")
        existing_top_level = {
            record.relative_path: record
            for record in existing
            if len(Path(record.relative_path).parts) == 1
        }
        scanned_names = {path.name for path in scanned_paths}
        added = 0
        removed = 0
        unchanged = 0

        for relative_path, record in existing_top_level.items():
            if relative_path not in scanned_names:
                self.store.delete_character_image_record(character_id, record.id)
                removed += 1

        for path in scanned_paths:
            try:
                metadata = self.file_store.inspect_image_file(path)
            except CharacterImageFileError as exc:
                log_event(
                    component="roleplay.image_store",
                    event="sync_file_rejected",
                    level=logging.WARNING,
                    character_id=character_id,
                    filename=path.name,
                    error_code=exc.code,
                )
                continue

            current = existing_top_level.get(path.name)
            if current is not None:
                if current.sha256 != metadata.sha256:
                    try:
                        self.store.update_character_image_metadata(
                            current.id,
                            mime_type=metadata.mime_type,
                            width=metadata.width,
                            height=metadata.height,
                            file_size=metadata.file_size,
                            sha256=metadata.sha256,
                        )
                    except RoleplayConflictError:
                        log_event(
                            component="roleplay.image_store",
                            event="sync_duplicate_rejected",
                            level=logging.WARNING,
                            character_id=character_id,
                            filename=path.name,
                            error_code="image_already_exists",
                        )
                unchanged += 1
                continue

            duplicate = self.store.find_character_image_by_sha256(character_id, metadata.sha256)
            if duplicate is not None:
                unchanged += 1
                continue
            references = self.store.list_character_image_records(
                character_id,
                image_type="reference",
            )
            self.store.create_character_image_record(
                character_id=character_id,
                filename=path.name,
                relative_path=path.name,
                image_type="reference",
                is_primary=not references,
                mime_type=metadata.mime_type,
                width=metadata.width,
                height=metadata.height,
                file_size=metadata.file_size,
                sha256=metadata.sha256,
            )
            added += 1

        return CharacterImageSyncResult(added=added, removed=removed, unchanged=unchanged)

    def resolve_reference_image(
        self,
        character_id: str,
        *,
        session_id: str | None = None,
        requested_image_id: int | None = None,
    ) -> CharacterImageRecord | None:
        return self.store.resolve_reference_image_record(
            character_id,
            session_id=session_id,
            requested_image_id=requested_image_id,
        )

    def build_generation_context(
        self,
        session_id: str,
        *,
        requested_image_id: int | None = None,
    ) -> ImageGenerationContext:
        session = self.store.get_session(session_id)
        character = self.store.get_character(str(session.character_id))
        reference = self.resolve_reference_image(
            str(character.id),
            session_id=session_id,
            requested_image_id=requested_image_id,
        )
        try:
            output_directory = self.file_store.create_character_directory(
                character.image_folder
            ) / "generated"
            reference_path = (
                self.file_store.resolve_safe_path(character.image_folder, reference.relative_path)
                if reference is not None
                else None
            )
        except CharacterImageFileError as exc:
            self._raise_file_error(exc)
        if reference_path is not None and not reference_path.is_file():
            raise RoleplayNotFoundError(
                "reference_image_file_missing",
                "La referencia seleccionada ya no existe en el filesystem",
            )
        return ImageGenerationContext(
            character_id=str(character.id),
            character_name=character.name,
            reference_image_id=reference.id if reference is not None else None,
            reference_image_path=reference_path,
            output_directory=output_directory,
        )

    def register_generated_image(
        self,
        character_id: str,
        *,
        content: bytes,
        source_filename: str,
        declared_mime: str | None,
    ) -> CharacterImage:
        character = self.store.get_character(character_id)
        extension = Path(source_filename).suffix.casefold()
        try:
            metadata = self.file_store.inspect_image_bytes(
                content,
                extension=extension,
                declared_mime=declared_mime,
            )
        except CharacterImageFileError as exc:
            self._raise_file_error(exc)
        duplicate = self.store.find_character_image_by_sha256(character_id, metadata.sha256)
        if duplicate is not None:
            return self._view(duplicate)

        filename = (
            f"{self.now().astimezone(timezone.utc).strftime('%Y%m%d_%H%M%S')}_"
            f"{self.new_token()}{metadata.extension}"
        )
        relative_path = f"generated/{filename}"
        try:
            self.file_store.write_image(character.image_folder, relative_path, content)
        except CharacterImageFileError as exc:
            self._raise_file_error(exc)
        try:
            record = self.store.create_character_image_record(
                character_id=character_id,
                filename=filename,
                relative_path=relative_path,
                image_type="generated",
                is_primary=False,
                mime_type=metadata.mime_type,
                width=metadata.width,
                height=metadata.height,
                file_size=metadata.file_size,
                sha256=metadata.sha256,
            )
        except Exception:
            try:
                self.file_store.delete_image(character.image_folder, relative_path)
            except CharacterImageFileError:
                pass
            raise
        return self._view(record)

    def resolve_image_file(self, character_id: str, image_id: int) -> tuple[Path, str | None]:
        character = self.store.get_character(character_id)
        record = self.store.get_character_image_record(image_id, character_id=character_id)
        try:
            path = self.file_store.resolve_safe_path(character.image_folder, record.relative_path)
        except CharacterImageFileError as exc:
            self._raise_file_error(exc)
        if not path.is_file():
            raise RoleplayNotFoundError(
                "character_image_file_missing",
                "El fichero de imagen no existe",
            )
        return path, record.mime_type

    def discover_character_image_folders(self) -> dict[str, list[str]]:
        characters = self.store.list_characters()
        known = {character.image_folder: str(character.id) for character in characters}
        synced: list[str] = []
        orphan: list[str] = []
        for folder in self.file_store.list_character_folders():
            character_id = known.get(folder)
            if character_id is None:
                orphan.append(folder)
                log_event(
                    component="roleplay.image_store",
                    event="orphan_image_folder",
                    level=logging.WARNING,
                    image_folder=folder,
                )
                continue
            self.sync_character_images(character_id)
            synced.append(folder)
        return {"synced": synced, "orphan": orphan}

    def audit_character_image_store(self) -> CharacterImageAudit:
        characters = self.store.list_characters()
        known_folders = {character.image_folder for character in characters}
        missing_files = 0
        orphan_files = 0
        duplicate_hashes = 0
        seen_hashes: dict[tuple[str, str], int] = {}

        for character in characters:
            self.file_store.create_character_directory(character.image_folder)
            records = self.store.list_character_image_records(str(character.id))
            registered_paths = {record.relative_path for record in records}
            for record in records:
                path = self.file_store.resolve_safe_path(
                    character.image_folder,
                    record.relative_path,
                )
                if not path.is_file():
                    missing_files += 1
                if record.sha256:
                    key = (str(character.id), record.sha256)
                    if key in seen_hashes:
                        duplicate_hashes += 1
                    else:
                        seen_hashes[key] = record.id
            for path in self.file_store.scan_reference_images(character.image_folder):
                if path.name not in registered_paths:
                    orphan_files += 1

        folders = set(self.file_store.list_character_folders())
        audit = CharacterImageAudit(
            characters=len(characters),
            missing_files=missing_files,
            orphan_files=orphan_files,
            orphan_folders=len(folders - known_folders),
            duplicate_hashes=duplicate_hashes,
        )
        log_event(
            component="roleplay.image_store",
            event="audit",
            **audit.model_dump(),
        )
        return audit


__all__ = ["CharacterImageService"]
