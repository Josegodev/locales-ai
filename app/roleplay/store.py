from __future__ import annotations

import json
import re
import sqlite3
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

from app.config import REPO_ROOT, settings
from app.roleplay.image_models import CharacterImageRecord
from app.roleplay.image_store import slugify_character_name
from app.roleplay.schemas import (
    Character,
    CharacterCreate,
    CharacterPatch,
    Memory,
    MemoryCreate,
    MemoryPatch,
    Message,
    RoleplayImage,
    SceneState,
    Session,
    SessionCreate,
    SessionDetail,
    SessionPatch,
)


SCHEMA_PATH = REPO_ROOT / "DB" / "schemas" / "roleplay.sql"
_CHARACTER_SELECT = """
SELECT c.*,
       (
           SELECT ci.id
           FROM character_images AS ci
           WHERE ci.character_id = c.id
             AND ci.image_type = 'reference'
             AND ci.is_primary = 1
           ORDER BY ci.created_at, ci.id
           LIMIT 1
       ) AS primary_image_id,
       (
           SELECT COUNT(*)
           FROM character_images AS ci
           WHERE ci.character_id = c.id
             AND ci.image_type = 'reference'
       ) AS reference_image_count
FROM roleplay_characters AS c
"""


class RoleplayStoreError(RuntimeError):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


class RoleplayNotFoundError(RoleplayStoreError):
    pass


class RoleplayConflictError(RoleplayStoreError):
    pass


class RoleplayBusyError(RoleplayStoreError):
    pass


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _new_id() -> str:
    return str(uuid.uuid4())


def _json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def _parse_json(value: str, fallback: Any) -> Any:
    try:
        parsed = json.loads(value)
    except (TypeError, ValueError):
        return fallback
    return parsed


def normalize_memory_content(value: str) -> str:
    return re.sub(r"\s+", " ", value).strip().casefold()


