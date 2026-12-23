import io
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from fastapi.testclient import TestClient
from PIL import Image

from app.main import app
from app.roleplay.image_service import CharacterImageService
from app.roleplay.image_store import CharacterImageFileError, CharacterImageFileStore, slugify_character_name
from app.roleplay.router import get_character_image_service, get_roleplay_service, get_roleplay_store
from app.roleplay.schemas import CharacterCreate, RoleplayImageRequest, SessionCreate, SessionPatch
from app.roleplay.service import RoleplayService
from app.roleplay.store import RoleplayConflictError, RoleplayNotFoundError, RoleplayStore


def png_bytes(color: str = "red") -> bytes:
    output = io.BytesIO()
    Image.new("RGB", (8, 6), color=color).save(output, format="PNG")
    return output.getvalue()


def webp_bytes(color: str = "blue") -> bytes:
    output = io.BytesIO()
    Image.new("RGB", (8, 6), color=color).save(output, format="WEBP", lossless=True)
    return output.getvalue()


class CharacterImageServiceTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary_directory = tempfile.TemporaryDirectory()
        root = Path(self.temporary_directory.name)
        self.store = RoleplayStore(root / "roleplay.sqlite")
        self.file_store = CharacterImageFileStore(root / "images", max_bytes=1024 * 1024)
        self.service = CharacterImageService(
            self.store,
            file_store=self.file_store,
            now_fn=lambda: datetime(2026, 9, 11, 18, 58, 12, tzinfo=timezone.utc),
            token_fn=lambda: "f32a91",
        )
        self.character = self.store.create_character(CharacterCreate(name="María López"))
        self.service.ensure_character_directory(str(self.character.id))

    def tearDown(self) -> None:
        self.temporary_directory.cleanup()

    def test_slug_is_unicode_normalized_and_rejects_traversal(self):
        self.assertEqual(slugify_character_name("  Luna Dark "), "luna-dark")
        self.assertEqual(slugify_character_name("María López"), "maria-lopez")
        with self.assertRaisesRegex(ValueError, "character_name_unsafe"):
            slugify_character_name("../../etc")

    def test_character_directory_and_generated_subdirectory_are_created(self):
        directory = self.file_store.root / "maria-lopez"

        self.assertEqual(self.character.image_folder, "maria-lopez")
        self.assertTrue(directory.is_dir())
        self.assertTrue((directory / "generated").is_dir())

    def test_upload_renames_validates_deduplicates_and_switches_primary(self):
        first = self.service.add_reference_image(
            str(self.character.id),
            content=png_bytes("red"),
            original_filename="mi foto.png",
            declared_mime="image/png",
            is_primary=False,
        )
        second = self.service.add_reference_image(
            str(self.character.id),
            content=webp_bytes("blue"),
            original_filename="otra.webp",
            declared_mime="image/webp",
            is_primary=False,
        )

        self.assertEqual(first.filename, "reference_001.png")
        self.assertTrue(first.is_primary)
        self.assertEqual(second.filename, "reference_002.webp")
        self.assertFalse(second.is_primary)
        self.assertEqual((first.width, first.height), (8, 6))
        self.assertTrue((self.file_store.root / "maria-lopez" / first.filename).is_file())

        selected = self.service.set_primary_image(str(self.character.id), second.id)
        references = self.service.list_character_images(str(self.character.id))
        self.assertTrue(selected.is_primary)
        self.assertEqual([item.id for item in references if item.is_primary], [second.id])

        with self.assertRaises(RoleplayConflictError) as context:
            self.service.add_reference_image(
                str(self.character.id),
                content=png_bytes("red"),
                original_filename="duplicada.png",
                declared_mime="image/png",
                is_primary=False,
            )
        self.assertEqual(context.exception.code, "image_already_exists")

    def test_sync_adds_manual_file_and_removes_missing_record(self):
        uploaded = self.service.add_reference_image(
            str(self.character.id),
            content=png_bytes("red"),
            original_filename="original.png",
            declared_mime="image/png",
            is_primary=True,
        )
        directory = self.file_store.root / self.character.image_folder
        (directory / uploaded.filename).unlink()
        (directory / "foto_nueva.png").write_bytes(png_bytes("green"))

        result = self.service.sync_character_images(str(self.character.id))
        images = self.service.list_character_images(str(self.character.id))

        self.assertEqual(result.model_dump(), {"added": 1, "removed": 1, "unchanged": 0})
        self.assertEqual([item.filename for item in images], ["foto_nueva.png"])
        self.assertTrue(images[0].is_primary)

    def test_safe_resolution_rejects_paths_outside_character_root(self):
        with self.assertRaises(CharacterImageFileError) as context:
            self.file_store.resolve_safe_path(self.character.image_folder, "../../secret.png")
        self.assertEqual(context.exception.code, "character_image_path_invalid")

    def test_deleting_primary_promotes_oldest_remaining_reference(self):
        first = self.service.add_reference_image(
            str(self.character.id),
            content=png_bytes("red"),
            original_filename="first.png",
            declared_mime="image/png",
            is_primary=True,
        )
        second = self.service.add_reference_image(
            str(self.character.id),
            content=png_bytes("blue"),
            original_filename="second.png",
            declared_mime="image/png",
            is_primary=False,
        )

        self.service.delete_character_image(str(self.character.id), first.id)

        remaining = self.service.list_character_images(str(self.character.id))
        self.assertEqual([item.id for item in remaining], [second.id])
        self.assertTrue(remaining[0].is_primary)

    def test_session_selection_and_requested_reference_must_belong_to_character(self):
        first = self.service.add_reference_image(
            str(self.character.id),
            content=png_bytes("red"),
            original_filename="first.png",
            declared_mime="image/png",
            is_primary=True,
        )
        second = self.service.add_reference_image(
            str(self.character.id),
            content=png_bytes("blue"),
            original_filename="second.png",
            declared_mime="image/png",
            is_primary=False,
        )
        session = self.store.create_session(
            SessionCreate(character_id=self.character.id),
            default_auto_image=True,
            default_frequency="medium",
        )
        updated = self.store.update_session(
            str(session.id),
            SessionPatch(active_reference_image_id=second.id),
        )

        selected = self.service.resolve_reference_image(
            str(self.character.id),
            session_id=str(session.id),
        )
        self.assertEqual(updated.active_reference_image_id, second.id)
        self.assertEqual(selected.id, second.id)
        self.assertNotEqual(selected.id, first.id)

        other = self.store.create_character(CharacterCreate(name="Alice"))
        with self.assertRaises(RoleplayNotFoundError):
            self.service.resolve_reference_image(
                str(other.id),
                requested_image_id=first.id,
            )

    def test_generation_uses_selected_reference_and_persists_output(self):
        reference = self.service.add_reference_image(
            str(self.character.id),
            content=png_bytes("red"),
            original_filename="first.png",
            declared_mime="image/png",
            is_primary=True,
        )
        session = self.store.create_session(
            SessionCreate(character_id=self.character.id),
            default_auto_image=True,
            default_frequency="medium",
        )
        token, _, assistant = self.store.begin_turn(str(session.id), "Una escena")
        assistant, _ = self.store.complete_turn(
            str(session.id),
            generation_token=token,
            assistant_message_id=str(assistant.id),
            content="La escena terminada",
            metadata={},
        )
        runner_calls = []

        def image_runner(request, **kwargs):
            runner_calls.append((request, kwargs))
            return SimpleNamespace(image_filename="comfy-output.png", trace_id=kwargs["trace_id"])

        service_settings = SimpleNamespace(
            effective_roleplay_model=lambda: "model:test",
            effective_roleplay_allowed_models=lambda: ("model:test",),
            image_default_model="flux",
            image_default_width=1024,
            image_default_height=1024,
            image_default_steps=25,
        )
        roleplay = RoleplayService(
            self.store,
            image_runner=image_runner,
            image_output_loader=lambda *args, **kwargs: {
                "content": png_bytes("purple"),
                "media_type": "image/png",
            },
            character_image_service=self.service,
            settings_obj=service_settings,
            new_seed_fn=lambda: 42,
        )
        image = roleplay.prepare_manual_image(
            str(assistant.id),
            RoleplayImageRequest(prompt_en="A finished scene", reference_image_id=reference.id),
        )
        completed = roleplay.process_image(str(image.id))

        self.assertEqual(image.reference_image_id, reference.id)
        self.assertEqual(
            runner_calls[0][1]["reference_image_path"],
            self.file_store.root / self.character.image_folder / reference.filename,
        )
        self.assertIsNotNone(completed.character_image_id)
        generated = self.store.get_character_image_record(completed.character_image_id)
        self.assertEqual(generated.relative_path, "generated/20260911_185812_f32a91.png")
        self.assertTrue(
            (self.file_store.root / self.character.image_folder / generated.relative_path).is_file()
        )


class CharacterImageApiTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary_directory = tempfile.TemporaryDirectory()
        root = Path(self.temporary_directory.name)
        self.store = RoleplayStore(root / "roleplay.sqlite")
        self.image_service = CharacterImageService(
            self.store,
            file_store=CharacterImageFileStore(root / "images", max_bytes=1024 * 1024),
        )
        app.dependency_overrides[get_roleplay_store] = lambda: self.store
        app.dependency_overrides[get_character_image_service] = lambda: self.image_service
        app.dependency_overrides[get_roleplay_service] = lambda: RoleplayService(
            self.store,
            character_image_service=self.image_service,
        )
        self.auth_patch = patch("app.auth.settings.chat_auth_mode", "local_open")
        self.auth_patch.start()
        self.client = TestClient(app)

    def tearDown(self) -> None:
        self.auth_patch.stop()
        app.dependency_overrides.clear()
        self.temporary_directory.cleanup()

    def test_upload_list_serve_patch_delete_contract(self):
        character = self.client.post("/api/roleplay/characters", json={"name": "Luna"}).json()
        uploaded = self.client.post(
            f"/api/roleplay/characters/{character['id']}/images",
            files={"file": ("luna.png", png_bytes(), "image/png")},
            data={"image_type": "reference", "is_primary": "true"},
        )

        self.assertEqual(uploaded.status_code, 201)
        image = uploaded.json()
        self.assertEqual(image["filename"], "reference_001.png")
        self.assertTrue(image["is_primary"])

        refreshed_character = self.client.get(
            f"/api/roleplay/characters/{character['id']}"
        ).json()
        self.assertEqual(refreshed_character["primary_image"]["id"], image["id"])
        self.assertEqual(refreshed_character["reference_image_count"], 1)

        listed = self.client.get(f"/api/roleplay/characters/{character['id']}/images")
        served = self.client.get(image["url"])
        self.assertEqual(listed.json()["images"][0]["id"], image["id"])
        self.assertEqual(served.status_code, 200)
        self.assertEqual(served.content, png_bytes())

        deleted = self.client.delete(
            f"/api/roleplay/characters/{character['id']}/images/{image['id']}"
        )
        self.assertEqual(deleted.status_code, 200)
        self.assertEqual(deleted.json(), {"status": "deleted", "id": image["id"]})

    def test_corrupt_upload_is_rejected_without_writing_a_record(self):
        character = self.client.post("/api/roleplay/characters", json={"name": "Luna"}).json()
        response = self.client.post(
            f"/api/roleplay/characters/{character['id']}/images",
            files={"file": ("fake.png", b"not an image", "image/png")},
        )

        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()["detail"]["code"], "image_invalid_content")
        self.assertEqual(
            self.store.list_character_image_records(character["id"]),
            [],
        )


if __name__ == "__main__":
    unittest.main()
