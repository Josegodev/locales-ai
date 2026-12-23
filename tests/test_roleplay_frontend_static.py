import unittest
from pathlib import Path


class RoleplayFrontendStaticTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        root = Path(__file__).resolve().parents[1] / "frontend"
        cls.html = (root / "roleplay.html").read_text(encoding="utf-8")
        cls.javascript = (root / "roleplay.js").read_text(encoding="utf-8")
        cls.stylesheet = (root / "roleplay.css").read_text(encoding="utf-8")

    def test_roleplay_has_separate_responsive_ui_and_domain_routes(self):
        self.assertIn('class="rc-sidebar"', self.html)
        self.assertIn('class="rc-chat"', self.html)
        self.assertIn('class="rc-inspector"', self.html)
        self.assertIn("/api/roleplay/characters", self.javascript)
        self.assertIn("/api/roleplay/sessions", self.javascript)
        self.assertNotIn('fetch(apiClient.buildUrl("/chat")', self.javascript)

    def test_stream_reconciliation_is_scoped_to_active_session(self):
        self.assertIn("response.body.getReader()", self.javascript)
        self.assertIn("state.activeSessionId !== sessionId", self.javascript)
        self.assertIn('eventName === "message.delta"', self.javascript)
        self.assertIn('eventName.startsWith("image.")', self.javascript)
        self.assertIn("abortCurrentStream()", self.javascript)

    def test_user_and_model_content_are_rendered_as_text(self):
        self.assertIn("node.textContent = text", self.javascript)
        self.assertNotIn("message.content) .innerHTML", self.javascript)
        self.assertNotIn("bubble.innerHTML", self.javascript)

    def test_memory_scene_image_and_character_controls_exist(self):
        for element_id in (
            "characterForm",
            "sceneEditor",
            "memoryForm",
            "autoImage",
            "imageFrequency",
            "imageModel",
            "debugPanel",
            "stopChat",
        ):
            self.assertIn(f'id="{element_id}"', self.html)

        self.assertIn("/api/models/image", self.javascript)
        self.assertIn("configuredModel?.checkpoint", self.javascript)

    def test_user_and_assistant_messages_can_generate_their_own_image(self):
        completed_tools = self.javascript.index('if (message.status === "completed")')
        assistant_regeneration = self.javascript.index('if (message.role === "assistant")', completed_tools)
        image_action = self.javascript.index('"Generar imagen de este texto"', completed_tools)

        self.assertLess(completed_tools, assistant_regeneration)
        self.assertLess(assistant_regeneration, image_action)
        self.assertIn("generateMessageImage(message.id)", self.javascript[completed_tools:image_action + 500])
        self.assertIn("Prompt enviado a ComfyUI: ${image.prompt}", self.javascript)
        self.assertIn(".image-prompt", self.stylesheet)

    def test_hidden_state_cannot_be_overridden_by_component_layout(self):
        self.assertIn("[hidden] { display: none !important; }", self.stylesheet)

    def test_persistent_character_reference_controls_use_ids_and_multipart(self):
        for element_id in (
            "activeReference",
            "characterImageGrid",
            "characterImageFile",
            "syncCharacterImages",
        ):
            self.assertIn(f'id="{element_id}"', self.html)

        self.assertIn("new FormData()", self.javascript)
        self.assertIn("active_reference_image_id", self.javascript)
        self.assertIn("/images/sync", self.javascript)
        self.assertIn("image.character_image_id", self.javascript)
        self.assertNotIn("reference_image_path", self.javascript)

    def test_roleplay_uses_the_current_local_host_for_its_backend(self):
        self.assertIn("configureLocalBackendFromPage", self.javascript)
        self.assertIn('backendUrl.port = "8000"', self.javascript)
        self.assertIn("BACKEND_BASE_URL: backendUrl.origin", self.javascript)

    def test_health_indicator_respects_comfyui_unavailable_status(self):
        self.assertIn('if (models.status !== "ok")', self.javascript)
        self.assertIn('request("/api/models/image", { timeoutMs: 5000 })', self.javascript)


if __name__ == "__main__":
    unittest.main()
