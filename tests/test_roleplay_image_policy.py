import json
import unittest
from datetime import datetime, timezone
from uuid import uuid4

from app.roleplay.analyzer import ImageRecommendation
from app.roleplay.image_policy import (
    build_roleplay_image_source,
    build_roleplay_message_image_source,
    build_visual_prompt,
    decide_image,
)
from app.roleplay.schemas import Character, SceneState


def recommendation(**changes) -> ImageRecommendation:
    values = {
        "should_generate": True,
        "reason": "location changed",
        "event": "location_change",
        "importance": 0.9,
        "prompt_en": "Ada enters a moonlit observatory",
    }
    values.update(changes)
    return ImageRecommendation(**values)


class RoleplayImagePolicyTests(unittest.TestCase):
    def test_roleplay_image_source_contains_full_completed_text_and_persistent_state(self):
        now = datetime.now(timezone.utc)
        actor = Character(
            id=uuid4(),
            name="Ada",
            visual_identity="woman with silver hair",
            created_at=now,
            updated_at=now,
        )

        source = build_roleplay_image_source(
            character=actor,
            scene=SceneState(
                location="library",
                character_clothing="red dress",
                current_action="kneeling beside a chair",
            ),
            user_message="Ponte un vestido rojo y arrodíllate junto a la silla",
            assistant_message="Se arrodilla junto a la silla con el vestido rojo.",
        )

        self.assertIn('"character_clothing": "red dress"', source)
        self.assertIn('"current_action": "kneeling beside a chair"', source)
        self.assertIn("Se arrodilla junto a la silla con el vestido rojo.", source)

    def test_manual_message_source_keeps_identity_and_exact_selected_text(self):
        now = datetime.now(timezone.utc)
        actor = Character(
            id=uuid4(),
            name="Ada",
            visual_identity="mujer adulta con pelo plateado y ojos verdes",
            image_style="realismo cinematográfico",
            created_at=now,
            updated_at=now,
        )

        source = build_roleplay_message_image_source(
            character=actor,
            message_role="user",
            message_text="Camino bajo la lluvia con una capa roja.",
        )

        payload = json.loads(source)
        self.assertEqual(
            payload["CANONICAL_CHARACTER_IDENTITY"],
            actor.visual_identity,
        )
        self.assertEqual(
            payload["SELECTED_MESSAGE_TEXT"],
            "Camino bajo la lluvia con una capa roja.",
        )
        self.assertEqual(payload["SELECTED_MESSAGE_ROLE"], "user")
        self.assertEqual(payload["VISUAL_STYLE"], actor.image_style)

    def test_medium_frequency_respects_cooldown(self):
        decision = decide_image(
            recommendation(),
            explicit_request=False,
            auto_image_enabled=True,
            frequency="medium",
            current_turn=4,
            last_auto_image_turn=2,
            automatic_image_pending=False,
            configured_cooldown=3,
        )

        self.assertFalse(decision.should_generate)
        self.assertEqual(decision.reason, "image_cooldown_active")

    def test_explicit_request_ignores_disabled_auto_images_and_cooldown(self):
        decision = decide_image(
            recommendation(should_generate=False),
            explicit_request=True,
            auto_image_enabled=False,
            frequency="low",
            current_turn=2,
            last_auto_image_turn=2,
            automatic_image_pending=True,
            configured_cooldown=10,
        )

        self.assertTrue(decision.should_generate)
        self.assertFalse(decision.automatic)

    def test_low_frequency_rejects_minor_emotional_moment(self):
        decision = decide_image(
            recommendation(event="emotional_moment", importance=0.7),
            explicit_request=False,
            auto_image_enabled=True,
            frequency="low",
            current_turn=10,
            last_auto_image_turn=None,
            automatic_image_pending=False,
            configured_cooldown=3,
        )

        self.assertFalse(decision.should_generate)
        self.assertEqual(decision.reason, "low_frequency_threshold")

    def test_visual_prompt_always_contains_canonical_identity(self):
        now = datetime.now(timezone.utc)
        actor = Character(
            id=uuid4(),
            name="Ada",
            visual_identity="woman with short silver hair and green eyes",
            default_clothing="blue lab coat",
            image_style="cinematic realism",
            created_at=now,
            updated_at=now,
        )

        prompt = build_visual_prompt(
            character=actor,
            scene=SceneState(
                location="observatory",
                time_of_day="night",
                weather="clear sky",
                lighting="moonlight",
                character_appearance="wet hair",
                character_clothing="red evening dress",
                current_action="kneeling beside the telescope, looking upward",
                user_visible_description="standing by the open dome",
                important_objects=["brass telescope", "star chart"],
            ),
            prompt_en="cinematic full-body composition",
        )

        self.assertIn("woman with short silver hair and green eyes", prompt)
        self.assertIn("Current clothing (exact): red evening dress", prompt)
        self.assertIn("Current pose or action (exact): kneeling beside the telescope", prompt)
        self.assertIn("Current location (exact): observatory", prompt)
        self.assertIn("Current weather: clear sky", prompt)
        self.assertIn("Current visible appearance (exact): wet hair", prompt)
        self.assertIn("User visible appearance (exact): standing by the open dome", prompt)
        self.assertIn("Required objects: brass telescope; star chart", prompt)
        self.assertLess(prompt.index("Current clothing"), prompt.index("Requested composition"))
        self.assertTrue(prompt.endswith("stated above."))

    def test_visual_prompt_preserves_explicit_none_clothing(self):
        now = datetime.now(timezone.utc)
        actor = Character(
            id=uuid4(),
            name="Ada",
            default_clothing="blue lab coat",
            created_at=now,
            updated_at=now,
        )

        prompt = build_visual_prompt(
            character=actor,
            scene=SceneState(character_clothing="none"),
            prompt_en="standing in a neutral pose",
        )

        self.assertIn("Current clothing (exact): none (no clothing)", prompt)
        self.assertNotIn("blue lab coat", prompt)


if __name__ == "__main__":
    unittest.main()
