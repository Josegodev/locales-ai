import unittest

from pydantic import ValidationError

from app.config import Settings
from app.schemas import ImageGenerationRequest


class ImageSettingsTests(unittest.TestCase):
    def test_comfyui_settings_have_safe_local_defaults(self):
        settings = Settings(_env_file=None)

        self.assertEqual(settings.comfyui_api_base_url(), "http://127.0.0.1:8188")
        self.assertEqual(settings.effective_comfyui_timeout_seconds(), 180.0)
        self.assertEqual(settings.image_default_model, "flux")
        self.assertEqual(settings.image_default_width, 1024)
        self.assertEqual(settings.image_default_height, 1024)
        self.assertEqual(settings.image_default_steps, 25)

    def test_checkpoint_mapping_reports_unconfigured_models(self):
        settings = Settings(
            _env_file=None,
            image_model_flux_checkpoint="flux.safetensors",
            image_model_sdxl_checkpoint="",
            image_model_anime_checkpoint="anything-v5",
        )

        self.assertEqual(settings.effective_image_checkpoint("flux"), "flux.safetensors")
        self.assertIsNone(settings.effective_image_checkpoint("sdxl"))
        self.assertEqual(settings.effective_image_checkpoint("anime"), "anything-v5")


class ImageGenerationRequestTests(unittest.TestCase):
    def test_valid_request_normalizes_controlled_text_values(self):
        request = ImageGenerationRequest(
            prompt="  refinery at night  ",
            negative_prompt="  blur  ",
            model="flux",
            width=1024,
            height=768,
            steps=25,
            seed=42,
            sampler=" EULER ",
            scheduler=" SIMPLE ",
        )

        self.assertEqual(request.prompt, "refinery at night")
        self.assertEqual(request.negative_prompt, "blur")
        self.assertEqual(request.sampler, "euler")
        self.assertEqual(request.scheduler, "simple")

    def test_empty_prompt_is_rejected(self):
        with self.assertRaises(ValidationError):
            ImageGenerationRequest(prompt="   ")

    def test_anime_is_a_closed_supported_model(self):
        self.assertEqual(ImageGenerationRequest(prompt="heroine", model="anime").model, "anime")
        with self.assertRaises(ValidationError):
            ImageGenerationRequest(prompt="heroine", model="arbitrary")

    def test_out_of_range_and_non_aligned_parameters_are_rejected(self):
        for field_name, value in (
            ("width", 2056),
            ("height", 513),
            ("steps", 101),
            ("seed", -1),
        ):
            with self.subTest(field_name=field_name):
                with self.assertRaises(ValidationError):
                    ImageGenerationRequest(prompt="ok", **{field_name: value})

    def test_arbitrary_provider_sampler_and_workflow_fields_are_rejected(self):
        for payload in (
            {"provider": "arbitrary"},
            {"sampler": "custom-node"},
            {"workflow": {"1": {"class_type": "ExecuteCommand"}}},
        ):
            with self.subTest(payload=payload):
                with self.assertRaises(ValidationError):
                    ImageGenerationRequest(prompt="ok", **payload)


if __name__ == "__main__":
    unittest.main()
