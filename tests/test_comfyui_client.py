import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock

import requests

from app.adapters.comfyui_client import (
    generate_image,
    get_output_image,
    health,
    list_available_models,
    queue_prompt,
    upload_input_image,
)
from app.config import Settings
from app.image_errors import ImageClientError


def _response(
    status_code: int,
    payload=None,
    *,
    json_error: Exception | None = None,
    content: bytes = b"",
    headers: dict | None = None,
) -> Mock:
    response = Mock(status_code=status_code)
    response.content = content
    response.headers = headers or {}
    if json_error is not None:
        response.json.side_effect = json_error
    else:
        response.json.return_value = payload
    return response


class ComfyUIClientTests(unittest.TestCase):
    def setUp(self):
        self.settings = Settings(
            _env_file=None,
            comfyui_base_url="http://127.0.0.1:8188/",
            comfyui_timeout_seconds=2,
        )

    def test_health_reports_backend_offline(self):
        requests_module = Mock()
        requests_module.get.side_effect = requests.exceptions.ConnectionError("offline")

        with self.assertRaises(ImageClientError) as context:
            health(requests_module=requests_module, settings_obj=self.settings)

        self.assertEqual(context.exception.code, "image_backend_unavailable")

    def test_queue_prompt_reports_timeout(self):
        requests_module = Mock()
        requests_module.post.side_effect = requests.exceptions.Timeout("slow")

        with self.assertRaises(ImageClientError) as context:
            queue_prompt({"1": {}}, requests_module=requests_module, settings_obj=self.settings)

        self.assertEqual(context.exception.code, "image_timeout")

    def test_empty_workflow_is_rejected_before_http(self):
        requests_module = Mock()

        with self.assertRaises(ImageClientError) as context:
            queue_prompt({}, requests_module=requests_module, settings_obj=self.settings)

        self.assertEqual(context.exception.code, "image_invalid_workflow")
        requests_module.post.assert_not_called()

    def test_backend_workflow_error_is_typed(self):
        requests_module = Mock()
        requests_module.post.return_value = _response(
            400,
            {"error": {"message": "invalid node graph"}},
        )

        with self.assertRaises(ImageClientError) as context:
            queue_prompt({"1": {}}, requests_module=requests_module, settings_obj=self.settings)

        self.assertEqual(context.exception.code, "image_invalid_workflow")

    def test_generate_image_returns_safe_filename_after_completion(self):
        requests_module = Mock()
        requests_module.post.return_value = _response(200, {"prompt_id": "prompt-1"})
        requests_module.get.return_value = _response(
            200,
            {
                "prompt-1": {
                    "status": {"status_str": "success", "completed": True},
                    "outputs": {
                        "9": {
                            "images": [
                                {"filename": "flux_00001_.png", "subfolder": "NUCLEO", "type": "output"}
                            ]
                        }
                    },
                }
            },
        )

        result = generate_image(
            {"3": {"class_type": "KSampler"}},
            requests_module=requests_module,
            settings_obj=self.settings,
            sleep_fn=lambda _: None,
        )

        self.assertEqual(result["prompt_id"], "prompt-1")
        self.assertEqual(result["image_filename"], "flux_00001_.png")

    def test_generation_error_is_typed(self):
        requests_module = Mock()
        requests_module.post.return_value = _response(200, {"prompt_id": "prompt-2"})
        requests_module.get.return_value = _response(
            200,
            {
                "prompt-2": {
                    "status": {"status_str": "error", "completed": True},
                    "outputs": {},
                }
            },
        )

        with self.assertRaises(ImageClientError) as context:
            generate_image(
                {"3": {"class_type": "KSampler"}},
                requests_module=requests_module,
                settings_obj=self.settings,
            )

        self.assertEqual(context.exception.code, "image_generation_failed")

    def test_reference_upload_uses_controlled_name_and_input_namespace(self):
        requests_module = Mock()
        requests_module.post.return_value = _response(200, {})
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "user filename.png"
            path.write_bytes(b"png bytes validated by roleplay")
            uploaded = upload_input_image(
                path,
                requests_module=requests_module,
                settings_obj=self.settings,
            )

        self.assertRegex(uploaded, r"^roleplay_reference_[a-f0-9]{16}\.png$")
        call = requests_module.post.call_args
        self.assertEqual(call.kwargs["data"], {"type": "input", "overwrite": "true"})
        self.assertEqual(call.kwargs["files"]["image"][0], uploaded)

    def test_malformed_response_is_typed(self):
        requests_module = Mock()
        requests_module.post.return_value = _response(200, json_error=ValueError("bad json"))

        with self.assertRaises(ImageClientError) as context:
            queue_prompt({"1": {}}, requests_module=requests_module, settings_obj=self.settings)

        self.assertEqual(context.exception.code, "image_invalid_response")

    def test_available_models_reads_checkpoint_catalog(self):
        requests_module = Mock()
        requests_module.get.side_effect = [
            _response(
                200,
                {
                    "CheckpointLoaderSimple": {
                        "input": {
                            "required": {
                                "ckpt_name": [["sdxl.safetensors", "flux.safetensors"]]
                            }
                        }
                    }
                },
            ),
            _response(
                200,
                {
                    "DiffusersLoader": {
                        "input": {"required": {"model_path": [["anything-v5"]]}}
                    }
                },
            ),
        ]

        models = list_available_models(requests_module=requests_module, settings_obj=self.settings)

        self.assertEqual(models, ["anything-v5", "flux.safetensors", "sdxl.safetensors"])

    def test_get_output_image_uses_controlled_comfyui_namespace(self):
        requests_module = Mock()
        requests_module.get.return_value = _response(
            200,
            content=b"png-bytes",
            headers={"content-type": "image/png"},
        )

        result = get_output_image(
            "flux_00001_.png",
            requests_module=requests_module,
            settings_obj=self.settings,
        )

        self.assertEqual(result, {"content": b"png-bytes", "media_type": "image/png"})
        self.assertEqual(
            requests_module.get.call_args.kwargs["params"],
            {"filename": "flux_00001_.png", "subfolder": "NUCLEO", "type": "output"},
        )

    def test_get_output_image_rejects_path_traversal_before_http(self):
        requests_module = Mock()

        with self.assertRaises(ImageClientError) as context:
            get_output_image(
                "../../etc/passwd.png",
                requests_module=requests_module,
                settings_obj=self.settings,
            )

        self.assertEqual(context.exception.code, "image_invalid_filename")
        requests_module.get.assert_not_called()


if __name__ == "__main__":
    unittest.main()
