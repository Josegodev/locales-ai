import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from fastapi.testclient import TestClient
from fastapi import HTTPException

from app.main import app
from app.roleplay.schemas import CharacterCreate, SessionCreate
from app.roleplay.router import get_roleplay_store
from app.roleplay.router import get_roleplay_service
from app.roleplay.service import RoleplayService
from app.roleplay.store import RoleplayStore


class RoleplayApiTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.store = RoleplayStore(Path(self.temporary_directory.name) / "roleplay.sqlite")
        app.dependency_overrides[get_roleplay_store] = lambda: self.store
        self.client = TestClient(app)
        self.auth_patch = patch("app.auth.settings.chat_auth_mode", "local_open")
        self.auth_patch.start()

    def tearDown(self) -> None:
        self.auth_patch.stop()
        app.dependency_overrides.clear()
        self.temporary_directory.cleanup()

    def test_create_character_session_and_read_namespaced_detail(self):
        character_response = self.client.post(
            "/api/roleplay/characters",
            json={"name": "Ada", "greeting": "Hola"},
        )
        self.assertEqual(character_response.status_code, 201)
        character = character_response.json()

        session_response = self.client.post(
            "/api/roleplay/sessions",
            json={"character_id": character["id"], "title": "Primera escena"},
        )
        self.assertEqual(session_response.status_code, 201)

        detail_response = self.client.get(
            f"/api/roleplay/sessions/{session_response.json()['id']}"
        )
        self.assertEqual(detail_response.status_code, 200)
        self.assertEqual(detail_response.json()["character"]["name"], "Ada")
        self.assertEqual(detail_response.json()["messages"][0]["content"], "Hola")

    def test_unknown_character_field_is_rejected(self):
        response = self.client.post(
            "/api/roleplay/characters",
            json={"name": "Ada", "unexpected": "value"},
        )

        self.assertEqual(response.status_code, 422)

    def test_patch_rejects_null_for_required_fields(self):
        character = self.store.create_character(CharacterCreate(name="Ada"))
        session = self.store.create_session(
            SessionCreate(character_id=character.id),
            default_auto_image=True,
            default_frequency="medium",
        )

        character_response = self.client.patch(
            f"/api/roleplay/characters/{character.id}",
            json={"name": None},
        )
        session_response = self.client.patch(
            f"/api/roleplay/sessions/{session.id}",
            json={"title": None},
        )

        self.assertEqual(character_response.status_code, 422)
        self.assertEqual(session_response.status_code, 422)

    def test_chat_stream_endpoint_returns_complete_sse_and_persists_messages(self):
        character = self.store.create_character(CharacterCreate(name="Ada"))
        session = self.store.create_session(
            SessionCreate(character_id=character.id),
            default_auto_image=True,
            default_frequency="medium",
        )

        def failed_analyzer(**kwargs):
            raise RuntimeError("skip analyzer")

        service_settings = SimpleNamespace(
            effective_roleplay_model=lambda: "model:test",
            effective_roleplay_analyzer_model=lambda: "analyzer:test",
            effective_roleplay_allowed_models=lambda: ("model:test", "analyzer:test"),
            roleplay_recent_messages=16,
            roleplay_memory_limit=12,
            roleplay_summary_trigger_tokens=3000,
            roleplay_analyzer_timeout_seconds=45.0,
            ollama_timeout_seconds=45.0,
            max_tokens=512,
        )
        service = RoleplayService(
            self.store,
            stream_chat_fn=lambda *args, **kwargs: iter(["Hola", " mundo"]),
            analyzer_fn=failed_analyzer,
            settings_obj=service_settings,
        )
        app.dependency_overrides[get_roleplay_service] = lambda: service

        response = self.client.post(
            f"/api/roleplay/sessions/{session.id}/chat/stream",
            json={"message": "hola"},
        )

        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.headers["content-type"].startswith("text/event-stream"))
        self.assertIn("event: message.started", response.text)
        self.assertIn("event: message.completed", response.text)
        self.assertEqual(self.store.list_messages(str(session.id))[-1].content, "Hola mundo")

    def test_manual_image_failure_can_be_retried_without_losing_message(self):
        character = self.store.create_character(CharacterCreate(name="Ada"))
        session = self.store.create_session(
            SessionCreate(character_id=character.id),
            default_auto_image=True,
            default_frequency="medium",
        )
        token, _, assistant = self.store.begin_turn(str(session.id), "Mira la escena")
        assistant, _ = self.store.complete_turn(
            str(session.id),
            generation_token=token,
            assistant_message_id=str(assistant.id),
            content="—Es un observatorio.",
            metadata={},
        )
        attempts = 0

        def image_runner(*args, **kwargs):
            nonlocal attempts
            attempts += 1
            if attempts == 1:
                raise HTTPException(
                    status_code=503,
                    detail={"code": "image_backend_unavailable", "message": "offline"},
                )
            return SimpleNamespace(image_filename="retry.png", trace_id=kwargs["trace_id"])

        service_settings = SimpleNamespace(
            effective_roleplay_model=lambda: "model:test",
            effective_roleplay_allowed_models=lambda: ("model:test",),
            image_default_model="flux",
            image_default_width=1024,
            image_default_height=1024,
            image_default_steps=25,
        )
        service = RoleplayService(
            self.store,
            image_prompt_fn=lambda *args, **kwargs: {"answer": "Ada in an observatory"},
            image_runner=image_runner,
            settings_obj=service_settings,
            new_seed_fn=lambda: 42,
        )
        app.dependency_overrides[get_roleplay_service] = lambda: service

        created = self.client.post(f"/api/roleplay/messages/{assistant.id}/image", json={})
        image_id = created.json()["id"]
        self.assertEqual(created.status_code, 202)
        self.assertEqual(self.client.get(f"/api/roleplay/images/{image_id}").json()["status"], "failed")

        retried = self.client.post(f"/api/roleplay/images/{image_id}/retry", json={})

        self.assertEqual(retried.status_code, 202)
        completed = self.client.get(f"/api/roleplay/images/{image_id}").json()
        self.assertEqual(completed["status"], "completed")
        self.assertEqual(completed["output_filename"], "retry.png")
        self.assertEqual(self.store.get_message(str(assistant.id)).content, "—Es un observatorio.")

    def test_manual_image_endpoint_accepts_user_message_and_sends_exact_english_prompt(self):
        character = self.store.create_character(CharacterCreate(name="Ada"))
        session = self.store.create_session(
            SessionCreate(character_id=character.id),
            default_auto_image=True,
            default_frequency="medium",
        )
        _, user_message, _ = self.store.begin_turn(
            str(session.id),
            "Una estación espacial roja sobre un planeta helado.",
        )
        prompt_sources = []
        comfy_prompts = []

        def image_prompt(content, **kwargs):
            if "Compose the final English image-generation prompt" in kwargs["system_prompt"]:
                return {"answer": content}
            prompt_sources.append(json.loads(content))
            return {"answer": "A red space station above an icy planet."}

        def image_runner(request, **kwargs):
            comfy_prompts.append(request.prompt)
            return SimpleNamespace(image_filename="user-message.png", trace_id=kwargs["trace_id"])

        service_settings = SimpleNamespace(
            effective_roleplay_model=lambda: "model:test",
            effective_roleplay_allowed_models=lambda: ("model:test",),
            image_default_model="flux",
            image_default_width=1024,
            image_default_height=1024,
            image_default_steps=25,
        )
        service = RoleplayService(
            self.store,
            image_prompt_fn=image_prompt,
            image_runner=image_runner,
            settings_obj=service_settings,
            new_seed_fn=lambda: 42,
        )
        app.dependency_overrides[get_roleplay_service] = lambda: service

        created = self.client.post(f"/api/roleplay/messages/{user_message.id}/image", json={})

        self.assertEqual(created.status_code, 202)
        self.assertEqual(prompt_sources[0]["SELECTED_MESSAGE_TEXT"], user_message.content)
        self.assertEqual(prompt_sources[0]["CANONICAL_CHARACTER_IDENTITY"], "Ada")
        self.assertEqual(comfy_prompts, ["A red space station above an icy planet."])
        stored_image = self.store.get_image(created.json()["id"])
        self.assertEqual(stored_image.source_message_id, user_message.id)
        self.assertEqual(stored_image.prompt, comfy_prompts[0])


if __name__ == "__main__":
    unittest.main()
