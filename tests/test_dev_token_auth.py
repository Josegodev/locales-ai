import app.main as app_main
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.main import app

REPO_ROOT = Path(__file__).resolve().parents[1]
FRONTEND_APP_JS = REPO_ROOT / "frontend" / "app.js"
FRONTEND_API_CLIENT_JS = REPO_ROOT / "frontend" / "api-client.js"
FRONTEND_INDEX_HTML = REPO_ROOT / "frontend" / "index.html"


class DevTokenAuthTests(unittest.TestCase):
    CHAT_PAYLOAD = {"message": "hola", "provider": "ollama", "model": "granite4.1:8b"}

    def setUp(self):
        self.enterContext(patch("app.llm_client._list_ollama_models", return_value=["granite4.1:8b"]))

    def _build_cors_test_app(self) -> FastAPI:
        cors_app = FastAPI()
        app_main._configure_cors(cors_app)

        @cors_app.post("/chat")
        def chat() -> dict:
            return {"status": "ok"}

        return cors_app

    def test_health_remains_open_without_token(self):
        with patch("app.auth.settings.jose_dev_token", "test-dev-token"):
            response = TestClient(app).get("/health")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"status": "ok"})

    def test_root_endpoint_returns_service_metadata(self):
        response = TestClient(app).get("/")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.json(),
            {
                "service": "nucleochat",
                "status": "ok",
                "docs": "/docs",
                "health": "/health",
            },
        )

    def test_favicon_endpoint_returns_204(self):
        response = TestClient(app).get("/favicon.ico")

        self.assertEqual(response.status_code, 204)
        self.assertEqual(response.text, "")

    def test_startup_logs_gateway_runtime_mode(self):
        with (
            patch("app.main.settings.jose_dev_token", "test-dev-token"),
            patch("app.main.get_logger") as get_logger,
            patch("app.roleplay.router.get_roleplay_store") as store,
            patch("app.roleplay.router.get_character_image_service") as service,
            TestClient(app),
        ):
            service.assert_called_once_with(store.return_value)
            service.return_value.discover_character_image_folders.assert_called_once_with()
            service.return_value.audit_character_image_store.assert_called_once_with()

        get_logger.return_value.info.assert_any_call("JOSE_DEV_TOKEN configured: %s", "true")
        get_logger.return_value.info.assert_any_call("Gateway runtime enabled for chat and local image generation.")

    def test_chat_local_open_accepts_request_without_token(self):
        with patch("app.auth.settings.chat_auth_mode", "local_open"):
            with patch(
                "app.main.build_document_prompt",
                return_value={"status": "EVIDENCE_FOUND", "prompt": "context prompt", "chunks": []},
            ):
                with patch(
                    "app.main.ask_chat",
                    return_value={
                        "status": "ok",
                        "provider": "ollama",
                        "model": "granite4.1:8b",
                        "temperature": 0.2,
                        "use_rag": True,
                        "answer": "ok",
                    },
                ):
                    response = TestClient(app).post("/chat", json=self.CHAT_PAYLOAD)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["answer"], "ok")
        self.assertTrue(response.json()["trace_id"])

    def test_chat_bearer_required_without_token_returns_401(self):
        with patch("app.auth.settings.chat_auth_mode", "bearer_required"):
            with patch("app.auth.settings.jose_dev_token", "test-dev-token"):
                response = TestClient(app).post("/chat", json=self.CHAT_PAYLOAD)

        self.assertEqual(response.status_code, 401)
        self.assertEqual(response.json()["detail"]["code"], "invalid_token")

    def test_chat_with_wrong_token_returns_401(self):
        with patch("app.auth.settings.chat_auth_mode", "bearer_required"):
            with patch("app.auth.settings.jose_dev_token", "test-dev-token"):
                response = TestClient(app).post(
                    "/chat",
                    headers={"Authorization": "Bearer wrong-token"},
                    json=self.CHAT_PAYLOAD,
                )

        self.assertEqual(response.status_code, 401)
        self.assertEqual(response.json()["detail"]["code"], "invalid_token")

    def test_chat_with_correct_token_returns_success(self):
        with patch("app.auth.settings.chat_auth_mode", "bearer_required"):
            with patch("app.auth.settings.jose_dev_token", "test-dev-token"):
                with patch(
                    "app.main.build_document_prompt",
                    return_value={"status": "EVIDENCE_FOUND", "prompt": "context prompt", "chunks": []},
                ):
                    with patch(
                        "app.main.ask_chat",
                        return_value={
                            "status": "ok",
                            "provider": "ollama",
                            "model": "granite4.1:8b",
                            "temperature": 0.2,
                            "use_rag": True,
                            "answer": "ok",
                        },
                    ):
                        response = TestClient(app).post(
                            "/chat",
                            headers={"Authorization": "Bearer test-dev-token"},
                            json=self.CHAT_PAYLOAD,
                        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["answer"], "ok")

    def test_chat_disabled_returns_403(self):
        with patch("app.auth.settings.chat_auth_mode", "disabled"):
            response = TestClient(app).post("/chat", json=self.CHAT_PAYLOAD)

        self.assertEqual(response.status_code, 403)
        self.assertEqual(response.json()["detail"]["code"], "chat_disabled")

    def test_chat_returns_500_when_server_token_missing(self):
        with patch("app.auth.settings.chat_auth_mode", "bearer_required"):
            with patch("app.auth.settings.jose_dev_token", None):
                response = TestClient(app).post(
                    "/chat",
                    headers={"Authorization": "Bearer anything"},
                    json=self.CHAT_PAYLOAD,
                )

        self.assertEqual(response.status_code, 500)
        self.assertEqual(response.json()["detail"]["code"], "dev_token_not_configured")

    def test_chat_trace_endpoint_is_open_in_local_open_mode(self):
        with patch("app.auth.settings.chat_auth_mode", "local_open"):
            response = TestClient(app).get("/api/traces/chat?limit=1")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["status"], "ok")

    def test_chat_runs_endpoint_is_open_in_local_open_mode(self):
        with patch("app.auth.settings.chat_auth_mode", "local_open"):
            response = TestClient(app).get("/api/chat/runs?limit=1")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["status"], "ok")

    def test_chat_without_model_returns_explicit_contract_error(self):
        with patch("app.auth.settings.chat_auth_mode", "local_open"):
            response = TestClient(app).post("/chat", json={"message": "hola", "provider": "ollama"})

        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()["detail"]["code"], "model_required")

    def test_chat_models_endpoint_returns_ollama_and_openai_options(self):
        with patch("app.main.list_chat_models", return_value=[
            {
                "provider": "ollama",
                "model": "granite4.1:8b",
                "label": "granite4.1:8b",
                "is_default": False,
            },
            {
                "provider": "openai",
                "model": "gpt-5.5",
                "label": "OpenAI / gpt-5.5",
                "is_default": False,
            },
        ]):
            response = TestClient(app).get("/api/models/chat")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["status"], "ok")
        self.assertEqual(response.json()["items"][0]["model"], "granite4.1:8b")
        self.assertEqual(response.json()["items"][1]["provider"], "openai")

    def test_chat_cors_allows_configured_public_origin(self):
        with patch("app.main.settings.app_env", "prod"):
            with patch.object(
                type(app_main.settings),
                "frontend_allowed_origins",
                return_value=["https://example-frontend.com"],
            ):
                response = TestClient(self._build_cors_test_app()).options(
                    "/chat",
                    headers={
                        "Origin": "https://example-frontend.com",
                        "Access-Control-Request-Method": "POST",
                        "Access-Control-Request-Headers": "authorization,content-type",
                    },
                )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers["access-control-allow-origin"], "https://example-frontend.com")
        allowed_headers = response.headers["access-control-allow-headers"].lower()
        self.assertIn("authorization", allowed_headers)
        self.assertIn("content-type", allowed_headers)

    def test_cors_allows_roleplay_crud_methods(self):
        with patch("app.main.settings.app_env", "local"):
            with patch.object(
                type(app_main.settings),
                "frontend_allowed_origins",
                return_value=[],
            ):
                client = TestClient(self._build_cors_test_app())
                for method in ("PATCH", "DELETE"):
                    with self.subTest(method=method):
                        response = client.options(
                            "/chat",
                            headers={
                                "Origin": "http://127.0.0.1:3000",
                                "Access-Control-Request-Method": method,
                                "Access-Control-Request-Headers": "content-type",
                            },
                        )

                        self.assertEqual(response.status_code, 200)
                        allowed_methods = response.headers["access-control-allow-methods"]
                        self.assertIn(method, allowed_methods)

    def test_chat_cors_blocks_non_listed_origin(self):
        with patch("app.main.settings.app_env", "prod"):
            with patch.object(
                type(app_main.settings),
                "frontend_allowed_origins",
                return_value=["https://example-frontend.com"],
            ):
                response = TestClient(self._build_cors_test_app()).options(
                    "/chat",
                    headers={
                        "Origin": "https://forbidden-frontend.com",
                        "Access-Control-Request-Method": "POST",
                        "Access-Control-Request-Headers": "authorization",
                    },
                )

        self.assertEqual(response.status_code, 400)
        self.assertNotIn("access-control-allow-origin", response.headers)

    def test_chat_cors_uses_local_fallback_only_in_local_env(self):
        with patch("app.main.settings.app_env", "local"):
            with patch.object(
                type(app_main.settings),
                "frontend_allowed_origins",
                return_value=[],
            ):
                response = TestClient(self._build_cors_test_app()).options(
                    "/chat",
                    headers={
                        "Origin": "http://localhost:5173",
                        "Access-Control-Request-Method": "POST",
                        "Access-Control-Request-Headers": "content-type",
                    },
                )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers["access-control-allow-origin"], "http://localhost:5173")

    def test_chat_cors_local_env_keeps_configured_origins_and_allows_local_static_server(self):
        with patch("app.main.settings.app_env", "local"):
            with patch.object(
                type(app_main.settings),
                "frontend_allowed_origins",
                return_value=["https://example-frontend.com"],
            ):
                response = TestClient(self._build_cors_test_app()).options(
                    "/chat",
                    headers={
                        "Origin": "http://127.0.0.1:5500",
                        "Access-Control-Request-Method": "POST",
                        "Access-Control-Request-Headers": "content-type",
                    },
                )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers["access-control-allow-origin"], "http://127.0.0.1:5500")

    def test_chat_cors_allows_wildcard_origin_when_configured(self):
        with patch("app.main.settings.app_env", "prod"):
            with patch.object(
                type(app_main.settings),
                "frontend_allowed_origins",
                return_value=["*"],
            ):
                response = TestClient(self._build_cors_test_app()).options(
                    "/chat",
                    headers={
                        "Origin": "https://demo.vercel.app",
                        "Access-Control-Request-Method": "POST",
                        "Access-Control-Request-Headers": "content-type",
                    },
                )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers["access-control-allow-origin"], "*")

    def test_saved_eval_runs_endpoint_is_open_in_local_open_mode(self):
        with patch("app.auth.settings.chat_auth_mode", "local_open"):
            response = TestClient(app).get("/api/evals/runs")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["status"], "ok")

    def test_frontend_files_do_not_reference_operational_token_name(self):
        frontend_js = FRONTEND_APP_JS.read_text(encoding="utf-8")
        frontend_html = FRONTEND_INDEX_HTML.read_text(encoding="utf-8")

        self.assertNotIn("JOSE_DEV_TOKEN", frontend_js)
        self.assertNotIn("JOSE_DEV_TOKEN", frontend_html)

    def test_frontend_files_do_not_reference_telegram_endpoints(self):
        frontend_js = FRONTEND_APP_JS.read_text(encoding="utf-8")
        frontend_html = FRONTEND_INDEX_HTML.read_text(encoding="utf-8")

        self.assertNotIn("/telegram/", frontend_js)
        self.assertNotIn("/api/evals/telegram", frontend_js)
        self.assertNotIn("/api/evals/chat/run", frontend_js)
        self.assertIn("/api/models/chat", frontend_js)
        self.assertIn("NucleoChat", frontend_html)
        self.assertIn("POST /chat", frontend_html)
        self.assertNotIn("Telegram legacy", frontend_html)
        self.assertNotIn("Telegram Evals", frontend_html)

    def test_frontend_model_selector_does_not_hardcode_granite_option(self):
        frontend_html = FRONTEND_INDEX_HTML.read_text(encoding="utf-8")

        self.assertNotIn('<option value="granite"', frontend_html)
        self.assertIn("Cargando modelos", frontend_html)

    def test_frontend_persists_provider_model_pair(self):
        frontend_js = FRONTEND_APP_JS.read_text(encoding="utf-8")

        self.assertIn("normalizeProviderModel", frontend_js)
        self.assertIn("locales.chatModelKey", frontend_js)
        self.assertIn("provider: selected.provider", frontend_js)
        self.assertIn("model: selected.model", frontend_js)
        self.assertNotIn("inferProviderFromModel", frontend_js)

    def test_incompatible_local_model_never_calls_a_provider(self):
        with (
            patch("app.auth.settings.chat_auth_mode", "local_open"),
            patch("app.main.save_chat_run"),
            patch("app.main.ask_chat") as ask_chat,
        ):
            response = TestClient(app).post("/chat", json={**self.CHAT_PAYLOAD, "model": "gpt-5.5"})
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()["detail"]["code"], "invalid_provider_model_pair")
        ask_chat.assert_not_called()

    def test_frontend_uses_normalized_backend_url_and_health_endpoint(self):
        frontend_js = FRONTEND_APP_JS.read_text(encoding="utf-8")
        api_client_js = FRONTEND_API_CLIENT_JS.read_text(encoding="utf-8")

        self.assertIn("normalizeBackendBaseUrl", api_client_js)
        self.assertIn("https://", api_client_js)
        self.assertIn("cloudflared_command_instead_of_public_url", api_client_js)
        self.assertIn("/^cloudflared\\s+tunnel\\b/i.test(trimmed)", api_client_js)
        self.assertIn("/--url\\s+([^\\s]+)/i", api_client_js)
        self.assertIn('fetchJsonWithLatency("/health")', frontend_js)
        self.assertIn('`${baseUrl}/docs`', frontend_js)


if __name__ == "__main__":
    unittest.main()
