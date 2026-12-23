import unittest
from unittest.mock import Mock, patch

from fastapi import HTTPException
from fastapi.testclient import TestClient

from app.chat.commands import parse_chat_command
from app.llm_errors import LLMClientError
from app.main import app
from app.schemas import ImageGenerationResponse


class ChatImageCommandTests(unittest.TestCase):
    PAYLOAD = {
        "message": "/imagen un gato negro sobre un tejado de noche",
        "provider": "ollama",
        "model": "granite4.1:8b",
        "use_rag": True,
    }

    @staticmethod
    def _translated_prompt() -> dict:
        return {
            "status": "ok",
            "provider": "ollama",
            "model": "granite4.1:8b",
            "temperature": 0.0,
            "max_tokens": 512,
            "use_rag": False,
            "answer": "a black cat on a rooftop at night",
            "prompt_eval_count": 12,
            "eval_count": 9,
        }

    def test_parser_recognizes_image_command(self):
        self.assertEqual(
            parse_chat_command("/imagen un gato"),
            {"command": "image", "instruction": "un gato"},
        )

    def test_parser_recognizes_anime_command(self):
        self.assertEqual(
            parse_chat_command("/anime una heroína"),
            {"command": "anime", "instruction": "una heroína"},
        )

    def test_image_without_instruction_stops_before_ollama_comfyui_and_rag(self):
        ask_chat = Mock()
        run_image = Mock()
        build_rag = Mock()
        query_rag = Mock()
        with (
            patch("app.auth.settings.chat_auth_mode", "local_open"),
            patch("app.main.resolve_provider_model", return_value=("ollama", "granite4.1:8b")),
            patch("app.main.ask_chat", ask_chat),
            patch("app.main.image_runtime.run_image_request", run_image),
            patch("app.main.build_document_prompt", build_rag),
            patch("app.main.query_remote_rag", query_rag),
            patch("app.main.save_chat_run"),
        ):
            response = TestClient(app).post(
                "/chat",
                json={**self.PAYLOAD, "message": "/imagen"},
            )

        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()["detail"]["code"], "missing_instruction")
        ask_chat.assert_not_called()
        run_image.assert_not_called()
        build_rag.assert_not_called()
        query_rag.assert_not_called()

    def test_translated_prompt_reaches_image_runtime_once_without_rag(self):
        ask_chat = Mock(return_value=self._translated_prompt())
        build_rag = Mock()
        query_rag = Mock()
        save_run = Mock()

        def run_image(request, **kwargs):
            self.assertEqual(request.prompt, "a black cat on a rooftop at night")
            self.assertEqual(kwargs["source"], "chat")
            self.assertEqual(kwargs["command"], "image")
            return ImageGenerationResponse(
                trace_id=kwargs["trace_id"],
                status="completed",
                provider="comfyui",
                model="flux",
                image_filename="flux_00009_.png",
                seed=42,
                width=1024,
                height=1024,
                steps=25,
                generation_time_seconds=41.25,
            )

        run_image_mock = Mock(side_effect=run_image)
        with (
            patch("app.auth.settings.chat_auth_mode", "local_open"),
            patch("app.main.settings.image_prompt_model", "granite4.1:8b"),
            patch("app.main.resolve_provider_model", return_value=("ollama", "granite4.1:8b")),
            patch("app.main.ask_chat", ask_chat),
            patch("app.main.image_runtime.run_image_request", run_image_mock),
            patch("app.main.build_document_prompt", build_rag),
            patch("app.main.query_remote_rag", query_rag),
            patch("app.main.save_chat_run", save_run),
        ):
            response = TestClient(app).post("/chat", json=self.PAYLOAD)

        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertEqual(payload["content_type"], "image")
        self.assertEqual(payload["image_filename"], "flux_00009_.png")
        self.assertEqual(payload["image_url"], "/api/images/output/flux_00009_.png")
        self.assertEqual(payload["command"], "image")
        self.assertEqual(payload["tool_called"], "image_generation")
        self.assertEqual(payload["trace_id"], run_image_mock.call_args.kwargs["trace_id"])
        run_image_mock.assert_called_once()
        build_rag.assert_not_called()
        query_rag.assert_not_called()

        llm_kwargs = ask_chat.call_args.kwargs
        self.assertEqual(llm_kwargs["message"], "un gato negro sobre un tejado de noche")
        self.assertEqual(llm_kwargs["provider"], "ollama")
        self.assertFalse(llm_kwargs["use_rag"])
        self.assertNotIn(self.PAYLOAD["message"], llm_kwargs["system_prompt"])

        persisted = save_run.call_args.args[0]
        self.assertEqual(persisted["source"], "chat")
        self.assertEqual(persisted["command"], "image")
        self.assertEqual(persisted["content_type"], "image")
        self.assertEqual(persisted["image_trace_id"], payload["trace_id"])
        self.assertEqual(persisted["image_filename"], "flux_00009_.png")
        self.assertEqual(persisted["image_generation_time_seconds"], 41.25)

    def test_anime_command_selects_anything_model_and_512_dimensions(self):
        run_image = Mock(
            side_effect=lambda _request, **kwargs: ImageGenerationResponse(
                trace_id=kwargs["trace_id"],
                status="completed",
                provider="comfyui",
                model="anime",
                image_filename="anime_00001_.png",
                seed=17,
                width=512,
                height=512,
                steps=25,
                generation_time_seconds=12.0,
            )
        )
        with (
            patch("app.auth.settings.chat_auth_mode", "local_open"),
            patch("app.main.settings.image_prompt_model", "granite4.1:8b"),
            patch("app.main.resolve_provider_model", return_value=("ollama", "granite4.1:8b")),
            patch("app.main.ask_chat", return_value=self._translated_prompt()),
            patch("app.main.image_runtime.run_image_request", run_image),
            patch("app.main.build_document_prompt") as build_rag,
            patch("app.main.query_remote_rag") as query_rag,
            patch("app.main.save_chat_run"),
        ):
            response = TestClient(app).post(
                "/chat",
                json={**self.PAYLOAD, "message": "/anime una heroína de noche"},
            )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["command"], "anime")
        image_request = run_image.call_args.args[0]
        self.assertEqual(image_request.model, "anime")
        self.assertEqual(image_request.width, 512)
        self.assertEqual(image_request.height, 512)
        self.assertEqual(run_image.call_args.kwargs["command"], "anime")
        build_rag.assert_not_called()
        query_rag.assert_not_called()

    def test_selected_openai_chat_model_cannot_route_image_prompt_to_openai(self):
        ask_chat = Mock(return_value=self._translated_prompt())
        run_image = Mock(
            side_effect=lambda _request, **kwargs: ImageGenerationResponse(
                trace_id=kwargs["trace_id"],
                status="completed",
                provider="comfyui",
                model="flux",
                image_filename="flux_00010_.png",
                seed=7,
                width=1024,
                height=1024,
                steps=25,
                generation_time_seconds=40.0,
            )
        )
        with (
            patch("app.auth.settings.chat_auth_mode", "local_open"),
            patch("app.main.settings.image_prompt_model", "granite4.1:8b"),
            patch("app.main.resolve_provider_model", return_value=("openai", "gpt-5.5")),
            patch("app.main.ask_chat", ask_chat),
            patch("app.main.image_runtime.run_image_request", run_image),
            patch("app.main.save_chat_run"),
        ):
            response = TestClient(app).post(
                "/chat",
                json={**self.PAYLOAD, "provider": "openai", "model": "gpt-5.5"},
            )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(ask_chat.call_args.kwargs["provider"], "ollama")
        self.assertEqual(ask_chat.call_args.kwargs["model"], "granite4.1:8b")
        self.assertEqual(response.json()["provider"], "ollama")

    def test_selected_ollama_model_drives_image_prompt_when_override_is_empty(self):
        selected_model = "hf.co/mradermacher/gemma-4-E4B-it-uncensored-continued-GGUF:Q8_0"
        translated_prompt = {**self._translated_prompt(), "model": selected_model}
        ask_chat = Mock(return_value=translated_prompt)
        run_image = Mock(
            side_effect=lambda _request, **kwargs: ImageGenerationResponse(
                trace_id=kwargs["trace_id"],
                status="completed",
                provider="comfyui",
                model="flux",
                image_filename="flux_00011_.png",
                seed=11,
                width=1024,
                height=1024,
                steps=25,
                generation_time_seconds=39.0,
            )
        )
        with (
            patch("app.auth.settings.chat_auth_mode", "local_open"),
            patch("app.main.settings.image_prompt_model", ""),
            patch("app.main.settings.ollama_model", ""),
            patch("app.main.resolve_provider_model", return_value=("ollama", selected_model)),
            patch("app.main.ask_chat", ask_chat),
            patch("app.main.image_runtime.run_image_request", run_image),
            patch("app.main.save_chat_run"),
        ):
            response = TestClient(app).post(
                "/chat",
                json={**self.PAYLOAD, "model": selected_model},
            )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(ask_chat.call_args.kwargs["model"], selected_model)
        self.assertEqual(response.json()["model"], selected_model)

    def test_comfyui_error_becomes_controlled_chat_error(self):
        run_image = Mock(
            side_effect=HTTPException(
                status_code=503,
                detail={"code": "image_backend_unavailable", "message": "offline"},
            )
        )
        with (
            patch("app.auth.settings.chat_auth_mode", "local_open"),
            patch("app.main.settings.image_prompt_model", "granite4.1:8b"),
            patch("app.main.resolve_provider_model", return_value=("ollama", "granite4.1:8b")),
            patch("app.main.ask_chat", return_value=self._translated_prompt()),
            patch("app.main.image_runtime.run_image_request", run_image),
            patch("app.main.build_document_prompt") as build_rag,
            patch("app.main.save_chat_run"),
        ):
            response = TestClient(app).post("/chat", json=self.PAYLOAD)

        self.assertEqual(response.status_code, 503)
        detail = response.json()["detail"]
        self.assertEqual(detail["code"], "image_backend_unavailable")
        self.assertEqual(
            detail["message"],
            "No he podido generar la imagen porque el servicio de imágenes no está disponible.",
        )
        build_rag.assert_not_called()

    def test_ollama_error_stops_before_comfyui_with_controlled_message(self):
        run_image = Mock()
        with (
            patch("app.auth.settings.chat_auth_mode", "local_open"),
            patch("app.main.settings.image_prompt_model", "granite4.1:8b"),
            patch("app.main.resolve_provider_model", return_value=("ollama", "granite4.1:8b")),
            patch(
                "app.main.ask_chat",
                side_effect=LLMClientError("llm_unavailable", "offline"),
            ),
            patch("app.main.image_runtime.run_image_request", run_image),
            patch("app.main.build_document_prompt") as build_rag,
            patch("app.main.save_chat_run"),
        ):
            response = TestClient(app).post("/chat", json=self.PAYLOAD)

        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json()["detail"]["code"], "llm_unavailable")
        self.assertEqual(
            response.json()["detail"]["message"],
            "No he podido preparar el prompt de imagen con el modelo local.",
        )
        run_image.assert_not_called()
        build_rag.assert_not_called()


if __name__ == "__main__":
    unittest.main()
