import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock

from fastapi import HTTPException

from app.config import Settings
from app.image_errors import ImageClientError
from app.image_runtime import list_image_models, run_image_request
from app.schemas import ImageGenerationRequest


class ImageRuntimeTests(unittest.TestCase):
    def setUp(self):
        self.settings = Settings(
            _env_file=None,
            image_model_flux_checkpoint="flux.safetensors",
            image_model_sdxl_checkpoint="",
            image_model_anime_checkpoint="anything-v5",
        )

    def test_completed_generation_returns_normalized_contract_and_persists_metadata(self):
        save_run = Mock()
        log = Mock()
        times = iter([10.0, 12.5, 12.5])

        response = run_image_request(
            ImageGenerationRequest(prompt="refinery", model="flux", seed=42),
            generate_image_fn=lambda workflow, **_: {"image_filename": "flux_00001_.png"},
            save_image_run_fn=save_run,
            log_event_fn=log,
            new_trace_id_fn=lambda: "trace-1",
            monotonic_fn=lambda: next(times),
            settings_obj=self.settings,
        )

        self.assertEqual(response.status, "completed")
        self.assertEqual(response.trace_id, "trace-1")
        self.assertEqual(response.image_filename, "flux_00001_.png")
        self.assertEqual(response.generation_time_seconds, 2.5)
        persisted = save_run.call_args.args[0]
        self.assertEqual(persisted["status"], "completed")
        self.assertEqual(persisted["prompt_preview"], "refinery")
        self.assertNotIn("workflow", persisted)

    def test_model_not_configured_fails_before_calling_backend(self):
        generate = Mock()

        with self.assertRaises(HTTPException) as context:
            run_image_request(
                ImageGenerationRequest(prompt="refinery", model="sdxl", seed=42),
                generate_image_fn=generate,
                save_image_run_fn=Mock(),
                log_event_fn=Mock(),
                settings_obj=self.settings,
            )

        self.assertEqual(context.exception.status_code, 422)
        self.assertEqual(context.exception.detail["code"], "image_model_not_found")
        generate.assert_not_called()

    def test_backend_timeout_maps_to_gateway_timeout(self):
        def timeout(*args, **kwargs):
            raise ImageClientError("image_timeout", "too slow")

        with self.assertRaises(HTTPException) as context:
            run_image_request(
                ImageGenerationRequest(prompt="refinery", seed=42),
                generate_image_fn=timeout,
                save_image_run_fn=Mock(),
                log_event_fn=Mock(),
                settings_obj=self.settings,
            )

        self.assertEqual(context.exception.status_code, 504)
        self.assertEqual(context.exception.detail["code"], "image_timeout")

    def test_model_listing_distinguishes_configured_and_available(self):
        response = list_image_models(
            list_available_models_fn=lambda **_: ["flux.safetensors", "other.safetensors"],
            settings_obj=self.settings,
        )

        self.assertEqual(response.status, "ok")
        self.assertTrue(response.items[0].configured)
        self.assertTrue(response.items[0].available)
        self.assertEqual(response.items[0].checkpoint, "flux.safetensors")
        self.assertEqual(response.items[0].label, "FLUX · flux.safetensors")
        self.assertFalse(response.items[1].configured)
        self.assertFalse(response.items[1].available)
        self.assertTrue(response.items[2].configured)
        self.assertFalse(response.items[2].available)

    def test_model_listing_reports_available_diffusers_model(self):
        response = list_image_models(
            list_available_models_fn=lambda **_: ["flux.safetensors", "anything-v5"],
            settings_obj=self.settings,
        )

        self.assertEqual(response.items[2].model, "anime")
        self.assertTrue(response.items[2].configured)
        self.assertTrue(response.items[2].available)

    def test_reference_is_uploaded_and_passed_to_controlled_workflow(self):
        captured = {}
        with tempfile.TemporaryDirectory() as directory:
            reference_path = Path(directory) / "reference.png"
            reference_path.write_bytes(b"validated upstream")

            def build_workflow(**kwargs):
                captured.update(kwargs)
                return {"1": {"class_type": "test"}}

            response = run_image_request(
                ImageGenerationRequest(prompt="portrait", model="flux", seed=42),
                reference_image_path=reference_path,
                upload_reference_fn=lambda path, **kwargs: "uploaded-reference.png",
                build_workflow_fn=build_workflow,
                generate_image_fn=lambda workflow, **kwargs: {"image_filename": "output.png"},
                save_image_run_fn=Mock(),
                log_event_fn=Mock(),
                settings_obj=self.settings,
            )

        self.assertEqual(response.status, "completed")
        self.assertEqual(captured["reference_image_name"], "uploaded-reference.png")


if __name__ == "__main__":
    unittest.main()
