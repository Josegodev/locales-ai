import unittest
from unittest.mock import patch

from app import llm_client
from app.llm_client import LLMClientError, list_chat_models, resolve_provider_model


DEFAULT_OLLAMA_MODEL = "hf.co/mradermacher/Ektome-Qwen3-VL-8Bi-PristinelyUncensored-GGUF:Q4_K_M"


class ProviderModelResolutionTests(unittest.TestCase):
    def test_ollama_provider_rejects_openai_model_name(self):
        with self.assertRaises(LLMClientError) as context:
            resolve_provider_model("ollama", "gpt-5.5")

        self.assertEqual(context.exception.code, "invalid_provider_model_pair")

    def test_openai_provider_rejects_ollama_model_name(self):
        with self.assertRaises(LLMClientError) as context:
            resolve_provider_model("openai", "granite4.1:8b")

        self.assertEqual(context.exception.code, "invalid_provider_model_pair")

    def test_openai_provider_uses_default_model_when_missing(self):
        provider, model = resolve_provider_model("openai", None)

        self.assertEqual(provider, "openai")
        self.assertEqual(model, "gpt-5.5")

    def test_ollama_provider_resolves_unique_prefix_match(self):
        with patch.object(type(llm_client.settings), "effective_ollama_model", return_value=None), patch(
            "app.llm_client._list_ollama_models",
            return_value=["granite4.1:8b", "mistral:latest"],
        ):
            provider, model = resolve_provider_model("ollama", "granite")

        self.assertEqual(provider, "ollama")
        self.assertEqual(model, "granite4.1:8b")

    def test_ollama_provider_uses_configured_default_when_model_is_missing(self):
        with patch.object(
            type(llm_client.settings),
            "effective_ollama_model",
            return_value=DEFAULT_OLLAMA_MODEL,
        ):
            provider, model = resolve_provider_model("ollama", None)

        self.assertEqual(provider, "ollama")
        self.assertEqual(model, DEFAULT_OLLAMA_MODEL)

    def test_chat_catalog_has_one_ollama_default(self):
        with patch.object(
            type(llm_client.settings),
            "effective_ollama_model",
            return_value=DEFAULT_OLLAMA_MODEL,
        ), patch(
            "app.llm_client._list_ollama_models",
            return_value=["granite4.1:8b", DEFAULT_OLLAMA_MODEL],
        ):
            items = list_chat_models()

        defaults = [item for item in items if item["is_default"]]
        self.assertEqual(
            defaults,
            [
                {
                    "provider": "ollama",
                    "model": DEFAULT_OLLAMA_MODEL,
                    "label": DEFAULT_OLLAMA_MODEL,
                    "is_default": True,
                }
            ],
        )


if __name__ == "__main__":
    unittest.main()
