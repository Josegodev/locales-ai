import unittest
from unittest.mock import ANY, patch

from fastapi.testclient import TestClient

from app.image_errors import ImageClientError
from app.main import app


class ImageApiTests(unittest.TestCase):
    def test_generate_image_returns_public_success_contract(self):
        with patch("app.main.settings.image_model_flux_checkpoint", "flux.safetensors"):
            with patch(
                "app.main.comfyui_client.generate_image",
                return_value={"prompt_id": "prompt-1", "image_filename": "flux_00001_.png"},
            ):
                with patch("app.main.save_image_run"):
                    response = TestClient(app).post(
                        "/api/images/generate",
                        json={"prompt": "refinery", "model": "flux", "seed": 42},
                    )

        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertEqual(payload["status"], "completed")
        self.assertEqual(payload["provider"], "comfyui")
        self.assertEqual(payload["model"], "flux")
        self.assertEqual(payload["image_filename"], "flux_00001_.png")
        self.assertNotIn("image_path", payload)

    def test_generate_image_reports_backend_offline(self):
        with patch("app.main.settings.image_model_flux_checkpoint", "flux.safetensors"):
            with patch(
                "app.main.comfyui_client.generate_image",
                side_effect=ImageClientError("image_backend_unavailable", "offline"),
            ):
                with patch("app.main.save_image_run"):
                    response = TestClient(app).post(
                        "/api/images/generate",
                        json={"prompt": "refinery", "seed": 42},
                    )

        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json()["detail"]["code"], "image_backend_unavailable")

    def test_image_health_reports_unavailable_backend(self):
        with patch(
            "app.main.comfyui_client.health",
            side_effect=ImageClientError("image_backend_unavailable", "offline"),
        ):
            response = TestClient(app).get("/api/images/health")

        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json()["status"], "unavailable")

    def test_image_models_report_missing_configuration(self):
        with patch("app.main.settings.image_model_flux_checkpoint", ""):
            with patch("app.main.settings.image_model_sdxl_checkpoint", ""):
                with patch("app.main.settings.image_model_anime_checkpoint", ""):
                    with patch("app.main.comfyui_client.list_available_models", return_value=[]):
                        response = TestClient(app).get("/api/models/image")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["status"], "ok")
        self.assertFalse(response.json()["items"][0]["configured"])
        self.assertFalse(response.json()["items"][1]["configured"])

    def test_image_output_proxies_png_bytes_from_comfyui(self):
        with patch(
            "app.main.comfyui_client.get_output_image",
            return_value={"content": b"png-bytes", "media_type": "image/png"},
        ) as get_output:
            response = TestClient(app).get("/api/images/output/flux_00001_.png")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers["content-type"], "image/png")
        self.assertEqual(response.content, b"png-bytes")
        get_output.assert_called_once_with("flux_00001_.png", settings_obj=ANY)

    def test_image_output_rejects_path_traversal(self):
        with patch("app.adapters.comfyui_client.requests.get") as get_request:
            response = TestClient(app).get("/api/images/output/..%2F..%2Fetc%2Fpasswd.png")

        self.assertIn(response.status_code, {400, 404})
        get_request.assert_not_called()


if __name__ == "__main__":
    unittest.main()
