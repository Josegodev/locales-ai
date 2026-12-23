import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

from fastapi import HTTPException

from app.llm_errors import LLMClientError
from app.roleplay.analyzer import (
    ImageRecommendation,
    MemoryCandidate,
    PostTurnAnalysis,
    ScenePatch,
)
from app.roleplay.schemas import (
    CharacterCreate,
    RoleplayChatRequest,
    RoleplayImageRequest,
    RoleplayRegenerateRequest,
    SessionCreate,
    SessionPatch,
)
from app.roleplay.service import RoleplayService
from app.roleplay.store import RoleplayBusyError, RoleplayStore, RoleplayStoreError


def settings() -> SimpleNamespace:
    return SimpleNamespace(
        effective_roleplay_model=lambda: "model:test",
        effective_roleplay_analyzer_model=lambda: "analyzer:test",
        effective_roleplay_allowed_models=lambda: ("model:test", "analyzer:test"),
        roleplay_recent_messages=16,
        roleplay_memory_limit=12,
        roleplay_summary_trigger_tokens=3000,
        roleplay_analyzer_timeout_seconds=45.0,
        ollama_timeout_seconds=45.0,
        max_tokens=512,
        roleplay_image_cooldown_turns=3,
        image_default_model="flux",
        image_default_width=1024,
        image_default_height=1024,
        image_default_steps=25,
    )


def parse_events(stream):
    events = []
    for block in stream:
        lines = block.strip().splitlines()
        event = next(line[7:] for line in lines if line.startswith("event: "))
        data = json.loads(next(line[6:] for line in lines if line.startswith("data: ")))
        events.append((event, data))
    return events


class RoleplayStreamTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.store = RoleplayStore(Path(self.temporary_directory.name) / "roleplay.sqlite")
        character = self.store.create_character(
            CharacterCreate(
                name="Ada",
                personality="Curiosa",
                scenario="Laboratorio",
                visual_identity="woman with short silver hair",
            )
        )
        self.session = self.store.create_session(
            SessionCreate(character_id=character.id),
            default_auto_image=True,
            default_frequency="medium",
        )

    def tearDown(self) -> None:
        self.temporary_directory.cleanup()

    def test_complete_stream_persists_text_scene_and_memory(self):
        def analyzer(**kwargs):
            source_ids = kwargs["source_message_ids"]
            return PostTurnAnalysis(
                scene_patch=ScenePatch(location="Biblioteca"),
                memory_candidates=[
                    MemoryCandidate(
                        type="event",
                        content="Entraron en la biblioteca",
                        importance=0.8,
                        confidence=0.9,
                        source_message_ids=list(source_ids),
                    )
                ],
                image=ImageRecommendation(
                    should_generate=False,
                    reason="conversation only",
                    event="none",
                    importance=0,
                ),
            )

        service = RoleplayService(
            self.store,
            stream_chat_fn=lambda *args, **kwargs: iter(["—Hola", "."]),
            analyzer_fn=analyzer,
            settings_obj=settings(),
        )
        prepared = service.prepare_turn(
            str(self.session.id),
            RoleplayChatRequest(message="Entramos en la biblioteca"),
        )
        events = parse_events(service.stream_prepared_turn(prepared))

        self.assertEqual(
            [event for event, _ in events],
            [
                "message.started",
                "message.delta",
                "message.delta",
                "message.completed",
                "analysis.completed",
            ],
        )
        detail = self.store.get_session_detail(str(self.session.id))
        self.assertEqual([message.role for message in detail.messages], ["user", "assistant"])
        self.assertEqual(detail.messages[-1].content, "—Hola.")
        self.assertEqual(detail.scene_state.location, "Biblioteca")
        self.assertEqual(detail.memories[0].content, "Entraron en la biblioteca")

    def test_analyzer_cannot_turn_a_recommendation_into_manual_consent(self):
        session_id = str(self.session.id)
        self.store.update_session(session_id, SessionPatch(auto_image_enabled=False))
        recommendation = ImageRecommendation(
            should_generate=True, event="explicit_request", importance=1.0,
        )
        prompt = Mock()
        runner = Mock()
        service = RoleplayService(
            self.store,
            stream_chat_fn=lambda *args, **kwargs: iter(["Hola."]),
            analyzer_fn=lambda **kwargs: PostTurnAnalysis(image=recommendation),
            image_prompt_fn=prompt,
            image_runner=runner,
            settings_obj=settings(),
        )
        prepared = service.prepare_turn(session_id, RoleplayChatRequest(message="Hola"))
        events = parse_events(service.stream_prepared_turn(prepared))
        self.assertEqual(events[-1][0], "analysis.completed")
        self.assertEqual(events[-1][1]["image_decision"]["reason"], "auto_image_disabled")
        self.assertFalse(events[-1][1]["image_decision"]["should_generate"])
        prompt.assert_not_called()
        runner.assert_not_called()

    def test_explicit_clothing_persists_when_analyzer_omits_scene_patch(self):
        def analyzer(**kwargs):
            return PostTurnAnalysis(
                scene_patch=ScenePatch(),
                image=ImageRecommendation(
                    should_generate=False,
                    reason="conversation only",
                    event="none",
                    importance=0,
                ),
            )

        service = RoleplayService(
            self.store,
            stream_chat_fn=lambda *args, **kwargs: iter(
                ["Se pone el vestido rojo y se arrodilla junto a la silla."]
            ),
            analyzer_fn=analyzer,
            settings_obj=settings(),
        )
        prepared = service.prepare_turn(
            str(self.session.id),
            RoleplayChatRequest(message="Ponte un vestido rojo y arrodíllate junto a la silla"),
        )

        list(service.stream_prepared_turn(prepared))

        detail = self.store.get_session_detail(str(self.session.id))
        self.assertEqual(detail.scene_state.character_clothing, "un vestido rojo")

    def test_disallowed_model_is_rejected_before_persisting_turn(self):
        service = RoleplayService(self.store, settings_obj=settings())

        with self.assertRaisesRegex(RoleplayStoreError, "solo permite los modelos uncensored"):
            service.prepare_turn(
                str(self.session.id),
                RoleplayChatRequest(message="Hola", model="granite4.1:8b"),
            )

        self.assertEqual(self.store.list_messages(str(self.session.id)), [])

    def test_second_generation_is_rejected_while_first_is_reserved(self):
        service = RoleplayService(
            self.store,
            stream_chat_fn=lambda *args, **kwargs: iter(["respuesta"]),
            analyzer_fn=lambda **kwargs: None,
            settings_obj=settings(),
        )
        service.prepare_turn(str(self.session.id), RoleplayChatRequest(message="uno"))

        with self.assertRaises(RoleplayBusyError) as context:
            service.prepare_turn(str(self.session.id), RoleplayChatRequest(message="dos"))

        self.assertEqual(context.exception.code, "session_generation_in_progress")

    def test_ollama_failure_keeps_user_message_and_marks_assistant_failed(self):
        def failed_stream(*args, **kwargs):
            raise LLMClientError("llm_unavailable", "offline")
            yield

        service = RoleplayService(
            self.store,
            stream_chat_fn=failed_stream,
            analyzer_fn=lambda **kwargs: None,
            settings_obj=settings(),
        )
        prepared = service.prepare_turn(
            str(self.session.id),
            RoleplayChatRequest(message="mensaje conservado"),
        )
        events = parse_events(service.stream_prepared_turn(prepared))

        messages = self.store.list_messages(str(self.session.id))
        self.assertEqual(messages[0].content, "mensaje conservado")
        self.assertEqual(messages[0].status, "completed")
        self.assertEqual(messages[1].status, "failed")
        self.assertEqual(events[-1][0], "message.failed")

    def test_analyzer_failure_does_not_lose_completed_conversation(self):
        def failed_analyzer(**kwargs):
            raise RuntimeError("invalid analyzer")

        service = RoleplayService(
            self.store,
            stream_chat_fn=lambda *args, **kwargs: iter(["respuesta"]),
            analyzer_fn=failed_analyzer,
            settings_obj=settings(),
        )
        prepared = service.prepare_turn(
            str(self.session.id),
            RoleplayChatRequest(message="hola"),
        )
        events = parse_events(service.stream_prepared_turn(prepared))

        self.assertEqual(self.store.list_messages(str(self.session.id))[-1].status, "completed")
        self.assertEqual(events[-1][0], "analysis.completed")
        self.assertEqual(events[-1][1]["status"], "skipped")

    def test_regeneration_reuses_message_id_without_incrementing_turn_count(self):
        answers = iter([iter(["primera"]), iter(["segunda"])])

        def failed_analyzer(**kwargs):
            raise RuntimeError("skip analyzer")

        service = RoleplayService(
            self.store,
            stream_chat_fn=lambda *args, **kwargs: next(answers),
            analyzer_fn=failed_analyzer,
            settings_obj=settings(),
        )
        first = service.prepare_turn(
            str(self.session.id),
            RoleplayChatRequest(message="hola"),
        )
        list(service.stream_prepared_turn(first))
        original = self.store.list_messages(str(self.session.id))[-1]

        regenerated = service.prepare_regeneration(str(original.id), RoleplayRegenerateRequest())
        list(service.stream_prepared_turn(regenerated))

        messages = self.store.list_messages(str(self.session.id))
        self.assertEqual(len(messages), 2)
        self.assertEqual(messages[-1].id, original.id)
        self.assertEqual(messages[-1].content, "segunda")
        self.assertEqual(self.store.get_session(str(self.session.id)).turn_count, 1)

    def test_automatic_image_emits_all_states_and_persists_output(self):
        image_calls = []
        prompt_calls = []

        def analyzer(**kwargs):
            return PostTurnAnalysis(
                scene_patch=ScenePatch(
                    location="observatorio iluminado por la luna",
                    character_clothing="vestido rojo de noche",
                    current_action="arrodillada junto al telescopio",
                ),
                image=ImageRecommendation(
                    should_generate=True,
                    reason="new location",
                    event="location_change",
                    importance=0.9,
                    prompt_en="wrong blue coat and standing pose",
                )
            )

        def image_prompt(instruction, **kwargs):
            prompt_calls.append((instruction, kwargs))
            if "Compose the final English image-generation prompt" in kwargs["system_prompt"]:
                return {
                    "answer": (
                        "woman with short silver hair, red evening dress, kneeling beside "
                        "a telescope in a moonlit observatory"
                    )
                }
            return {
                "answer": (
                    "mujer de pelo plateado, vestido rojo, arrodillada junto a un telescopio, "
                    "dice Mira las estrellas y piensa en su infancia"
                )
            }

        def image_runner(*args, **kwargs):
            image_calls.append((args, kwargs))
            return SimpleNamespace(
                image_filename="rolchat.png",
                trace_id=kwargs["trace_id"],
            )

        service = RoleplayService(
            self.store,
            stream_chat_fn=lambda *args, **kwargs: iter(["—Mira las estrellas."]),
            analyzer_fn=analyzer,
            image_prompt_fn=image_prompt,
            image_runner=image_runner,
            settings_obj=settings(),
            new_seed_fn=lambda: 42,
        )
        prepared = service.prepare_turn(
            str(self.session.id),
            RoleplayChatRequest(message="Entramos al observatorio"),
        )
        events = parse_events(service.stream_prepared_turn(prepared))

        event_names = [name for name, _ in events]
        self.assertEqual(event_names[-3:], ["image.queued", "image.generating", "image.completed"])
        image = self.store.list_images(str(self.session.id))[0]
        self.assertEqual(image.status, "completed")
        self.assertEqual(image.output_filename, "rolchat.png")
        self.assertIn("short silver", image.prompt)
        self.assertIn("red evening dress", image.prompt)
        self.assertIn("kneeling beside a telescope", image.prompt)
        self.assertNotIn("vestido rojo", image.prompt)
        self.assertNotIn("observatorio", image.prompt)
        self.assertNotIn("Mira las estrellas", image.prompt)
        self.assertNotIn("infancia", image.prompt)
        self.assertNotIn("wrong blue coat", image.prompt)
        self.assertEqual(len(prompt_calls), 2)
        self.assertIn("—Mira las estrellas.", prompt_calls[0][0])
        self.assertIn("Entramos al observatorio", prompt_calls[0][0])
        self.assertIn("vestido rojo de noche", prompt_calls[1][0])
        self.assertIn("observatorio iluminado por la luna", prompt_calls[1][0])
        self.assertIn("Mira las estrellas", prompt_calls[1][0])
        self.assertIn("Exclude spoken dialogue", prompt_calls[1][1]["system_prompt"])
        self.assertIn("visible body parts", prompt_calls[1][1]["system_prompt"])
        self.assertIn("explicitly established sex", prompt_calls[1][1]["system_prompt"])
        self.assertIn(
            "USER_VISUAL_REQUEST has highest priority",
            prompt_calls[0][1]["system_prompt"],
        )
        self.assertEqual(image_calls[0][0][0].prompt, image.prompt)
        self.assertNotIn("vestido rojo", image_calls[0][0][0].prompt)
        self.assertEqual(image_calls[0][1]["source"], "api")
        self.assertEqual(image_calls[0][1]["command"], "image")

    def test_manual_image_translates_only_the_selected_message(self):
        token, user_message, assistant_message = self.store.begin_turn(
            str(self.session.id),
            "Llevo una capa roja bajo la lluvia.",
        )
        assistant_message, _ = self.store.complete_turn(
            str(self.session.id),
            generation_token=token,
            assistant_message_id=str(assistant_message.id),
            content="Te observo desde el balcón iluminado por la luna.",
            metadata={},
        )
        prompt_calls = []
        translations = {
            user_message.content: "I wear a red cape in the rain.",
            assistant_message.content: "I watch you from the moonlit balcony.",
        }

        def image_prompt(content, *, model, max_tokens, system_prompt):
            prompt_calls.append(
                (
                    content,
                    {
                        "model": model,
                        "max_tokens": max_tokens,
                        "system_prompt": system_prompt,
                    },
                )
            )
            if "Compose the final English image-generation prompt" in system_prompt:
                return {"answer": content}
            selected_message = json.loads(content)["SELECTED_MESSAGE_TEXT"]
            return {"answer": translations[selected_message]}

        service = RoleplayService(
            self.store,
            image_prompt_fn=image_prompt,
            settings_obj=settings(),
            new_seed_fn=lambda: 42,
        )

        user_image = service.prepare_manual_image(
            str(user_message.id),
            RoleplayImageRequest(),
        )
        assistant_image = service.prepare_manual_image(
            str(assistant_message.id),
            RoleplayImageRequest(),
        )

        source_calls = [
            (content, kwargs)
            for content, kwargs in prompt_calls
            if "CANONICAL_CHARACTER_IDENTITY is fixed" in kwargs["system_prompt"]
        ]
        composer_calls = [
            (content, kwargs)
            for content, kwargs in prompt_calls
            if "Compose the final English image-generation prompt" in kwargs["system_prompt"]
        ]
        self.assertEqual(
            [json.loads(content)["SELECTED_MESSAGE_TEXT"] for content, _ in source_calls],
            [user_message.content, assistant_message.content],
        )
        self.assertTrue(
            all(
                json.loads(content)["CANONICAL_CHARACTER_IDENTITY"]
                == "woman with short silver hair"
                for content, _ in source_calls
            )
        )
        self.assertEqual(
            [content for content, _ in composer_calls],
            [translations[user_message.content], translations[assistant_message.content]],
        )
        self.assertEqual(user_image.prompt, translations[user_message.content])
        self.assertEqual(assistant_image.prompt, translations[assistant_message.content])
        self.assertEqual(user_image.source_message_id, user_message.id)
        self.assertEqual(assistant_image.source_message_id, assistant_message.id)
        self.assertNotIn("MANDATORY VISUAL CONTINUITY", user_image.prompt)
        self.assertTrue(
            all(
                "CANONICAL_CHARACTER_IDENTITY is fixed" in kwargs["system_prompt"]
                for _, kwargs in source_calls
            )
        )

    def test_session_reuses_first_image_seed_when_character_has_no_default(self):
        token, user_message, assistant_message = self.store.begin_turn(
            str(self.session.id),
            "Primera descripción visual.",
        )
        assistant_message, _ = self.store.complete_turn(
            str(self.session.id),
            generation_token=token,
            assistant_message_id=str(assistant_message.id),
            content="Segunda descripción visual.",
            metadata={},
        )
        generated_seeds = iter((101, 202))
        service = RoleplayService(
            self.store,
            image_prompt_fn=lambda *args, **kwargs: {"answer": "stable visual prompt"},
            settings_obj=settings(),
            new_seed_fn=lambda: next(generated_seeds),
        )

        first = service.prepare_manual_image(str(user_message.id), RoleplayImageRequest())
        second = service.prepare_manual_image(str(assistant_message.id), RoleplayImageRequest())

        self.assertEqual(first.seed, 101)
        self.assertEqual(second.seed, first.seed)

    def test_manual_english_prompt_override_is_preserved_exactly(self):
        _, user_message, _ = self.store.begin_turn(
            str(self.session.id),
            "Una estación orbital sobre Marte.",
        )

        def unexpected_adapter(*args, **kwargs):
            raise AssertionError("The English override must bypass the prompt adapter")

        service = RoleplayService(
            self.store,
            image_prompt_fn=unexpected_adapter,
            settings_obj=settings(),
            new_seed_fn=lambda: 42,
        )
        exact_prompt = "An orbital station above Mars, red planet, hard sunlight."

        image = service.prepare_manual_image(
            str(user_message.id),
            RoleplayImageRequest(prompt_en=exact_prompt),
        )

        self.assertEqual(image.prompt, exact_prompt)

    def test_comfyui_failure_keeps_completed_message_and_failed_image(self):
        def analyzer(**kwargs):
            return PostTurnAnalysis(
                image=ImageRecommendation(
                    should_generate=True,
                    reason="first scene",
                    event="first_scene",
                    importance=1.0,
                    prompt_en="Ada in a laboratory",
                )
            )

        def failed_image(*args, **kwargs):
            raise HTTPException(
                status_code=503,
                detail={"code": "image_backend_unavailable", "message": "ComfyUI offline"},
            )

        service = RoleplayService(
            self.store,
            stream_chat_fn=lambda *args, **kwargs: iter(["respuesta conservada"]),
            analyzer_fn=analyzer,
            image_prompt_fn=lambda *args, **kwargs: {"answer": "Ada in a laboratory"},
            image_runner=failed_image,
            settings_obj=settings(),
        )
        prepared = service.prepare_turn(
            str(self.session.id),
            RoleplayChatRequest(message="describe la escena"),
        )
        events = parse_events(service.stream_prepared_turn(prepared))

        self.assertEqual(self.store.list_messages(str(self.session.id))[-1].content, "respuesta conservada")
        self.assertEqual(self.store.list_images(str(self.session.id))[0].status, "failed")
        self.assertEqual(events[-1][0], "image.failed")

    def test_successful_regeneration_replaces_previous_analysis_effects(self):
        analyzer_calls = 0

        def analyzer(**kwargs):
            nonlocal analyzer_calls
            analyzer_calls += 1
            if analyzer_calls == 1:
                return PostTurnAnalysis(
                    scene_patch=ScenePatch(location="Biblioteca"),
                    memory_candidates=[
                        MemoryCandidate(
                            type="event",
                            content="Entraron en la biblioteca",
                            importance=0.8,
                            confidence=0.9,
                            source_message_ids=list(kwargs["source_message_ids"]),
                        )
                    ],
                    image=ImageRecommendation(should_generate=False, event="none", importance=0),
                )
            return PostTurnAnalysis(
                image=ImageRecommendation(should_generate=False, event="none", importance=0)
            )

        answers = iter([iter(["primera respuesta"]), iter(["respuesta regenerada"])])
        service = RoleplayService(
            self.store,
            stream_chat_fn=lambda *args, **kwargs: next(answers),
            analyzer_fn=analyzer,
            settings_obj=settings(),
        )
        first = service.prepare_turn(str(self.session.id), RoleplayChatRequest(message="vamos"))
        list(service.stream_prepared_turn(first))
        assistant = self.store.list_messages(str(self.session.id))[-1]
        self.assertEqual(self.store.get_session(str(self.session.id)).scene_state.location, "Biblioteca")
        self.assertEqual(len(self.store.list_memories(str(self.session.id))), 1)

        regenerated = service.prepare_regeneration(str(assistant.id), RoleplayRegenerateRequest())
        list(service.stream_prepared_turn(regenerated))

        self.assertEqual(self.store.get_session(str(self.session.id)).scene_state.location, "")
        self.assertEqual(self.store.list_memories(str(self.session.id)), [])

    def test_failed_regeneration_preserves_previous_response_and_analysis(self):
        def analyzer(**kwargs):
            return PostTurnAnalysis(
                scene_patch=ScenePatch(location="Biblioteca"),
                memory_candidates=[
                    MemoryCandidate(
                        type="event",
                        content="Entraron en la biblioteca",
                        importance=0.8,
                        confidence=0.9,
                        source_message_ids=list(kwargs["source_message_ids"]),
                    )
                ],
                image=ImageRecommendation(should_generate=False, event="none", importance=0),
            )

        service = RoleplayService(
            self.store,
            stream_chat_fn=lambda *args, **kwargs: iter(["respuesta original"]),
            analyzer_fn=analyzer,
            settings_obj=settings(),
        )
        first = service.prepare_turn(str(self.session.id), RoleplayChatRequest(message="vamos"))
        list(service.stream_prepared_turn(first))
        assistant = self.store.list_messages(str(self.session.id))[-1]

        def failed_stream(*args, **kwargs):
            raise LLMClientError("llm_unavailable", "offline")
            yield

        service.stream_chat_fn = failed_stream
        regenerated = service.prepare_regeneration(str(assistant.id), RoleplayRegenerateRequest())
        list(service.stream_prepared_turn(regenerated))

        restored = self.store.get_message(str(assistant.id))
        self.assertEqual(restored.content, "respuesta original")
        self.assertEqual(self.store.get_session(str(self.session.id)).scene_state.location, "Biblioteca")
        self.assertEqual(len(self.store.list_memories(str(self.session.id))), 1)


if __name__ == "__main__":
    unittest.main()
