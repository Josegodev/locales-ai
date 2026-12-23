import unittest

from app.image_workflows import build_image_workflow


class ImageWorkflowTests(unittest.TestCase):
    def test_runtime_parameters_are_inserted_into_controlled_nodes(self):
        workflow = build_image_workflow(
            model="flux",
            checkpoint="flux.safetensors",
            prompt="industrial refinery",
            negative_prompt="blur",
            width=1024,
            height=768,
            steps=25,
            cfg=None,
            seed=42,
            sampler=None,
            scheduler=None,
        )

        self.assertEqual(workflow["4"]["inputs"]["ckpt_name"], "flux.safetensors")
        self.assertEqual(workflow["5"]["inputs"]["width"], 1024)
        self.assertEqual(workflow["5"]["inputs"]["height"], 768)
        self.assertEqual(workflow["6"]["inputs"]["text"], "industrial refinery")
        self.assertEqual(workflow["7"]["inputs"]["text"], "blur")
        self.assertEqual(workflow["3"]["inputs"]["seed"], 42)
        self.assertEqual(workflow["3"]["inputs"]["cfg"], 1.0)
        self.assertEqual(workflow["9"]["inputs"]["filename_prefix"], "NUCLEO/flux")

    def test_anime_uses_the_controlled_diffusers_loader(self):
        workflow = build_image_workflow(
            model="anime",
            checkpoint="anything-v5",
            prompt="anime heroine at night",
            negative_prompt="blur",
            width=512,
            height=512,
            steps=25,
            cfg=None,
            seed=7,
            sampler=None,
            scheduler=None,
        )

        self.assertEqual(workflow["4"]["class_type"], "DiffusersLoader")
        self.assertEqual(workflow["4"]["inputs"], {"model_path": "anything-v5"})
        self.assertEqual(workflow["3"]["inputs"]["cfg"], 7.0)
        self.assertEqual(workflow["9"]["inputs"]["filename_prefix"], "NUCLEO/anime")

    def test_reference_image_uses_controlled_img2img_nodes(self):
        workflow = build_image_workflow(
            model="flux",
            checkpoint="flux.safetensors",
            prompt="same character in a cafe",
            negative_prompt="blur",
            width=768,
            height=1024,
            steps=25,
            cfg=None,
            seed=42,
            sampler=None,
            scheduler=None,
            reference_image_name="roleplay_reference_abc.png",
        )

        self.assertEqual(workflow["10"]["inputs"]["image"], "roleplay_reference_abc.png")
        self.assertEqual(workflow["11"]["inputs"]["width"], 768)
        self.assertEqual(workflow["3"]["inputs"]["latent_image"], ["12", 0])
        self.assertEqual(workflow["3"]["inputs"]["denoise"], 0.65)


if __name__ == "__main__":
    unittest.main()
