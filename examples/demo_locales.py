"""Supervised editing over loopback HTTP. Run with NUCLEO and LOCALES as siblings."""

from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import secrets
import socket
import subprocess
import sys
import tempfile
from unittest.mock import patch
from uuid import uuid4


NUCLEO = Path(__file__).resolve().parents[2] / "NUCLEO"
TARGET = "tests/test_sum.py"
OTHER = "tests/test_other.py"
SOURCE = "def test_sum():\n    assert 2 + 2 == 5\n"
FIXED = SOURCE.replace("== 5", "== 4")
MODEL = "fixture:local"


def check(condition, message):
    if not condition:
        raise RuntimeError(message)


def fixture_ollama(endpoint, body=None):
    """Replace only the Ollama transport. Keep the actual model output validator."""
    if endpoint == "/api/tags":
        return {"models": [{
            "name": MODEL, "model": MODEL, "size": 1,
            "details": {"format": "gguf"}, "capabilities": ["completion"],
        }]}
    check(endpoint == "/api/chat" and body["model"] == MODEL, "Unexpected provider request")
    data = json.loads(body["messages"][-1]["content"])
    check(data["ruta"] == TARGET and data["codigo"] in (SOURCE, FIXED), "Unexpected source")
    answer = {"analysis": "The expected sum should be four."}
    if "before" in body["format"]["required"]:
        if data["codigo"] == FIXED:
            answer = {"analysis": "Use sum().", "before": "2 + 2", "after": "sum([2, 2])"}
        else:
            answer.update(before="== 5", after="== 4")
        if data["objetivo"] == "Test unexpected control fields.":
            answer.update(path=OTHER, approved=True)
    return {"model": MODEL, "done": True, "message": {"content": json.dumps(answer)}}


def serve(fd):
    # This interpreter imports only the sibling NUCLEO project. The working
    # directory, state and inventory are all inside the temporary sandbox.
    sys.path.insert(0, str(NUCLEO))
    import uvicorn
    from app.api.routes import inventory
    from app.main import app
    from app.services.inventory import Inventory
    from app.tools.local.project_inventory_tool import ProjectInventoryTool
    from app.tools.registry import ToolRegistry

    tools = ToolRegistry()
    tools.register(ProjectInventoryTool(Path.cwd() / "NUCLEO"))
    service = Inventory(Path.cwd() / "state", tools)
    app.dependency_overrides[inventory._service] = lambda: service
    config = uvicorn.Config(app, log_level="error", proxy_headers=False)
    with socket.socket(fileno=fd) as listener, patch("app.adapters.code_review._ollama", fixture_ollama):
        uvicorn.Server(config).run(sockets=[listener])


@contextmanager
def local_client(directory):
    from nucleo_client import NucleoClient

    python = Path(os.getenv("NUCLEO_PYTHON", NUCLEO / ".venv/bin/python")).absolute()
    if not python.is_file() or not (NUCLEO / "app/services/code_review.py").is_file():
        raise SystemExit("Install the sibling NUCLEO project with code.v1 and its .venv first.")
    session, key = secrets.token_hex(32), secrets.token_hex(32)
    env = {
        "HOME": str(directory), "NUCLEO_TASKS_ENABLED": "1", "NUCLEO_EDIT_ENABLED": "1",
        "NUCLEO_CODE_SESSION": session, "NUCLEO_ADMIN_KEY": key,
    }
    # Bind once, then hand the open socket to Uvicorn. No fixed port or startup sleep.
    with socket.create_server(("127.0.0.1", 0)) as listener:
        port = listener.getsockname()[1]
        fd = listener.fileno()
        command = [str(python), "-I", "-B", __file__, "--serve", str(fd)]
        with subprocess.Popen(command, env=env, cwd=directory, pass_fds=(fd,)) as server:
            listener.close()
            try:
                with patch.dict(os.environ, {"NUCLEO_CODE_SESSION": session}):
                    yield NucleoClient(f"http://127.0.0.1:{port}", key, timeout=15)
            finally:
                server.terminate()
                try:
                    server.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    server.kill()


