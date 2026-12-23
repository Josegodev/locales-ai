import unittest

from desktop_app import (
    BackendClient,
    CHAT_MODE_LOCALESP,
    DesktopApiError,
    build_chat_payload,
    normalize_backend_url,
    ollama_models_from_response,
)
from unittest.mock import patch
from resource_monitor import (
    bytes_label,
    classify_process,
    cpu_percent,
    parse_cpu_line,
    parse_meminfo,
    parse_nvidia_gpu_row,
    parse_running_models,
)


class DesktopAppContractTests(unittest.TestCase):
    def test_model_selector_only_uses_unique_sorted_ollama_models(self):
        payload = {
            "status": "ok",
            "items": [
                {"provider": "openai", "model": "gpt-5.5"},
                {"provider": "ollama", "model": "Mistral:latest"},
                {"provider": "ollama", "model": " granite:8b "},
                {"provider": "ollama", "model": "Mistral:latest"},
                {"provider": "ollama", "model": ""},
            ],
        }

        self.assertEqual(
            ollama_models_from_response(payload),
            ["granite:8b", "Mistral:latest"],
        )

    def test_invalid_model_response_is_explicit(self):
        with self.assertRaisesRegex(DesktopApiError, "items"):
            ollama_models_from_response({"status": "ok"})

    def test_model_selector_places_backend_default_first(self):
        payload = {
            "status": "ok",
            "items": [
                {"provider": "ollama", "model": "granite:8b", "is_default": False},
                {"provider": "ollama", "model": "qwen:8b", "is_default": True},
            ],
        }

        self.assertEqual(ollama_models_from_response(payload), ["qwen:8b", "granite:8b"])

    def test_chat_payload_is_ollama_only_and_disables_rag(self):
        self.assertEqual(
            build_chat_payload("  hola  ", " granite:8b "),
            {
                "message": "hola",
                "provider": "ollama",
                "model": "granite:8b",
                "temperature": 0.2,
                "use_rag": False,
                "conversation_window": 0,
            },
        )

    def test_localesp_payload_uses_its_public_rag_contract(self):
        self.assertEqual(
            build_chat_payload("consulta técnica", "granite:8b", CHAT_MODE_LOCALESP),
            {
                "message": "consulta técnica",
                "provider": "ollama",
                "model": "granite:8b",
                "temperature": 0.2,
                "use_graph_rag": True,
                "include_rag_debug": False,
                "graph_top_k": 5,
                "graph_retriever": "auto",
            },
        )

    def test_localesp_mode_posts_to_localesp_backend(self):
        response = unittest.mock.Mock()
        response.status_code = 200
        response.json.return_value = {"answer": "respuesta", "model": "granite:8b"}
        with patch("desktop_app.requests.post", return_value=response) as post:
            client = BackendClient("http://127.0.0.1:8000", "http://127.0.0.1:8001")
            result = client.send_message("consulta", "granite:8b", CHAT_MODE_LOCALESP)

        self.assertEqual(post.call_args.args[0], "http://127.0.0.1:8001/chat")
        self.assertEqual(result["_desktop_chat_mode"], CHAT_MODE_LOCALESP)

    def test_empty_message_is_rejected_locally(self):
        with self.assertRaisesRegex(ValueError, "mensaje"):
            build_chat_payload("   ", "granite:8b")

    def test_backend_url_is_normalized(self):
        self.assertEqual(
            normalize_backend_url(" http://127.0.0.1:8000/ "),
            "http://127.0.0.1:8000",
        )

    def test_backend_url_requires_http(self):
        with self.assertRaisesRegex(ValueError, "http"):
            normalize_backend_url("127.0.0.1:8000")


class ResourceMonitorContractTests(unittest.TestCase):
    def test_meminfo_uses_available_memory(self):
        total, used = parse_meminfo("MemTotal: 1000 kB\nMemAvailable: 250 kB\n")
        self.assertEqual(total, 1_024_000)
        self.assertEqual(used, 768_000)

    def test_cpu_percent_uses_two_samples(self):
        previous = parse_cpu_line("cpu  10 0 10 80 0 0 0 0\n")
        current = parse_cpu_line("cpu  30 0 20 150 0 0 0 0\n")
        self.assertEqual(cpu_percent(previous, current), 30.0)

    def test_processes_are_assigned_to_known_components(self):
        self.assertEqual(classify_process("ollama runner"), "Ollama")
        self.assertEqual(classify_process("uvicorn app.main:app"), "NUCLEO backend")
        self.assertEqual(
            classify_process("uvicorn app.main:app --app-dir /home/user/LocalEsp"),
            "LocalEsp backend",
        )
        self.assertEqual(classify_process("python desktop_app.py", own_pid=True), "Interfaz")
        self.assertIsNone(classify_process("firefox"))

    def test_running_model_memory_is_split_between_vram_and_ram(self):
        models = parse_running_models(
            {
                "models": [
                    {
                        "name": "modelo:8b",
                        "size": 8_000,
                        "size_vram": 6_000,
                        "context_length": 4096,
                    }
                ]
            }
        )
        self.assertEqual(models[0]["ram_estimated"], 2_000)

    def test_nvidia_row_is_converted_to_bytes(self):
        gpu = parse_nvidia_gpu_row("0, NVIDIA Test, 16384, 4096, 75, 61, 120.5\n")
        self.assertEqual(gpu["memory_used_bytes"], 4096 * 1024 * 1024)
        self.assertEqual(gpu["utilization_percent"], 75.0)

    def test_byte_labels_are_human_readable(self):
        self.assertEqual(bytes_label(1024 * 1024), "1.0 MiB")


if __name__ == "__main__":
    unittest.main()
