import tempfile
import unittest
from pathlib import Path

from app.roleplay.schemas import (
    CharacterCreate,
    MemoryCreate,
    SceneState,
    SessionCreate,
    SessionPatch,
)
from app.roleplay.store import RoleplayConflictError, RoleplayStore


class RoleplayStoreTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temporary_directory.name) / "roleplay.sqlite"
        self.store = RoleplayStore(self.db_path)

    def tearDown(self) -> None:
        self.temporary_directory.cleanup()

    def test_character_session_and_greeting_survive_reload(self):
        character = self.store.create_character(
            CharacterCreate(
                name="Ada\x00",
                personality="Curiosa y precisa",
                greeting="—Hola.",
            )
        )
        session = self.store.create_session(
            SessionCreate(character_id=character.id, title="Laboratorio"),
            default_auto_image=True,
            default_frequency="medium",
        )
        self.store.update_session(
            str(session.id),
            SessionPatch(scene_state=SceneState(location="Laboratorio", mood="calma")),
        )

        reloaded = RoleplayStore(self.db_path).get_session_detail(str(session.id))

        self.assertEqual(reloaded.character.name, "Ada")
        self.assertEqual(reloaded.scene_state.location, "Laboratorio")
        self.assertEqual([message.content for message in reloaded.messages], ["—Hola."])

    def test_active_memories_are_deduplicated_per_session_and_type(self):
        character = self.store.create_character(CharacterCreate(name="Ada"))
        session = self.store.create_session(
            SessionCreate(character_id=character.id),
            default_auto_image=True,
            default_frequency="medium",
        )
        memory = MemoryCreate(type="preference", content="Le gusta el té")
        self.store.create_memory(str(session.id), memory)

        with self.assertRaises(RoleplayConflictError) as context:
            self.store.create_memory(
                str(session.id),
                MemoryCreate(type="preference", content="  LE GUSTA   EL TÉ "),
            )

        self.assertEqual(context.exception.code, "memory_duplicate")

    def test_restart_marks_unfinished_image_as_failed(self):
        character = self.store.create_character(CharacterCreate(name="Ada"))
        session = self.store.create_session(
            SessionCreate(character_id=character.id),
            default_auto_image=True,
            default_frequency="medium",
        )
        token, _, assistant = self.store.begin_turn(str(session.id), "hola")
        assistant, _ = self.store.complete_turn(
            str(session.id),
            generation_token=token,
            assistant_message_id=str(assistant.id),
            content="respuesta",
            metadata={},
        )
        image = self.store.create_image(
            session_id=str(session.id),
            source_message_id=str(assistant.id),
            prompt="Ada in a laboratory",
            negative_prompt="",
            workflow="controlled:flux",
            model="flux",
            seed=42,
            width=1024,
            height=1024,
            steps=25,
            automatic=True,
        )

        recovered = RoleplayStore(self.db_path).get_image(str(image.id))

        self.assertEqual(recovered.status, "failed")
        self.assertEqual(recovered.error_code, "image_interrupted")


if __name__ == "__main__":
    unittest.main()
