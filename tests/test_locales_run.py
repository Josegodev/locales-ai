import os
import shutil
import subprocess
from pathlib import Path


LAUNCHER = Path(__file__).resolve().parents[1] / "scripts" / "locales-run"


def _executable(path, body):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("#!/bin/sh\n" + body + "\n", encoding="utf-8")
    path.chmod(0o755)


def _launch(tmp_path, *, service="nucleochat", localesp=False, tasks=False, key="", managed=False, edit=False):
    repo = tmp_path / "LOCALES"
    launcher = repo / "scripts" / "locales-run"
    launcher.parent.mkdir(parents=True)
    shutil.copy(LAUNCHER, launcher)
    # Never invoke the real desktop if the absolute installation path returns.
    assert str(LAUNCHER.parents[1]) not in launcher.read_text(encoding="utf-8")
    (repo / "desktop_app.py").touch()
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    (bin_dir / "locales-run").symlink_to(launcher)

    _executable(
        bin_dir / "curl",
        """
[ -z "$NUCLEO_ADMIN_KEY$NUCLEO_READER_KEY$NUCLEO_API_KEY" ] || exit 1
for arg do
    case "$arg" in
        http://127.0.0.1:8010/*)
            touch "$XDG_RUNTIME_DIR/contacted-nucleo"
            [ -f "$XDG_RUNTIME_DIR/nucleo-ready" ] || exit 7
            echo '{"service":"nucleo"}'; exit 0 ;;
        http://127.0.0.1:8000/) printf '{"service":"%s","status":"ok"}' "$SERVICE"; exit 0 ;;
        http://127.0.0.1:8001/openapi.json)
            [ "$HAS_LOCALESP" = true ] || exit 7
            echo '{"info":{"title":"LocalEsp"}}'; exit 0 ;;
    esac
done
exit 7
""",
    )
    _executable(
        repo / ".venv/bin/python",
        """
[ -z "$NUCLEO_ADMIN_KEY$NUCLEO_READER_KEY" ] || exit 1
if [ "$1" = -I ]; then exec python3 "$@"; fi
echo "GUI $PWD $* $LOCALESP_ENABLED"
echo "TASKS ${NUCLEO_TASKS_ENABLED:-0}"
echo "EDIT ${NUCLEO_EDIT_ENABLED:-0} ${#NUCLEO_CODE_SESSION}"
""",
    )
    if managed:
        module = tmp_path / "NUCLEO/app/api/routes/inventory.py"
        module.parent.mkdir(parents=True)
        module.touch()
        _executable(
            tmp_path / "NUCLEO/.venv/bin/python",
            """
[ "$NUCLEO_ADMIN_KEY" = admin-server-key ] || exit 1
[ "$NUCLEO_READER_KEY" = reader-server-key ] || exit 1
[ -z "$NUCLEO_API_KEY" ] && [ "${#NUCLEO_CODE_SESSION}" -eq 64 ] || exit 1
echo "$NUCLEO_EDIT_ENABLED" > "$XDG_RUNTIME_DIR/nucleo-ready"
exec sleep 10
""",
        )
    unexpected_start = 'touch "$XDG_RUNTIME_DIR/uvicorn-started"; exit 1'
    _executable(repo / ".venv/bin/uvicorn", unexpected_start)
    if localesp:
        _executable(tmp_path / "LocalEsp/.venv/bin/uvicorn", unexpected_start)

    args = ["locales-run", "--nucleo"] if tasks else ["locales-run"]
    if edit:
        args.append("--editar")
    result = subprocess.run(
        args,
        cwd=tmp_path,
        env={
            "PATH": f"{bin_dir}{os.pathsep}{os.defpath}",
            "XDG_RUNTIME_DIR": str(tmp_path),
            "XDG_STATE_HOME": str(tmp_path / "state"),
            "NUCLEO_EDIT_ENABLED": "1",
            "SERVICE": service,
            "HAS_LOCALESP": str(localesp).lower(),
            "NUCLEO_API_KEY": key,
            "NUCLEO_ADMIN_KEY": "admin-server-key",
            "NUCLEO_READER_KEY": "reader-server-key",
        },
        capture_output=True,
        text=True,
        timeout=5,
    )
    for server_key in ("admin-server-key", "reader-server-key"):
        assert server_key not in result.stdout + result.stderr
    assert not (tmp_path / "uvicorn-started").exists()
    assert (tmp_path / "contacted-nucleo").exists() == managed
    return result


def test_code_editing_requires_explicit_launcher_option(tmp_path):
    for edit in (False, True):
        case = tmp_path / str(edit)
        result = _launch(case, tasks=True, key="test-only-secret", managed=True, edit=edit)
        assert result.returncode == 0, result.stderr
        assert "test-only-secret" not in result.stdout + result.stderr
        assert f"EDIT {int(edit)} 64" in result.stdout
        assert (case / "nucleo-ready").read_text().strip() == str(int(edit))


def test_starts_desktop_without_localesp(tmp_path):
    result = _launch(tmp_path)
    assert result.returncode == 0, result.stderr
    assert "Aviso" in result.stderr and "LocalEsp" in result.stderr
    assert "TASKS 0" in result.stdout
    assert (
        f"GUI {tmp_path / 'LOCALES'} desktop_app.py false" in result.stdout.splitlines()
    )


def test_missing_nucleo_keeps_chat_and_never_prints_key(tmp_path):
    result = _launch(tmp_path, tasks=True, key="test-only-secret")
    assert result.returncode == 0
    assert "falta NUCLEO" in result.stderr
    assert "test-only-secret" not in result.stdout + result.stderr
    assert "TASKS 0" in result.stdout


def test_missing_token_does_not_start_inventory(tmp_path):
    result = _launch(tmp_path, tasks=True)
    assert result.returncode == 0
    assert "NUCLEO_API_KEY" in result.stderr and "TASKS 0" in result.stdout


def test_rejects_another_service_on_nucleo_port(tmp_path):
    result = _launch(tmp_path, service="nucleo")
    assert result.returncode != 0
    assert "8000" in result.stderr
    assert "GUI " not in result.stdout


def test_reuses_running_nucleo_and_localesp(tmp_path):
    result = _launch(tmp_path, localesp=True)
    assert result.returncode == 0, result.stderr
    assert (
        f"GUI {tmp_path / 'LOCALES'} desktop_app.py true" in result.stdout.splitlines()
    )

def test_rejects_unrecognized_modes_before_starting_services():
    for flags in (["--editar"], ["--nucleo", "--edit"], ["--nucleo", "--editar", "extra"]):
        result = subprocess.run(
            [str(LAUNCHER), *flags], env={"PATH": os.defpath},
            capture_output=True, text=True, timeout=3,
        )
        assert result.returncode == 2
        assert "locales-run [--nucleo [--editar]]" in result.stderr