class RoleplayStore:
    """Persistencia SQLite exclusiva del dominio RolChat."""

    def __init__(self, db_path: str | Path | None = None, *, initialize: bool = True) -> None:
        configured_path = Path(db_path or settings.roleplay_db_path)
        self.db_path = configured_path if configured_path.is_absolute() else REPO_ROOT / configured_path
        if initialize:
            self.initialize()

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.db_path, timeout=10)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        return connection

    @contextmanager
    def _transaction(self) -> Iterator[sqlite3.Connection]:
        connection = self._connect()
        try:
            connection.execute("BEGIN IMMEDIATE")
            yield connection
            connection.commit()
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()

    def initialize(self) -> None:
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        schema = SCHEMA_PATH.read_text(encoding="utf-8")
        with self._connect() as connection:
            connection.executescript(schema)
            self._apply_schema_migrations(connection)
            connection.execute(
                """
                UPDATE roleplay_sessions
                SET is_generating = 0, updated_at = ?
                WHERE is_generating = 1
                """,
                (_now(),),
            )
            connection.execute(
                """
                UPDATE roleplay_images
                SET status = 'failed',
                    error_code = 'image_interrupted',
                    error_message = 'La generación se interrumpió al reiniciar el backend',
                    updated_at = ?
                WHERE status IN ('queued', 'generating')
                """,
                (_now(),),
            )
            connection.execute(
                """
                UPDATE roleplay_messages
                SET status = 'failed',
                    metadata_json = '{"error_code":"generation_interrupted"}',
                    updated_at = ?
                WHERE status = 'generating'
                """,
                (_now(),),
            )

    @staticmethod
    def _has_column(connection: sqlite3.Connection, table: str, column: str) -> bool:
        rows = connection.execute(f"PRAGMA table_info({table})").fetchall()
        return any(row["name"] == column for row in rows)

    def _apply_schema_migrations(self, connection: sqlite3.Connection) -> None:
        migrations = (
            ("roleplay_characters", "image_folder", "TEXT"),
            (
                "roleplay_sessions",
                "active_reference_image_id",
                "INTEGER REFERENCES character_images(id) ON DELETE SET NULL",
            ),
            (
                "roleplay_images",
                "reference_image_id",
                "INTEGER REFERENCES character_images(id) ON DELETE SET NULL",
            ),
            (
                "roleplay_images",
                "character_image_id",
                "INTEGER REFERENCES character_images(id) ON DELETE SET NULL",
            ),
        )
        for table, column, declaration in migrations:
            if not self._has_column(connection, table, column):
                connection.execute(f"ALTER TABLE {table} ADD COLUMN {column} {declaration}")

        used_folders: set[str] = set()
        character_rows = connection.execute(
            "SELECT id, name, image_folder FROM roleplay_characters ORDER BY created_at, id"
        ).fetchall()
        for row in character_rows:
            existing = str(row["image_folder"] or "").strip()
            if existing and existing not in used_folders:
                used_folders.add(existing)
                continue
            try:
                base = slugify_character_name(row["name"])
            except ValueError:
                base = f"character-{str(row['id'])[:8].casefold()}"
            candidate = base
            suffix = 2
            while candidate in used_folders:
                candidate = f"{base}-{suffix}"
                suffix += 1
            connection.execute(
                "UPDATE roleplay_characters SET image_folder = ? WHERE id = ?",
                (candidate, row["id"]),
            )
            used_folders.add(candidate)

    @staticmethod
    def _character(row: sqlite3.Row) -> Character:
        keys = set(row.keys())
        primary_image_id = row["primary_image_id"] if "primary_image_id" in keys else None
        return Character(
            id=row["id"],
            name=row["name"],
            tagline=row["tagline"],
            personality=row["personality"],
            speech_style=row["speech_style"],
            behavior_rules=_parse_json(row["behavior_rules_json"], []),
            scenario=row["scenario"],
            greeting=row["greeting"],
            visual_identity=row["visual_identity"],
            default_clothing=row["default_clothing"],
            image_style=row["image_style"],
            negative_prompt=row["negative_prompt"],
            avatar_path=row["avatar_path"],
            default_seed=row["default_seed"],
            image_folder=row["image_folder"],
            primary_image=(
                {
                    "id": primary_image_id,
                    "url": f"/api/roleplay/images/{row['id']}/{primary_image_id}",
                }
                if primary_image_id is not None
                else None
            ),
            reference_image_count=(
                row["reference_image_count"] if "reference_image_count" in keys else 0
            ),
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )

    @staticmethod
    def _session(row: sqlite3.Row) -> Session:
        return Session(
            id=row["id"],
            character_id=row["character_id"],
            title=row["title"],
            summary=row["summary"],
            scene_state=SceneState.model_validate(_parse_json(row["scene_state_json"], {})),
            turn_count=row["turn_count"],
            auto_image_enabled=bool(row["auto_image_enabled"]),
            image_frequency=row["image_frequency"],
            active_reference_image_id=row["active_reference_image_id"],
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )

    @staticmethod
    def _message(row: sqlite3.Row) -> Message:
        return Message(
            id=row["id"],
            session_id=row["session_id"],
            role=row["role"],
            content=row["content"],
            ordinal=row["ordinal"],
            status=row["status"],
            metadata=_parse_json(row["metadata_json"], {}),
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )

    @staticmethod
    def _memory(row: sqlite3.Row) -> Memory:
        return Memory(
            id=row["id"],
            session_id=row["session_id"],
            character_id=row["character_id"],
            type=row["type"],
            content=row["content"],
            importance=row["importance"],
            confidence=row["confidence"],
            source_message_ids=_parse_json(row["source_message_ids_json"], []),
            pinned=bool(row["pinned"]),
            active=bool(row["active"]),
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )

    @staticmethod
    def _image(row: sqlite3.Row) -> RoleplayImage:
        return RoleplayImage(
            id=row["id"],
            session_id=row["session_id"],
            source_message_id=row["source_message_id"],
            job_id=row["job_id"],
            prompt=row["prompt"],
            negative_prompt=row["negative_prompt"],
            workflow=row["workflow"],
            model=row["model"],
            seed=row["seed"],
            width=row["width"],
            height=row["height"],
            steps=row["steps"],
            output_filename=row["output_filename"],
            reference_image_id=row["reference_image_id"],
            character_image_id=row["character_image_id"],
            status=row["status"],
            error_code=row["error_code"],
            error_message=row["error_message"],
            automatic=bool(row["automatic"]),
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )

    @staticmethod
    def _character_image(row: sqlite3.Row) -> CharacterImageRecord:
        return CharacterImageRecord(
            id=row["id"],
            character_id=row["character_id"],
            filename=row["filename"],
            relative_path=row["relative_path"],
            image_type=row["image_type"],
            is_primary=bool(row["is_primary"]),
            mime_type=row["mime_type"],
            width=row["width"],
            height=row["height"],
            file_size=row["file_size"],
            sha256=row["sha256"],
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )

    def create_character(self, request: CharacterCreate) -> Character:
        character_id = _new_id()
        timestamp = _now()
        values = request.model_dump()
        try:
            image_folder = slugify_character_name(values["name"])
        except ValueError as exc:
            raise RoleplayStoreError(
                str(exc),
                "El nombre del personaje no puede convertirse en una carpeta segura",
            ) from exc
        with self._transaction() as connection:
            duplicate = connection.execute(
                "SELECT 1 FROM roleplay_characters WHERE name = ? COLLATE NOCASE LIMIT 1",
                (values["name"],),
            ).fetchone()
            if duplicate is not None:
                raise RoleplayConflictError(
                    "character_name_already_exists",
                    "Ya existe un personaje con ese nombre",
                )
            folder_conflict = connection.execute(
                "SELECT 1 FROM roleplay_characters WHERE image_folder = ? LIMIT 1",
                (image_folder,),
            ).fetchone()
            if folder_conflict is not None:
                raise RoleplayConflictError(
                    "character_image_folder_conflict",
                    "Otro personaje utiliza la misma carpeta de imágenes",
                )
            connection.execute(
                """
                INSERT INTO roleplay_characters (
                    id, name, image_folder, tagline, personality, speech_style, behavior_rules_json,
                    scenario, greeting, visual_identity, default_clothing, image_style,
                    negative_prompt, avatar_path, default_seed, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    character_id,
                    values["name"],
                    image_folder,
                    values["tagline"],
                    values["personality"],
                    values["speech_style"],
                    _json(values["behavior_rules"]),
                    values["scenario"],
                    values["greeting"],
                    values["visual_identity"],
                    values["default_clothing"],
                    values["image_style"],
                    values["negative_prompt"],
                    values["avatar_path"],
                    values["default_seed"],
                    timestamp,
                    timestamp,
                ),
            )
        return self.get_character(character_id)

    def list_characters(self) -> list[Character]:
        with self._connect() as connection:
            rows = connection.execute(
                _CHARACTER_SELECT + " ORDER BY c.name COLLATE NOCASE, c.id"
            ).fetchall()
        return [self._character(row) for row in rows]

    def get_character(self, character_id: str) -> Character:
        with self._connect() as connection:
            row = connection.execute(
                _CHARACTER_SELECT + " WHERE c.id = ?",
                (str(character_id),),
            ).fetchone()
        if row is None:
            raise RoleplayNotFoundError("character_not_found", "Personaje no encontrado")
        return self._character(row)

    def update_character(self, character_id: str, request: CharacterPatch) -> Character:
        changes = request.model_dump(exclude_unset=True)
        if not changes:
            return self.get_character(character_id)
        columns: dict[str, Any] = dict(changes)
        if "behavior_rules" in columns:
            columns["behavior_rules_json"] = _json(columns.pop("behavior_rules"))
        columns["updated_at"] = _now()
        assignments = ", ".join(f"{column} = ?" for column in columns)
        with self._transaction() as connection:
            if "name" in columns:
                duplicate = connection.execute(
                    """
                    SELECT 1 FROM roleplay_characters
                    WHERE name = ? COLLATE NOCASE AND id != ?
                    LIMIT 1
                    """,
                    (columns["name"], str(character_id)),
                ).fetchone()
                if duplicate is not None:
                    raise RoleplayConflictError(
                        "character_name_already_exists",
                        "Ya existe un personaje con ese nombre",
                    )
            cursor = connection.execute(
                f"UPDATE roleplay_characters SET {assignments} WHERE id = ?",
                (*columns.values(), str(character_id)),
            )
            if cursor.rowcount != 1:
                raise RoleplayNotFoundError("character_not_found", "Personaje no encontrado")
        return self.get_character(character_id)

    def delete_character(self, character_id: str) -> None:
        with self._transaction() as connection:
            cursor = connection.execute(
                "DELETE FROM roleplay_characters WHERE id = ?",
                (str(character_id),),
            )
            if cursor.rowcount != 1:
                raise RoleplayNotFoundError("character_not_found", "Personaje no encontrado")

    def list_character_image_records(
        self,
        character_id: str,
        *,
        image_type: str | None = None,
    ) -> list[CharacterImageRecord]:
        self.get_character(character_id)
        query = "SELECT * FROM character_images WHERE character_id = ?"
        parameters: list[Any] = [str(character_id)]
        if image_type is not None:
            query += " AND image_type = ?"
            parameters.append(image_type)
        query += " ORDER BY CASE image_type WHEN 'reference' THEN 0 WHEN 'generated' THEN 1 ELSE 2 END, created_at, id"
        with self._connect() as connection:
            rows = connection.execute(query, parameters).fetchall()
        return [self._character_image(row) for row in rows]

    def get_character_image_record(
        self,
        image_id: int,
        *,
        character_id: str | None = None,
    ) -> CharacterImageRecord:
        query = "SELECT * FROM character_images WHERE id = ?"
        parameters: list[Any] = [image_id]
        if character_id is not None:
            query += " AND character_id = ?"
            parameters.append(str(character_id))
        with self._connect() as connection:
            row = connection.execute(query, parameters).fetchone()
        if row is None:
            raise RoleplayNotFoundError(
                "character_image_not_found",
                "Imagen del personaje no encontrada",
            )
        return self._character_image(row)

    def find_character_image_by_sha256(
        self,
        character_id: str,
        sha256: str,
    ) -> CharacterImageRecord | None:
        with self._connect() as connection:
            row = connection.execute(
                "SELECT * FROM character_images WHERE character_id = ? AND sha256 = ?",
                (str(character_id), sha256),
            ).fetchone()
        return self._character_image(row) if row is not None else None

    def create_character_image_record(
        self,
        *,
        character_id: str,
        filename: str,
        relative_path: str,
        image_type: str,
        is_primary: bool,
        mime_type: str,
        width: int,
        height: int,
        file_size: int,
        sha256: str,
    ) -> CharacterImageRecord:
        timestamp = _now()
        try:
            with self._transaction() as connection:
                character = connection.execute(
                    "SELECT 1 FROM roleplay_characters WHERE id = ?",
                    (str(character_id),),
                ).fetchone()
                if character is None:
                    raise RoleplayNotFoundError(
                        "character_not_found",
                        "Personaje no encontrado",
                    )
                if is_primary and image_type != "reference":
                    raise RoleplayStoreError(
                        "primary_image_must_be_reference",
                        "Solo una imagen de referencia puede ser principal",
                    )
                if is_primary:
                    connection.execute(
                        "UPDATE character_images SET is_primary = 0, updated_at = ? WHERE character_id = ?",
                        (timestamp, str(character_id)),
                    )
                cursor = connection.execute(
                    """
                    INSERT INTO character_images (
                        character_id, filename, relative_path, image_type, is_primary,
                        mime_type, width, height, file_size, sha256, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        str(character_id),
                        filename,
                        relative_path,
                        image_type,
                        int(is_primary),
                        mime_type,
                        width,
                        height,
                        file_size,
                        sha256,
                        timestamp,
                        timestamp,
                    ),
                )
                image_id = int(cursor.lastrowid)
        except sqlite3.IntegrityError as exc:
            message = str(exc).casefold()
            code = "image_already_exists" if "sha256" in message else "image_filename_conflict"
            raise RoleplayConflictError(
                code,
                "La imagen ya está registrada para este personaje",
            ) from exc
        return self.get_character_image_record(image_id, character_id=character_id)

    def update_character_image_metadata(
        self,
        image_id: int,
        *,
        mime_type: str,
        width: int,
        height: int,
        file_size: int,
        sha256: str,
    ) -> CharacterImageRecord:
        try:
            with self._transaction() as connection:
                cursor = connection.execute(
                    """
                    UPDATE character_images
                    SET mime_type = ?, width = ?, height = ?, file_size = ?, sha256 = ?, updated_at = ?
                    WHERE id = ?
                    """,
                    (mime_type, width, height, file_size, sha256, _now(), image_id),
                )
                if cursor.rowcount != 1:
                    raise RoleplayNotFoundError(
                        "character_image_not_found",
                        "Imagen del personaje no encontrada",
                    )
        except sqlite3.IntegrityError as exc:
            raise RoleplayConflictError(
                "image_already_exists",
                "La imagen ya está registrada para este personaje",
            ) from exc
        return self.get_character_image_record(image_id)

    def set_primary_character_image(
        self,
        character_id: str,
        image_id: int,
    ) -> CharacterImageRecord:
        timestamp = _now()
        with self._transaction() as connection:
            target = connection.execute(
                """
                SELECT id FROM character_images
                WHERE id = ? AND character_id = ? AND image_type = 'reference'
                """,
                (image_id, str(character_id)),
            ).fetchone()
            if target is None:
                raise RoleplayNotFoundError(
                    "reference_image_not_found",
                    "La imagen de referencia no pertenece al personaje",
                )
            connection.execute(
                "UPDATE character_images SET is_primary = 0, updated_at = ? WHERE character_id = ?",
                (timestamp, str(character_id)),
            )
            connection.execute(
                "UPDATE character_images SET is_primary = 1, updated_at = ? WHERE id = ?",
                (timestamp, image_id),
            )
        return self.get_character_image_record(image_id, character_id=character_id)

    def set_character_image_type(
        self,
        character_id: str,
        image_id: int,
        image_type: str,
    ) -> CharacterImageRecord:
        if image_type not in {"reference", "generated"}:
            raise RoleplayStoreError(
                "image_type_not_supported",
                "El tipo de imagen no está soportado",
            )
        with self._transaction() as connection:
            previous = connection.execute(
                "SELECT image_type, is_primary FROM character_images WHERE id = ? AND character_id = ?",
                (image_id, str(character_id)),
            ).fetchone()
            if previous is None:
                raise RoleplayNotFoundError(
                    "character_image_not_found",
                    "Imagen del personaje no encontrada",
                )
            cursor = connection.execute(
                """
                UPDATE character_images
                SET image_type = ?, is_primary = 0, updated_at = ?
                WHERE id = ? AND character_id = ?
                """,
                (image_type, _now(), image_id, str(character_id)),
            )
            if cursor.rowcount != 1:
                raise RoleplayNotFoundError(
                    "character_image_not_found",
                    "Imagen del personaje no encontrada",
                )
            if bool(previous["is_primary"]) and image_type != "reference":
                replacement = connection.execute(
                    """
                    SELECT id FROM character_images
                    WHERE character_id = ? AND image_type = 'reference' AND id != ?
                    ORDER BY created_at, id
                    LIMIT 1
                    """,
                    (str(character_id), image_id),
                ).fetchone()
                if replacement is not None:
                    connection.execute(
                        "UPDATE character_images SET is_primary = 1, updated_at = ? WHERE id = ?",
                        (_now(), replacement["id"]),
                    )
        return self.get_character_image_record(image_id, character_id=character_id)

    def delete_character_image_record(
        self,
        character_id: str,
        image_id: int,
    ) -> CharacterImageRecord:
        with self._transaction() as connection:
            row = connection.execute(
                "SELECT * FROM character_images WHERE id = ? AND character_id = ?",
                (image_id, str(character_id)),
            ).fetchone()
            if row is None:
                raise RoleplayNotFoundError(
                    "character_image_not_found",
                    "Imagen del personaje no encontrada",
                )
            deleted = self._character_image(row)
            connection.execute("DELETE FROM character_images WHERE id = ?", (image_id,))
            if deleted.is_primary:
                replacement = connection.execute(
                    """
                    SELECT id FROM character_images
                    WHERE character_id = ? AND image_type = 'reference'
                    ORDER BY created_at, id
                    LIMIT 1
                    """,
                    (str(character_id),),
                ).fetchone()
                if replacement is not None:
                    connection.execute(
                        "UPDATE character_images SET is_primary = 1, updated_at = ? WHERE id = ?",
                        (_now(), replacement["id"]),
                    )
        return deleted

    def resolve_reference_image_record(
        self,
        character_id: str,
        *,
        session_id: str | None = None,
        requested_image_id: int | None = None,
    ) -> CharacterImageRecord | None:
        with self._connect() as connection:
            if requested_image_id is not None:
                row = connection.execute(
                    """
                    SELECT * FROM character_images
                    WHERE id = ? AND character_id = ? AND image_type = 'reference'
                    """,
                    (requested_image_id, str(character_id)),
                ).fetchone()
                if row is None:
                    raise RoleplayNotFoundError(
                        "reference_image_not_found",
                        "La referencia solicitada no pertenece al personaje",
                    )
                return self._character_image(row)

            if session_id is not None:
                row = connection.execute(
                    """
                    SELECT ci.*
                    FROM roleplay_sessions AS s
                    JOIN character_images AS ci ON ci.id = s.active_reference_image_id
                    WHERE s.id = ? AND s.character_id = ?
                      AND ci.character_id = s.character_id
                      AND ci.image_type = 'reference'
                    """,
                    (str(session_id), str(character_id)),
                ).fetchone()
                if row is not None:
                    return self._character_image(row)

            row = connection.execute(
                """
                SELECT * FROM character_images
                WHERE character_id = ? AND image_type = 'reference'
                ORDER BY is_primary DESC, created_at, id
                LIMIT 1
                """,
                (str(character_id),),
            ).fetchone()
        return self._character_image(row) if row is not None else None

    def create_session(
        self,
        request: SessionCreate,
        *,
        default_auto_image: bool,
        default_frequency: str,
    ) -> Session:
        session_id = _new_id()
        timestamp = _now()
        scene = SceneState()
        auto_image = default_auto_image if request.auto_image_enabled is None else request.auto_image_enabled
        frequency = request.image_frequency or default_frequency
        with self._transaction() as connection:
            character_row = connection.execute(
                "SELECT * FROM roleplay_characters WHERE id = ?",
                (str(request.character_id),),
            ).fetchone()
            if character_row is None:
                raise RoleplayNotFoundError("character_not_found", "Personaje no encontrado")
            connection.execute(
                """
                INSERT INTO roleplay_sessions (
                    id, character_id, title, scene_state_json, auto_image_enabled,
                    image_frequency, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    session_id,
                    str(request.character_id),
                    request.title,
                    _json(scene.model_dump(mode="json")),
                    int(auto_image),
                    frequency,
                    timestamp,
                    timestamp,
                ),
            )
            greeting = character_row["greeting"].strip()
            if greeting:
                connection.execute(
                    """
                    INSERT INTO roleplay_messages (
                        id, session_id, role, content, ordinal, status, metadata_json,
                        created_at, updated_at
                    ) VALUES (?, ?, 'assistant', ?, 1, 'completed', ?, ?, ?)
                    """,
                    (_new_id(), session_id, greeting, _json({"greeting": True}), timestamp, timestamp),
                )
        return self.get_session(session_id)

    def list_sessions(self, character_id: str | None = None) -> list[Session]:
        query = "SELECT * FROM roleplay_sessions"
        parameters: tuple[Any, ...] = ()
        if character_id is not None:
            query += " WHERE character_id = ?"
            parameters = (str(character_id),)
        query += " ORDER BY updated_at DESC, id"
        with self._connect() as connection:
            rows = connection.execute(query, parameters).fetchall()
        return [self._session(row) for row in rows]

    def get_session(self, session_id: str) -> Session:
        with self._connect() as connection:
            row = connection.execute(
                "SELECT * FROM roleplay_sessions WHERE id = ?",
                (str(session_id),),
            ).fetchone()
        if row is None:
            raise RoleplayNotFoundError("session_not_found", "Sesión no encontrada")
        return self._session(row)

    def get_session_detail(self, session_id: str) -> SessionDetail:
        session = self.get_session(session_id)
        return SessionDetail(
            **session.model_dump(),
            character=self.get_character(str(session.character_id)),
            messages=self.list_messages(session_id),
            memories=self.list_memories(session_id, include_inactive=True),
            images=self.list_images(session_id),
        )

    def update_session(self, session_id: str, request: SessionPatch) -> Session:
        changes = request.model_dump(exclude_unset=True)
        if not changes:
            return self.get_session(session_id)
        columns: dict[str, Any] = dict(changes)
        if "scene_state" in columns:
            scene = columns.pop("scene_state")
            columns["scene_state_json"] = _json(SceneState.model_validate(scene).model_dump(mode="json"))
        if "auto_image_enabled" in columns:
            columns["auto_image_enabled"] = int(columns["auto_image_enabled"])
        columns["updated_at"] = _now()
        assignments = ", ".join(f"{column} = ?" for column in columns)
        with self._transaction() as connection:
            session_row = connection.execute(
                "SELECT character_id FROM roleplay_sessions WHERE id = ?",
                (str(session_id),),
            ).fetchone()
            if session_row is None:
                raise RoleplayNotFoundError("session_not_found", "Sesión no encontrada")
            if columns.get("active_reference_image_id") is not None:
                reference = connection.execute(
                    """
                    SELECT 1 FROM character_images
                    WHERE id = ? AND character_id = ? AND image_type = 'reference'
                    """,
                    (columns["active_reference_image_id"], session_row["character_id"]),
                ).fetchone()
                if reference is None:
                    raise RoleplayNotFoundError(
                        "reference_image_not_found",
                        "La referencia seleccionada no pertenece al personaje de la sesión",
                    )
            cursor = connection.execute(
                f"UPDATE roleplay_sessions SET {assignments} WHERE id = ?",
                (*columns.values(), str(session_id)),
            )
            if cursor.rowcount != 1:
                raise RoleplayNotFoundError("session_not_found", "Sesión no encontrada")
        return self.get_session(session_id)

    def delete_session(self, session_id: str) -> None:
        with self._transaction() as connection:
            cursor = connection.execute(
                "DELETE FROM roleplay_sessions WHERE id = ?",
                (str(session_id),),
            )
            if cursor.rowcount != 1:
                raise RoleplayNotFoundError("session_not_found", "Sesión no encontrada")

    def list_messages(self, session_id: str, *, before_ordinal: int | None = None) -> list[Message]:
        query = "SELECT * FROM roleplay_messages WHERE session_id = ?"
        parameters: list[Any] = [str(session_id)]
        if before_ordinal is not None:
            query += " AND ordinal < ?"
            parameters.append(before_ordinal)
        query += " ORDER BY ordinal, id"
        with self._connect() as connection:
            rows = connection.execute(query, parameters).fetchall()
        return [self._message(row) for row in rows]

    def get_message(self, message_id: str) -> Message:
        with self._connect() as connection:
            row = connection.execute(
                "SELECT * FROM roleplay_messages WHERE id = ?",
                (str(message_id),),
            ).fetchone()
        if row is None:
            raise RoleplayNotFoundError("message_not_found", "Mensaje no encontrado")
        return self._message(row)

    def begin_turn(self, session_id: str, content: str) -> tuple[int, Message, Message]:
        timestamp = _now()
        user_message_id = _new_id()
        assistant_message_id = _new_id()
        with self._transaction() as connection:
            session_row = connection.execute(
                "SELECT is_generating, generation_token FROM roleplay_sessions WHERE id = ?",
                (str(session_id),),
            ).fetchone()
            if session_row is None:
                raise RoleplayNotFoundError("session_not_found", "Sesión no encontrada")
            if session_row["is_generating"]:
                raise RoleplayBusyError(
                    "session_generation_in_progress",
                    "La sesión ya está generando una respuesta",
                )
            token = session_row["generation_token"] + 1
            next_ordinal = connection.execute(
                "SELECT COALESCE(MAX(ordinal), 0) + 1 FROM roleplay_messages WHERE session_id = ?",
                (str(session_id),),
            ).fetchone()[0]
            connection.execute(
                """
                UPDATE roleplay_sessions
                SET is_generating = 1, generation_token = ?, updated_at = ?
                WHERE id = ?
                """,
                (token, timestamp, str(session_id)),
            )
            connection.execute(
                """
                INSERT INTO roleplay_messages (
                    id, session_id, role, content, ordinal, status, metadata_json,
                    created_at, updated_at
                ) VALUES (?, ?, 'user', ?, ?, 'completed', '{}', ?, ?)
                """,
                (user_message_id, str(session_id), content, next_ordinal, timestamp, timestamp),
            )
            connection.execute(
                """
                INSERT INTO roleplay_messages (
                    id, session_id, role, content, ordinal, status, metadata_json,
                    created_at, updated_at
                ) VALUES (?, ?, 'assistant', '', ?, 'generating', '{}', ?, ?)
                """,
                (assistant_message_id, str(session_id), next_ordinal + 1, timestamp, timestamp),
            )
        return token, self.get_message(user_message_id), self.get_message(assistant_message_id)

    def complete_turn(
        self,
        session_id: str,
        *,
        generation_token: int,
        assistant_message_id: str,
        content: str,
        metadata: dict[str, Any],
    ) -> tuple[Message, Session]:
        timestamp = _now()
        with self._transaction() as connection:
            session_row = connection.execute(
                "SELECT generation_token, is_generating FROM roleplay_sessions WHERE id = ?",
                (str(session_id),),
            ).fetchone()
            if (
                session_row is None
                or session_row["generation_token"] != generation_token
                or not session_row["is_generating"]
            ):
                raise RoleplayConflictError(
                    "generation_obsolete",
                    "El resultado pertenece a una generación obsoleta",
                )
            connection.execute(
                """
                UPDATE roleplay_messages
                SET content = ?, status = 'completed', metadata_json = ?, updated_at = ?
                WHERE id = ? AND session_id = ?
                """,
                (content, _json(metadata), timestamp, str(assistant_message_id), str(session_id)),
            )
            connection.execute(
                """
                UPDATE roleplay_sessions
                SET turn_count = turn_count + 1, is_generating = 0, updated_at = ?
                WHERE id = ?
                """,
                (timestamp, str(session_id)),
            )
        return self.get_message(assistant_message_id), self.get_session(session_id)

    def fail_turn(
        self,
        session_id: str,
        *,
        generation_token: int,
        assistant_message_id: str,
        error_code: str,
    ) -> None:
        timestamp = _now()
        with self._transaction() as connection:
            connection.execute(
                """
                UPDATE roleplay_messages
                SET status = 'failed', metadata_json = ?, updated_at = ?
                WHERE id = ? AND session_id = ? AND status = 'generating'
                """,
                (_json({"error_code": error_code}), timestamp, str(assistant_message_id), str(session_id)),
            )
            connection.execute(
                """
                UPDATE roleplay_sessions
                SET is_generating = 0, updated_at = ?
                WHERE id = ? AND generation_token = ?
                """,
                (timestamp, str(session_id), generation_token),
            )

    def begin_regeneration(self, message_id: str) -> tuple[int, Message, Message]:
        timestamp = _now()
        with self._transaction() as connection:
            target = connection.execute(
                "SELECT * FROM roleplay_messages WHERE id = ?",
                (str(message_id),),
            ).fetchone()
            if target is None:
                raise RoleplayNotFoundError("message_not_found", "Mensaje no encontrado")
            if target["role"] != "assistant" or target["status"] != "completed":
                raise RoleplayConflictError(
                    "message_not_regenerable",
                    "Solo puede regenerarse una respuesta completada",
                )
            later = connection.execute(
                """
                SELECT 1 FROM roleplay_messages
                WHERE session_id = ? AND role = 'assistant' AND ordinal > ? AND status = 'completed'
                LIMIT 1
                """,
                (target["session_id"], target["ordinal"]),
            ).fetchone()
            if later is not None:
                raise RoleplayConflictError(
                    "message_not_latest",
                    "Solo puede regenerarse la última respuesta del personaje",
                )
            source = connection.execute(
                """
                SELECT * FROM roleplay_messages
                WHERE session_id = ? AND role = 'user' AND ordinal < ?
                ORDER BY ordinal DESC LIMIT 1
                """,
                (target["session_id"], target["ordinal"]),
            ).fetchone()
            if source is None:
                raise RoleplayConflictError(
                    "message_source_missing",
                    "La respuesta no tiene un mensaje de usuario asociado",
                )
            session_row = connection.execute(
                "SELECT is_generating, generation_token FROM roleplay_sessions WHERE id = ?",
                (target["session_id"],),
            ).fetchone()
            if session_row["is_generating"]:
                raise RoleplayBusyError(
                    "session_generation_in_progress",
                    "La sesión ya está generando una respuesta",
                )
            token = session_row["generation_token"] + 1
            connection.execute(
                """
                UPDATE roleplay_sessions
                SET is_generating = 1, generation_token = ?, updated_at = ?
                WHERE id = ?
                """,
                (token, timestamp, target["session_id"]),
            )
            connection.execute(
                "UPDATE roleplay_messages SET status = 'generating', updated_at = ? WHERE id = ?",
                (timestamp, str(message_id)),
            )
        return token, self._message(source), self._message(target)

    def complete_regeneration(
        self,
        *,
        generation_token: int,
        assistant_message_id: str,
        content: str,
        metadata: dict[str, Any],
    ) -> Message:
        target = self.get_message(assistant_message_id)
        timestamp = _now()
        with self._transaction() as connection:
            cursor = connection.execute(
                """
                UPDATE roleplay_sessions
                SET is_generating = 0, updated_at = ?
                WHERE id = ? AND generation_token = ? AND is_generating = 1
                """,
                (timestamp, str(target.session_id), generation_token),
            )
            if cursor.rowcount != 1:
                raise RoleplayConflictError(
                    "generation_obsolete",
                    "El resultado pertenece a una generación obsoleta",
                )
            target_row = connection.execute(
                "SELECT metadata_json FROM roleplay_messages WHERE id = ?",
                (str(assistant_message_id),),
            ).fetchone()
            previous_metadata = _parse_json(target_row["metadata_json"], {})
            previous_scene = previous_metadata.get("analysis_previous_scene")
            applied_scene = previous_metadata.get("analysis_applied_scene")
            if isinstance(previous_scene, dict) and isinstance(applied_scene, dict):
                session_row = connection.execute(
                    "SELECT scene_state_json FROM roleplay_sessions WHERE id = ?",
                    (str(target.session_id),),
                ).fetchone()
                current_scene = _parse_json(session_row["scene_state_json"], {})
                if current_scene == applied_scene:
                    connection.execute(
                        "UPDATE roleplay_sessions SET scene_state_json = ?, updated_at = ? WHERE id = ?",
                        (_json(previous_scene), timestamp, str(target.session_id)),
                    )
            memory_ids = previous_metadata.get("analysis_memory_ids")
            if isinstance(memory_ids, list):
                valid_ids = [item for item in memory_ids if isinstance(item, str)]
                if valid_ids:
                    placeholders = ",".join("?" for _ in valid_ids)
                    connection.execute(
                        f"DELETE FROM roleplay_memories WHERE id IN ({placeholders}) AND session_id = ?",
                        (*valid_ids, str(target.session_id)),
                    )
            connection.execute(
                """
                UPDATE roleplay_images
                SET status = 'cancelled', error_code = 'image_obsolete_after_regeneration',
                    error_message = 'La respuesta asociada fue regenerada', updated_at = ?
                WHERE source_message_id = ? AND status != 'cancelled'
                """,
                (timestamp, str(assistant_message_id)),
            )
            connection.execute(
                """
                UPDATE roleplay_messages
                SET content = ?, status = 'completed', metadata_json = ?, updated_at = ?
                WHERE id = ?
                """,
                (content, _json(metadata), timestamp, str(assistant_message_id)),
            )
        return self.get_message(assistant_message_id)

    def record_analysis_effects(
        self,
        message_id: str,
        *,
        previous_scene: SceneState,
        applied_scene: SceneState,
        memory_ids: list[str],
    ) -> Message:
        timestamp = _now()
        with self._transaction() as connection:
            row = connection.execute(
                "SELECT metadata_json FROM roleplay_messages WHERE id = ? AND status = 'completed'",
                (str(message_id),),
            ).fetchone()
            if row is None:
                raise RoleplayNotFoundError("message_not_found", "Mensaje completado no encontrado")
            metadata = _parse_json(row["metadata_json"], {})
            metadata.update(
                {
                    "analysis_previous_scene": previous_scene.model_dump(mode="json"),
                    "analysis_applied_scene": applied_scene.model_dump(mode="json"),
                    "analysis_memory_ids": memory_ids,
                }
            )
            connection.execute(
                "UPDATE roleplay_messages SET metadata_json = ?, updated_at = ? WHERE id = ?",
                (_json(metadata), timestamp, str(message_id)),
            )
        return self.get_message(message_id)

    def fail_regeneration(
        self,
        *,
        generation_token: int,
        assistant_message_id: str,
        previous_content: str,
        error_code: str,
    ) -> None:
        target = self.get_message(assistant_message_id)
        timestamp = _now()
        with self._transaction() as connection:
            connection.execute(
                """
                UPDATE roleplay_messages
                SET content = ?, status = 'completed', metadata_json = ?, updated_at = ?
                WHERE id = ?
                """,
                (
                    previous_content,
                    _json({"regeneration_error_code": error_code}),
                    timestamp,
                    str(assistant_message_id),
                ),
            )
            connection.execute(
                """
                UPDATE roleplay_sessions
                SET is_generating = 0, updated_at = ?
                WHERE id = ? AND generation_token = ?
                """,
                (timestamp, str(target.session_id), generation_token),
            )

    def apply_analysis(
        self,
        session_id: str,
        *,
        scene_state: SceneState,
        memories: list[MemoryCreate],
    ) -> list[Memory]:
        timestamp = _now()
        inserted_ids: list[str] = []
        with self._transaction() as connection:
            session_row = connection.execute(
                "SELECT character_id FROM roleplay_sessions WHERE id = ?",
                (str(session_id),),
            ).fetchone()
            if session_row is None:
                raise RoleplayNotFoundError("session_not_found", "Sesión no encontrada")
            connection.execute(
                "UPDATE roleplay_sessions SET scene_state_json = ?, updated_at = ? WHERE id = ?",
                (_json(scene_state.model_dump(mode="json")), timestamp, str(session_id)),
            )
            for memory in memories:
                memory_id = _new_id()
                try:
                    connection.execute(
                        """
                        INSERT INTO roleplay_memories (
                            id, session_id, character_id, type, content, normalized_content,
                            importance, confidence, source_message_ids_json, pinned, active,
                            created_at, updated_at
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 0, 1, ?, ?)
                        """,
                        (
                            memory_id,
                            str(session_id),
                            session_row["character_id"],
                            memory.type,
                            memory.content,
                            normalize_memory_content(memory.content),
                            memory.importance,
                            memory.confidence,
                            _json([str(item) for item in memory.source_message_ids]),
                            timestamp,
                            timestamp,
                        ),
                    )
                except sqlite3.IntegrityError:
                    continue
                inserted_ids.append(memory_id)
        return [self.get_memory(memory_id) for memory_id in inserted_ids]

    def create_memory(
        self,
        session_id: str,
        request: MemoryCreate,
        *,
        character_id: str | None = None,
    ) -> Memory:
        memory_id = _new_id()
        timestamp = _now()
        normalized_content = normalize_memory_content(request.content)
        with self._transaction() as connection:
            session_row = connection.execute(
                "SELECT character_id FROM roleplay_sessions WHERE id = ?",
                (str(session_id),),
            ).fetchone()
            if session_row is None:
                raise RoleplayNotFoundError("session_not_found", "Sesión no encontrada")
            resolved_character_id = character_id or session_row["character_id"]
            try:
                connection.execute(
                    """
                    INSERT INTO roleplay_memories (
                        id, session_id, character_id, type, content, normalized_content,
                        importance, confidence, source_message_ids_json, pinned, active,
                        created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?, ?)
                    """,
                    (
                        memory_id,
                        str(session_id),
                        str(resolved_character_id) if resolved_character_id else None,
                        request.type,
                        request.content,
                        normalized_content,
                        request.importance,
                        request.confidence,
                        _json([str(item) for item in request.source_message_ids]),
                        int(request.pinned),
                        timestamp,
                        timestamp,
                    ),
                )
            except sqlite3.IntegrityError as exc:
                if "roleplay_memories" in str(exc):
                    raise RoleplayConflictError(
                        "memory_duplicate",
                        "Ya existe una memoria activa equivalente",
                    ) from exc
                raise
        return self.get_memory(memory_id)

    def list_memories(self, session_id: str, *, include_inactive: bool = False) -> list[Memory]:
        query = "SELECT * FROM roleplay_memories WHERE session_id = ?"
        if not include_inactive:
            query += " AND active = 1"
        query += " ORDER BY pinned DESC, importance DESC, updated_at DESC, id"
        with self._connect() as connection:
            rows = connection.execute(query, (str(session_id),)).fetchall()
        return [self._memory(row) for row in rows]

    def get_memory(self, memory_id: str) -> Memory:
        with self._connect() as connection:
            row = connection.execute(
                "SELECT * FROM roleplay_memories WHERE id = ?",
                (str(memory_id),),
            ).fetchone()
        if row is None:
            raise RoleplayNotFoundError("memory_not_found", "Memoria no encontrada")
        return self._memory(row)

    def update_memory(self, memory_id: str, request: MemoryPatch) -> Memory:
        changes = request.model_dump(exclude_unset=True)
        if not changes:
            return self.get_memory(memory_id)
        columns: dict[str, Any] = dict(changes)
        if "content" in columns:
            columns["normalized_content"] = normalize_memory_content(columns["content"])
        if "source_message_ids" in columns:
            columns["source_message_ids_json"] = _json(
                [str(item) for item in columns.pop("source_message_ids")]
            )
        for boolean_column in ("pinned", "active"):
            if boolean_column in columns:
                columns[boolean_column] = int(columns[boolean_column])
        columns["updated_at"] = _now()
        assignments = ", ".join(f"{column} = ?" for column in columns)
        try:
            with self._transaction() as connection:
                cursor = connection.execute(
                    f"UPDATE roleplay_memories SET {assignments} WHERE id = ?",
                    (*columns.values(), str(memory_id)),
                )
                if cursor.rowcount != 1:
                    raise RoleplayNotFoundError("memory_not_found", "Memoria no encontrada")
        except sqlite3.IntegrityError as exc:
            raise RoleplayConflictError(
                "memory_duplicate",
                "Ya existe una memoria activa equivalente",
            ) from exc
        return self.get_memory(memory_id)

    def delete_memory(self, memory_id: str) -> None:
        with self._transaction() as connection:
            cursor = connection.execute(
                "DELETE FROM roleplay_memories WHERE id = ?",
                (str(memory_id),),
            )
            if cursor.rowcount != 1:
                raise RoleplayNotFoundError("memory_not_found", "Memoria no encontrada")

    def list_images(self, session_id: str) -> list[RoleplayImage]:
        with self._connect() as connection:
            rows = connection.execute(
                "SELECT * FROM roleplay_images WHERE session_id = ? ORDER BY created_at, id",
                (str(session_id),),
            ).fetchall()
        return [self._image(row) for row in rows]

    def get_image(self, image_id: str) -> RoleplayImage:
        with self._connect() as connection:
            row = connection.execute(
                "SELECT * FROM roleplay_images WHERE id = ?",
                (str(image_id),),
            ).fetchone()
        if row is None:
            raise RoleplayNotFoundError("image_not_found", "Imagen no encontrada")
        return self._image(row)

    def image_policy_state(self, session_id: str) -> tuple[int | None, bool]:
        with self._connect() as connection:
            session_row = connection.execute(
                "SELECT last_auto_image_turn FROM roleplay_sessions WHERE id = ?",
                (str(session_id),),
            ).fetchone()
            if session_row is None:
                raise RoleplayNotFoundError("session_not_found", "Sesión no encontrada")
            pending = connection.execute(
                """
                SELECT 1 FROM roleplay_images
                WHERE session_id = ? AND automatic = 1 AND status IN ('queued', 'generating')
                LIMIT 1
                """,
                (str(session_id),),
            ).fetchone()
        return session_row["last_auto_image_turn"], pending is not None

    def create_image(
        self,
        *,
        session_id: str,
        source_message_id: str,
        prompt: str,
        negative_prompt: str,
        workflow: str,
        model: str,
        seed: int,
        width: int,
        height: int,
        steps: int,
        automatic: bool,
        reference_image_id: int | None = None,
    ) -> RoleplayImage:
        image_id = _new_id()
        timestamp = _now()
        with self._transaction() as connection:
            message_row = connection.execute(
                "SELECT session_id FROM roleplay_messages WHERE id = ?",
                (str(source_message_id),),
            ).fetchone()
            if message_row is None or message_row["session_id"] != str(session_id):
                raise RoleplayNotFoundError("message_not_found", "Mensaje no encontrado en la sesión")
            if reference_image_id is not None:
                reference_row = connection.execute(
                    """
                    SELECT 1
                    FROM roleplay_sessions AS s
                    JOIN character_images AS ci ON ci.character_id = s.character_id
                    WHERE s.id = ? AND ci.id = ? AND ci.image_type = 'reference'
                    """,
                    (str(session_id), reference_image_id),
                ).fetchone()
                if reference_row is None:
                    raise RoleplayNotFoundError(
                        "reference_image_not_found",
                        "La referencia seleccionada no pertenece al personaje de la sesión",
                    )
            if automatic:
                pending = connection.execute(
                    """
                    SELECT 1 FROM roleplay_images
                    WHERE session_id = ? AND automatic = 1 AND status IN ('queued', 'generating')
                    LIMIT 1
                    """,
                    (str(session_id),),
                ).fetchone()
                if pending is not None:
                    raise RoleplayBusyError(
                        "automatic_image_in_progress",
                        "La sesión ya tiene una imagen automática pendiente",
                    )
            connection.execute(
                """
                INSERT INTO roleplay_images (
                    id, session_id, source_message_id, prompt, negative_prompt,
                    workflow, model, seed, width, height, steps, reference_image_id,
                    status, automatic,
                    created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'queued', ?, ?, ?)
                """,
                (
                    image_id,
                    str(session_id),
                    str(source_message_id),
                    prompt,
                    negative_prompt,
                    workflow,
                    model,
                    seed,
                    width,
                    height,
                    steps,
                    reference_image_id,
                    int(automatic),
                    timestamp,
                    timestamp,
                ),
            )
            if automatic:
                connection.execute(
                    """
                    UPDATE roleplay_sessions
                    SET last_auto_image_turn = turn_count, updated_at = ?
                    WHERE id = ?
                    """,
                    (timestamp, str(session_id)),
                )
        return self.get_image(image_id)

    def start_image(self, image_id: str) -> RoleplayImage:
        with self._transaction() as connection:
            cursor = connection.execute(
                """
                UPDATE roleplay_images
                SET status = 'generating', error_code = NULL, error_message = NULL, updated_at = ?
                WHERE id = ? AND status = 'queued'
                """,
                (_now(), str(image_id)),
            )
            if cursor.rowcount != 1:
                existing = connection.execute(
                    "SELECT status FROM roleplay_images WHERE id = ?",
                    (str(image_id),),
                ).fetchone()
                if existing is None:
                    raise RoleplayNotFoundError("image_not_found", "Imagen no encontrada")
                raise RoleplayConflictError(
                    "image_not_queued",
                    f"La imagen no puede iniciarse desde el estado {existing['status']}",
                )
        return self.get_image(image_id)

    def complete_image(
        self,
        image_id: str,
        *,
        job_id: str,
        output_filename: str,
        character_image_id: int | None = None,
    ) -> RoleplayImage:
        with self._transaction() as connection:
            cursor = connection.execute(
                """
                UPDATE roleplay_images
                SET status = 'completed', job_id = ?, output_filename = ?,
                    character_image_id = ?, updated_at = ?
                WHERE id = ? AND status = 'generating'
                """,
                (job_id, output_filename, character_image_id, _now(), str(image_id)),
            )
            if cursor.rowcount != 1:
                raise RoleplayConflictError("image_result_obsolete", "El resultado de imagen es obsoleto")
        return self.get_image(image_id)

    def fail_image(self, image_id: str, *, error_code: str, error_message: str) -> RoleplayImage:
        with self._transaction() as connection:
            cursor = connection.execute(
                """
                UPDATE roleplay_images
                SET status = 'failed', error_code = ?, error_message = ?, updated_at = ?
                WHERE id = ? AND status IN ('queued', 'generating')
                """,
                (error_code, error_message, _now(), str(image_id)),
            )
            if cursor.rowcount != 1:
                raise RoleplayConflictError("image_result_obsolete", "El resultado de imagen es obsoleto")
        return self.get_image(image_id)

    def retry_image(self, image_id: str) -> RoleplayImage:
        with self._transaction() as connection:
            cursor = connection.execute(
                """
                UPDATE roleplay_images
                SET status = 'queued', job_id = NULL, output_filename = NULL,
                    error_code = NULL, error_message = NULL, updated_at = ?
                WHERE id = ? AND status = 'failed'
                """,
                (_now(), str(image_id)),
            )
            if cursor.rowcount != 1:
                existing = connection.execute(
                    "SELECT status FROM roleplay_images WHERE id = ?",
                    (str(image_id),),
                ).fetchone()
                if existing is None:
                    raise RoleplayNotFoundError("image_not_found", "Imagen no encontrada")
                raise RoleplayConflictError(
                    "image_not_retryable",
                    "Solo puede reintentarse una imagen fallida",
                )
        return self.get_image(image_id)
