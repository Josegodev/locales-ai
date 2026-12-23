import subprocess
import unittest
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[1]
LAUNCHER = REPO_ROOT / "scripts" / "nucleochat"


class NucleoChatLauncherContractTests(unittest.TestCase):
    def test_launcher_has_valid_bash_syntax(self):
        result = subprocess.run(
            ["bash", "-n", str(LAUNCHER)],
            capture_output=True,
            text=True,
            check=False,
        )

        self.assertEqual(result.returncode, 0, result.stderr)

    def test_help_documents_the_single_command_and_status_check(self):
        result = subprocess.run(
            ["bash", str(LAUNCHER), "--help"],
            capture_output=True,
            text=True,
            check=False,
        )

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("nucleochat --check", result.stdout)
        self.assertIn("http://127.0.0.1:3000", result.stdout)
        self.assertIn("Ctrl+C", result.stdout)

    def test_launcher_keeps_process_ownership_explicit(self):
        source = LAUNCHER.read_text(encoding="utf-8")

        self.assertIn('register_process "$pid" "Ollama"', source)
        self.assertIn('register_process "$pid" "ComfyUI"', source)
        self.assertIn('register_process "$pid" "Backend NUCLEO"', source)
        self.assertIn('register_process "$pid" "Frontend"', source)
        self.assertIn('pid="${owned_pids[$index]}"', source)
        self.assertIn('kill "$pid"', source)

    def test_launcher_exposes_only_frontend_and_backend_to_the_lan(self):
        source = LAUNCHER.read_text(encoding="utf-8")

        self.assertIn("uvicorn app.main:app --host 0.0.0.0 --port 8000", source)
        self.assertIn("--bind 0.0.0.0", source)
        self.assertIn("main.py --listen 127.0.0.1 --port 8188", source)
        self.assertIn("http://<IP-LAN>:3000", source)
        self.assertNotRegex(source, r"192\.168\.\d+\.\d+|/home/")


if __name__ == "__main__":
    unittest.main()
