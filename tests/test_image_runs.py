import json
import tempfile
import unittest
from pathlib import Path

from app.observability.image_runs import save_image_run


class ImageRunsTests(unittest.TestCase):
    def test_image_metadata_is_persisted_without_binary_or_full_prompt(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            path = save_image_run(
                {
                    "trace_id": "trace-1",
                    "provider": "comfyui",
                    "model": "flux",
                    "prompt_preview": "short preview",
                    "seed": 42,
                    "width": 1024,
                    "height": 1024,
                    "steps": 25,
                    "status": "completed",
                    "generation_time_seconds": 8.42,
                    "output_filename": "flux_00001_.png",
                },
                path=Path(tmpdir),
            )

            payload = json.loads(path.read_text(encoding="utf-8"))

        self.assertEqual(payload["output_filename"], "flux_00001_.png")
        self.assertEqual(payload["prompt_preview"], "short preview")
        self.assertNotIn("image", payload)
        self.assertNotIn("image_base64", payload)


if __name__ == "__main__":
    unittest.main()
