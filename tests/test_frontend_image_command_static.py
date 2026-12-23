import unittest
from pathlib import Path


class FrontendImageCommandStaticTests(unittest.TestCase):
    REPO_ROOT = Path(__file__).resolve().parents[1]

    def test_image_response_creates_safe_lazy_image_without_breaking_text(self):
        frontend_js = (self.REPO_ROOT / "frontend" / "app.js").read_text(encoding="utf-8")
        frontend_css = (self.REPO_ROOT / "frontend" / "styles.css").read_text(encoding="utf-8")

        self.assertIn('data?.content_type === "image"', frontend_js)
        self.assertIn('document.createElement("img")', frontend_js)
        self.assertIn('image.loading = "lazy"', frontend_js)
        self.assertIn('imageUrl.startsWith("/api/images/output/")', frontend_js)
        self.assertIn("image.src = message.imageUrl", frontend_js)
        self.assertIn("body.textContent = message.text", frontend_js)
        self.assertNotIn('image.innerHTML', frontend_js)
        self.assertIn(".chat-generated-image {", frontend_css)
        self.assertIn("max-width: min(100%, 768px);", frontend_css)
        self.assertIn("height: auto;", frontend_css)

    def test_image_command_uses_long_timeout_and_specific_loading_feedback(self):
        frontend_js = (self.REPO_ROOT / "frontend" / "app.js").read_text(encoding="utf-8")

        self.assertIn('const IMAGE_COMMAND_PREFIX = "/imagen";', frontend_js)
        self.assertIn('const ANIME_COMMAND_PREFIX = "/anime";', frontend_js)
        self.assertIn("IMAGE_COMMAND_PREFIXES.has", frontend_js)
        self.assertIn("const IMAGE_REQUEST_TIMEOUT_MS = 180000;", frontend_js)
        self.assertIn("timeoutMs: IMAGE_REQUEST_TIMEOUT_MS", frontend_js)
        self.assertIn('"Texto recibido. Generando imagen con ComfyUI..."', frontend_js)

    def test_image_command_waits_for_visible_text_before_requesting_comfyui(self):
        frontend_js = (self.REPO_ROOT / "frontend" / "app.js").read_text(encoding="utf-8")

        text_request = frontend_js.index("body: JSON.stringify(textPayload)")
        text_render = frontend_js.index("renderChatResponse(textResult.data")
        image_phase = frontend_js.index('requestPhase = "image"')
        image_request = frontend_js.index("body: JSON.stringify(payload)", image_phase)

        self.assertLess(text_request, text_render)
        self.assertLess(text_render, image_phase)
        self.assertLess(image_phase, image_request)
        self.assertIn("message: imageCommand.instruction", frontend_js)
        self.assertIn("use_rag: false", frontend_js)
        self.assertIn("image_text_response_missing", frontend_js)
        self.assertIn("la respuesta de texto se conserva", frontend_js)


if __name__ == "__main__":
    unittest.main()