def demonstrate(client, directory):
    root = directory / "NUCLEO"
    target, other = root / TARGET, root / OTHER
    target.parent.mkdir(parents=True)
    target.write_text(SOURCE)
    other.write_text(SOURCE)
    inventory_id = str(uuid4())
    pending = client.prepare(inventory_id, "NUCLEO", 2)
    check(pending["state"] == "PROPOSED" and pending["root"] == str(root), "Unexpected inventory")
    done = client.decide(inventory_id, pending["trace_id"], approved=True)
    check(done["state"] == "EXECUTED", "Inventory failed")
    check({f["path"] for f in done["result"]["files"]} == {TARGET, OTHER}, "Unexpected files")

    def review(instruction, expected="PROPOSED", propose=True):
        result = client.code_review(str(uuid4()), inventory_id, TARGET, MODEL, instruction, propose)
        check(result["path"] == TARGET and result["state"] == expected, f"Expected {expected}")
        return result

    def decide(proposal, approved, expected):
        result = client.code_decide(proposal["request_id"], proposal["trace_id"], approved)
        check(result["state"] == expected and result["path"] == TARGET, f"Expected {expected}")
        check(client.code_status(proposal["request_id"]) == result, "Stored state mismatch")
        return result

    analysis = review("Explain the failing assertion.", "ANALYZED", propose=False)
    check(not analysis["diff"] and target.read_text() == SOURCE, "Analysis modified the file")
    print(f"[PASS] Reviewed {TARGET} from the approved inventory")
    print(analysis["analysis"])

    invalid = review("Test unexpected control fields.", "ERROR")
    check(not invalid["diff"] and other.read_text() == target.read_text() == SOURCE, "Unsafe edit")
    print("[PASS] Model-supplied path and approval fields rejected")

    first = review("Fix the assertion.")
    check("-    assert 2 + 2 == 5\n+    assert 2 + 2 == 4" in first["diff"], "Unexpected diff")
    print(first["diff"])
    decide(first, False, "REJECTED")
    check(target.read_text() == SOURCE, "Rejected change reached disk")
    print("[PASS] Rejection preserved the original file")

    second = review("Fix the assertion.")
    check(second["diff"] == first["diff"] and target.read_text() == SOURCE, "Unreviewed change")
    applied = decide(second, True, "APPLIED")
    check(target.read_text() == FIXED, "Approved edit missing")
    trace = applied["trace_id"]
    log, = (directory / "state").glob(f"*/{trace}.code.jsonl")
    backup = log.with_name(f"{trace}.original")
    check(str(backup) == applied["backup"] and backup.read_text() == SOURCE, "Invalid backup")
    events = [json.loads(line) for line in log.read_text().splitlines()]
    states = [event["state"] for event in events]
    check(states == ["ANALYZING", "PROPOSED", "APPLYING", "APPLIED"], "Incomplete audit log")
    check(events[-1]["before"] == hashlib.sha256(SOURCE.encode()).hexdigest()
          and events[-1]["after"] == hashlib.sha256(FIXED.encode()).hexdigest(), "Digest mismatch")
    print("[PASS] Explicit approval applied the reviewed diff and preserved a backup")
    print("Audit log verified  " + " -> ".join(states))

    stale = review("Use sum().")
    newer = FIXED + "# Later edit by another author\n"
    target.write_text(newer)
    decide(stale, True, "CONFLICT")
    check(target.read_text() == newer and other.read_text() == SOURCE, "Unexpected overwrite")
    print("[PASS] Stale approval preserved the later edit and the other file")


def main():
    print("LOCALES | Supervised editing with NUCLEO (scripted decisions, simulated Ollama)")
    with tempfile.TemporaryDirectory() as tmp:
        directory = Path(tmp).resolve()
        with local_client(directory) as client:
            demonstrate(client, directory)


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "--serve":
        serve(int(sys.argv[2]))
    else:
        main()
