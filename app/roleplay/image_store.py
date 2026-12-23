from __future__ import annotations

import hashlib
import io
import os
import re
import unicodedata
import uuid
from pathlib import Path

from app.roleplay.image_models import ImageFileMetadata


ALLOWED_EXTENSIONS = {".png", ".jpg", ".jpeg", ".webp"}
ALLOWED_MIME_TYPES = {"image/png", "image/jpeg", "image/webp"}
_FORMAT_MIME = {
    "PNG": "image/png",
    "JPEG": "image/jpeg",
    "WEBP": "image/webp",
}
_FORMAT_EXTENSIONS = {
    "PNG": {".png"},
    "JPEG": {".jpg", ".jpeg"},
    "WEBP": {".webp"},
}


class CharacterImageFileError(RuntimeError):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


def slugify_character_name(name: str) -> str:
    if not isinstance(name, str):
        raise ValueError("character_name_invalid")
    raw = name.strip()
    if not raw:
        raise ValueError("character_name_required")
    if "/" in raw or "\\" in raw or ".." in raw:
        raise ValueError("character_name_unsafe")

    normalized = unicodedata.normalize("NFKD", raw.casefold())
    without_marks = "".join(
        character for character in normalized if not unicodedata.combining(character)
    )
    slug = re.sub(r"[^\w]+", "-", without_marks, flags=re.UNICODE)
    slug = re.sub(r"[-_]+", "-", slug).strip("-")
    if not slug or slug in {".", ".."}:
        raise ValueError("character_name_cannot_form_slug")
    return slug[:120].rstrip("-")


