import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from app.llm_errors import LLMClientError
from app.main import app
from app.schemas import ChatResponse


class ChatContractTests(unittest.TestCase):
    def test_chat_provider_errors_keep_http_status_and_trace(self):
        cases = {
            "llm_auth_error": 401,
            "llm_model_not_available": 404,
            "llm_rate_limited": 429,
            "llm_invalid_json": 502,
            "llm_network_error": 503,
            "llm_unavailable": 503,
            "llm_timeout": 504,
        }
        client = TestClient(app)
        for code, expected in cases.items():
            with (
                self.subTest(code=code),
                patch("app.auth.settings.chat_auth_mode", "local_open"),
                patch("app.main.resolve_provider_model", return_value=("ollama", "local")),
                patch("app.main.ask_chat", side_effect=LLMClientError(code, "internal")),
                patch("app.main.save_chat_run") as save,
            ):
                response = client.post("/chat", json={"model": "local", "message": "hola", "use_rag": False})
                self.assertEqual(response.status_code, expected)
                detail = response.json()["detail"]
                self.assertEqual(detail["code"], code)
                self.assertTrue(detail["trace_id"])
                self.assertEqual(save.call_args.args[0]["trace_id"], detail["trace_id"])
                self.assertEqual(save.call_args.args[0]["status"], "error")

    def test_model_catalog_reports_provider_failure(self):
        for code, expected in (("llm_unavailable", 503), ("llm_timeout", 504), ("llm_invalid_json", 502)):
            with self.subTest(code=code), patch("app.main.list_chat_models", side_effect=LLMClientError(code, "internal")):
                response = TestClient(app).get("/api/models/chat")
                self.assertEqual(response.status_code, expected)
                detail = response.json()["detail"]
                self.assertEqual(detail["status"], "error")
                self.assertEqual(detail["code"], code)
                self.assertNotIn("internal", detail["message"])

    def test_model_catalog_rejects_non_object_ollama_response(self):
        with patch("app.adapters.ollama_client.requests.get") as get:
            get.return_value.status_code = 200
            get.return_value.json.return_value = []
            response = TestClient(app).get("/api/models/chat")
        self.assertEqual(response.status_code, 502)
        self.assertEqual(response.json()["detail"]["code"], "llm_invalid_json")

    def test_chat_rejects_invalid_payload(self):
        with patch("app.auth.settings.chat_auth_mode", "local_open"):
            response = TestClient(app).post(
                "/chat",
                json={"provider": "ollama", "model": "granite4.1:8b"},
            )

        self.assertEqual(response.status_code, 422)

    def test_chat_returns_mocked_runtime_response_with_public_fields(self):
        expected_response = ChatResponse(
            trace_id="12345678-1234-5678-1234-567812345678",
            status="ok",
            provider="ollama",
            model="granite4.1:8b",
            temperature=0.2,
            use_rag=False,
            answer="Respuesta estable.",
            latency_ms=17,
            retrieval_status="DISABLED",
            answer_mode="standard_answer",
            warnings=["runtime_mocked"],
        )

        with patch("app.auth.settings.chat_auth_mode", "local_open"):
            with patch("app.main.run_chat_request", return_value=expected_response) as run_chat_request_mock:
                response = TestClient(app).post(
                    "/chat",
                    json={
                        "message": "hola",
                        "provider": "ollama",
                        "model": "granite4.1:8b",
                        "use_rag": False,
                    },
                )

        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertEqual(payload["status"], "ok")
        self.assertEqual(payload["answer"], "Respuesta estable.")
        self.assertEqual(payload["trace_id"], "12345678-1234-5678-1234-567812345678")
        self.assertEqual(payload["retrieval_status"], "DISABLED")
        self.assertEqual(payload["answer_mode"], "standard_answer")
        self.assertEqual(payload["latency_ms"], 17)
        self.assertEqual(payload["warnings"], ["runtime_mocked"])
        run_chat_request_mock.assert_called_once()


if __name__ == "__main__":
    unittest.main()
