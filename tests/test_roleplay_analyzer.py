import json
import unittest
from datetime import datetime, timezone
from uuid import uuid4

from app.roleplay.analyzer import (
    MemoryCandidate,
    ScenePatch,
    accepted_memory_candidates,
    apply_explicit_clothing_request,
    apply_scene_patch,
    explicit_clothing_request,
    run_post_turn_analyzer,
)
from app.roleplay.schemas import Memory, SceneState


class RoleplayAnalyzerTests(unittest.TestCase):
    def test_invalid_json_gets_exactly_one_repair(self):
        calls = []
        valid = {
            "scene_patch": {"location": "Biblioteca"},
            "memory_candidates": [],
            "summary_needed": False,
            "image": {
                "should_generate": False,
                "reason": "conversation only",
                "event": "none",
                "importance": 0.0,
                "prompt_en": None,
                "negative_prompt_en": None,
            },
        }

        def fake_ask(message, **kwargs):
            calls.append((message, kwargs))
            answer = "not-json" if len(calls) == 1 else json.dumps(valid)
            return {"answer": answer}

        result = run_post_turn_analyzer(
            user_message="Entramos en la biblioteca",
            assistant_message="—Ya estamos dentro.",
            previous_scene=SceneState(location="Calle"),
            model="model:test",
            source_message_ids=(str(uuid4()), str(uuid4())),
            explicit_visual_request=True,
            ask_chat_fn=fake_ask,
        )

        self.assertEqual(result.scene_patch.location, "Biblioteca")
        self.assertEqual(len(calls), 2)
        self.assertEqual(calls[0][1]["temperature"], 0.0)
        self.assertEqual(calls[0][1]["response_format"], calls[1][1]["response_format"])
        self.assertIn("image", calls[0][1]["response_format"]["properties"])
        self.assertTrue(json.loads(calls[0][0])["explicit_visual_request"])

    def test_scene_patch_does_not_erase_absent_fields(self):
        source_id = uuid4()
        result = apply_scene_patch(
            SceneState(location="Calle", weather="lluvia", mood="tensión"),
            ScenePatch(mood="calma"),
            source_message_id=source_id,
        )

        self.assertEqual(result.location, "Calle")
        self.assertEqual(result.weather, "lluvia")
        self.assertEqual(result.mood, "calma")
        self.assertEqual(result.updated_from_message_id, source_id)

    def test_scene_patch_uses_none_as_explicit_no_clothing_value(self):
        source_id = uuid4()
        result = apply_scene_patch(
            SceneState(character_clothing="abrigo rojo"),
            ScenePatch(character_clothing="sin ropa"),
            source_message_id=source_id,
        )

        self.assertEqual(result.character_clothing, "none")

    def test_scene_patch_ignores_blank_string_instead_of_erasing_state(self):
        source_id = uuid4()
        result = apply_scene_patch(
            SceneState(location="jardín", weather="lluvia"),
            ScenePatch(location="   ", weather=""),
            source_message_id=source_id,
        )

        self.assertEqual(result.location, "jardín")
        self.assertEqual(result.weather, "lluvia")

    def test_explicit_clothing_request_is_deterministic(self):
        cases = {
            'character_clothing="none"': "none",
            "quítate toda la ropa": "none",
            "muestra tu cuerpo desnudo": "none",
            "Ponte un vestido rojo y arrodíllate junto a la silla": "un vestido rojo",
            "Vístete con un uniforme de enfermera.": "un uniforme de enfermera",
            "Wear a black leather jacket and pose beside the window": "a black leather jacket",
        }

        for message, expected in cases.items():
            with self.subTest(message=message):
                self.assertEqual(explicit_clothing_request(message), expected)

    def test_pose_and_negated_removal_are_not_clothing_changes(self):
        self.assertIsNone(explicit_clothing_request("Ponte de pie junto a la ventana"))
        self.assertIsNone(explicit_clothing_request("No te quites la ropa"))

    def test_explicit_user_clothing_overrides_analyzer_value(self):
        result = apply_explicit_clothing_request(
            ScenePatch(character_clothing="abrigo azul"),
            user_message="Ponte un vestido rojo",
        )

        self.assertEqual(result.character_clothing, "un vestido rojo")

    def test_low_confidence_and_equivalent_memories_are_rejected(self):
        session_id = uuid4()
        existing = Memory(
            id=uuid4(),
            session_id=session_id,
            character_id=None,
            type="preference",
            content="Le gusta el té",
            importance=0.8,
            confidence=0.9,
            source_message_ids=[],
            pinned=False,
            active=True,
            created_at=datetime.now(timezone.utc),
            updated_at=datetime.now(timezone.utc),
        )
        accepted = accepted_memory_candidates(
            [
                MemoryCandidate(
                    type="preference",
                    content=" LE GUSTA   EL TÉ ",
                    importance=0.9,
                    confidence=0.9,
                ),
                MemoryCandidate(
                    type="event",
                    content="Se saludaron",
                    importance=0.1,
                    confidence=0.2,
                ),
                MemoryCandidate(
                    type="relationship",
                    content="Ahora confían entre sí",
                    importance=0.8,
                    confidence=0.85,
                ),
            ],
            [existing],
        )

        self.assertEqual([memory.type for memory in accepted], ["relationship"])


if __name__ == "__main__":
    unittest.main()