class CharacterImageFileStore:
    def __init__(self, root: str | Path, *, max_bytes: int) -> None:
        configured = Path(root)
        self.root = configured.resolve()
        self.max_bytes = max_bytes

    @staticmethod
    def _validate_folder(image_folder: str) -> str:
        if (
            not image_folder
            or Path(image_folder).name != image_folder
            or image_folder in {".", ".."}
            or "/" in image_folder
            or "\\" in image_folder
        ):
            raise CharacterImageFileError(
                "character_image_folder_invalid",
                "La carpeta de imágenes del personaje no es válida",
            )
        return image_folder

    def resolve_safe_path(self, image_folder: str, relative_path: str = ".") -> Path:
        folder = self._validate_folder(image_folder)
        relative = Path(relative_path)
        if relative.is_absolute() or ".." in relative.parts:
            raise CharacterImageFileError(
                "character_image_path_invalid",
                "La ruta relativa de la imagen no es válida",
            )
        character_root = (self.root / folder).resolve()
        resolved = (character_root / relative).resolve()
        if not character_root.is_relative_to(self.root) or not resolved.is_relative_to(character_root):
            raise CharacterImageFileError(
                "character_image_path_invalid",
                "La ruta de imagen sale del directorio permitido",
            )
        return resolved

    def create_character_directory(self, image_folder: str) -> Path:
        directory = self.resolve_safe_path(image_folder)
        directory.mkdir(parents=True, exist_ok=True)
        generated = self.resolve_safe_path(image_folder, "generated")
        generated.mkdir(parents=True, exist_ok=True)
        return directory

    def inspect_image_bytes(
        self,
        content: bytes,
        *,
        extension: str,
        declared_mime: str | None = None,
    ) -> ImageFileMetadata:
        suffix = extension.casefold()
        if suffix not in ALLOWED_EXTENSIONS:
            raise CharacterImageFileError(
                "image_extension_not_allowed",
                "Solo se permiten imágenes PNG, JPG y WEBP",
            )
        if not content:
            raise CharacterImageFileError("image_empty", "La imagen está vacía")
        if len(content) > self.max_bytes:
            raise CharacterImageFileError(
                "image_too_large",
                f"La imagen supera el límite de {self.max_bytes // (1024 * 1024)} MB",
            )
        normalized_mime = (declared_mime or "").split(";", 1)[0].strip().casefold()
        if normalized_mime and normalized_mime not in ALLOWED_MIME_TYPES:
            raise CharacterImageFileError(
                "image_mime_not_allowed",
                "El tipo MIME de la imagen no está permitido",
            )

        try:
            from PIL import Image, UnidentifiedImageError

            with Image.open(io.BytesIO(content)) as candidate:
                detected_format = candidate.format
                candidate.verify()
            with Image.open(io.BytesIO(content)) as verified:
                width, height = verified.size
        except (OSError, UnidentifiedImageError, Image.DecompressionBombError, ValueError) as exc:
            raise CharacterImageFileError(
                "image_invalid_content",
                "El archivo no contiene una imagen válida",
            ) from exc

        if detected_format not in _FORMAT_MIME:
            raise CharacterImageFileError(
                "image_format_not_allowed",
                "El formato real de la imagen no está permitido",
            )
        detected_mime = _FORMAT_MIME[detected_format]
        if suffix not in _FORMAT_EXTENSIONS[detected_format]:
            raise CharacterImageFileError(
                "image_extension_mismatch",
                "La extensión no coincide con el contenido real de la imagen",
            )
        if normalized_mime and normalized_mime != detected_mime:
            raise CharacterImageFileError(
                "image_mime_mismatch",
                "El tipo MIME no coincide con el contenido real de la imagen",
            )
        if width < 1 or height < 1:
            raise CharacterImageFileError(
                "image_dimensions_invalid",
                "Las dimensiones de la imagen no son válidas",
            )
        return ImageFileMetadata(
            mime_type=detected_mime,
            width=width,
            height=height,
            file_size=len(content),
            sha256=hashlib.sha256(content).hexdigest(),
            extension=suffix,
        )

    def inspect_image_file(self, path: Path) -> ImageFileMetadata:
        try:
            content = path.read_bytes()
        except OSError as exc:
            raise CharacterImageFileError(
                "image_read_failed",
                f"No se pudo leer la imagen {path.name}",
            ) from exc
        return self.inspect_image_bytes(content, extension=path.suffix)

    def write_image(self, image_folder: str, relative_path: str, content: bytes) -> Path:
        target = self.resolve_safe_path(image_folder, relative_path)
        target.parent.mkdir(parents=True, exist_ok=True)
        temporary = target.with_name(f".{target.name}.{uuid.uuid4().hex}.tmp")
        try:
            temporary.write_bytes(content)
            os.replace(temporary, target)
        except OSError as exc:
            raise CharacterImageFileError(
                "image_write_failed",
                "No se pudo guardar la imagen en el almacenamiento persistente",
            ) from exc
        finally:
            temporary.unlink(missing_ok=True)
        return target

    def delete_image(self, image_folder: str, relative_path: str) -> bool:
        target = self.resolve_safe_path(image_folder, relative_path)
        try:
            target.unlink(missing_ok=True)
        except OSError as exc:
            raise CharacterImageFileError(
                "image_delete_failed",
                "No se pudo eliminar el fichero de imagen",
            ) from exc
        return not target.exists()

    def scan_reference_images(self, image_folder: str) -> list[Path]:
        directory = self.create_character_directory(image_folder)
        return sorted(
            (
                path
                for path in directory.iterdir()
                if path.is_file()
                and not path.is_symlink()
                and path.resolve().is_relative_to(directory.resolve())
                and path.suffix.casefold() in ALLOWED_EXTENSIONS
            ),
            key=lambda path: (path.name.casefold(), path.name),
        )

    def next_reference_filename(
        self,
        image_folder: str,
        extension: str,
        *,
        reserved_filenames: set[str] | None = None,
    ) -> str:
        directory = self.create_character_directory(image_folder)
        occupied = {path.name.casefold() for path in directory.iterdir() if path.is_file()}
        occupied.update(name.casefold() for name in (reserved_filenames or set()))
        occupied_indexes = {
            int(match.group(1))
            for name in occupied
            if (match := re.fullmatch(r"reference_(\d+)\.(?:png|jpe?g|webp)", name))
        }
        index = 1
        while True:
            candidate = f"reference_{index:03d}{extension.casefold()}"
            if index not in occupied_indexes and candidate.casefold() not in occupied:
                return candidate
            index += 1

    def list_character_folders(self) -> list[str]:
        self.root.mkdir(parents=True, exist_ok=True)
        return sorted(
            (path.name for path in self.root.iterdir() if path.is_dir()),
            key=lambda value: (value.casefold(), value),
        )


__all__ = [
    "ALLOWED_EXTENSIONS",
    "ALLOWED_MIME_TYPES",
    "CharacterImageFileError",
    "CharacterImageFileStore",
    "slugify_character_name",
]
