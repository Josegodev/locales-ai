# LOCALES — NúcleoChat

LOCALES is a Python chat application with a Linux desktop, a static web client and a FastAPI backend. Chat can run independently of [NUCLEO](https://github.com/Josegodev/nucleo-runtime). When you enable the desktop integration, you can inspect a NUCLEO project, ask a local model about a Python file and review a small edit before accepting or rejecting it.

**Start with the [offline demo](#offline-editing-demo)** to see what happens when another editor changes the file after review. The demo runs the real client and server against temporary files. It needs no GPU, model downloads, API keys or external services.

| Local chat | Read-only analysis | Proposed change |
| --- | --- | --- |
| [![Desktop chat with a synthetic question](docs/screenshots/chat.png)](docs/screenshots/chat.png) | [![Read-only review with editing disabled](docs/screenshots/read.png)](docs/screenshots/read.png) | [![A one-line diff awaiting confirmation](docs/screenshots/edit.png)](docs/screenshots/edit.png) |

These captures show the actual Tk desktop running against a temporary project and simulated Ollama responses. Select an image to inspect the controls.

## Architecture

```mermaid
flowchart LR
    Web[Static web client] --> API[FastAPI on port 8000]
    Desktop[Linux desktop] --> API
    API --> Service[ChatService]
    Service --> Runtime[Chat runtime]
    Runtime --> Provider[Ollama or OpenAI]
    Runtime --> Runs[Local chat records]
    Runtime -. optional retrieval .-> RAG[SQLite or HTTP]
    Desktop -. optional tasks .-> Client[NucleoClient]
    Client --> N[NUCLEO on port 8010]
    N --> Inventory[Approved inventory]
    Inventory --> Review[Single-file review]
    Review --> Local[Local Ollama]
    Review --> Gate[Policy and confirmation]
    Gate --> File[Selected source file]
```

[ChatService](app/chat/service.py) passes configured dependencies to the [chat runtime](app/chat_runtime.py). The runtime combines conversation context, optional document retrieval and a provider response. The [desktop client](nucleo_client.py) sends inventory and code requests directly to NUCLEO over loopback HTTP. A chat response cannot authorize a source edit.

[Explore the project history and design decisions](docs/PROJECT_EVOLUTION.md)

## Install and test

For the optional editing demo, clone both projects under one parent directory. The folder names let the launcher locate its sibling. For chat alone, skip the second clone.

```bash
git clone https://github.com/Josegodev/locales-ai.git LOCALES
git clone https://github.com/Josegodev/nucleo-runtime.git NUCLEO
cd LOCALES
```

Use Linux with Python 3.12, `venv`, Bash, GNU `readlink`, `curl` and Tk bindings for Python. On Debian-based systems the Python packages typically include `python3-venv` and `python3-tk`. The desktop window requires a graphical session. The tests and the demo can run headlessly.

From the LOCALES root, create a dedicated environment. Use [requirements.txt](requirements.txt) for the application alone. The following development setup includes those packages, pytest, Ruff and watchfiles.

```bash
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements-dev.txt
python -m pip check
python -m pytest -q
```

The tests exercise the chat contracts, provider selection, retrieval, trace records, evaluation rules, launch scripts and review controls without real inference. A local `.env` is optional. Start with the settings in [.env.example](.env.example) and keep your own credentials and data out of Git.

[Continuous integration](.github/workflows/ci.yml) defines an offline job for Python 3.12 and a container health check. The separate editing job runs only on manual dispatch with `nucleo_sha`, the full 40-character commit ID of a compatible NUCLEO revision.

## Offline editing demo

Place compatible checkouts named `LOCALES/` and `NUCLEO/` side by side. NUCLEO must include `app/services/code_review.py` and the `inventory.v1` and `code.v1` routes. Each project uses its own interpreter and dependencies. From LOCALES, after installing the environment above, run the following for a fresh sibling checkout.

```bash
python3.12 -m venv ../NUCLEO/.venv
../NUCLEO/.venv/bin/python -m pip install -r ../NUCLEO/requirements.txt
.venv/bin/python -B -m examples.demo_locales
```

If NUCLEO already has its own environment, only the last command is needed. Set `NUCLEO_PYTHON` to an absolute interpreter path for an alternative environment.

[The demo](examples/demo_locales.py) starts a separate Uvicorn process on a temporary loopback port. It simulates Ollama responses and scripts the user's decisions. It checks five outcomes.

1. An approved inventory lets the client request analysis of a synthetic `tests/test_sum.py`.
2. The server rejects a model response containing `path` and `approved` control fields.
3. The displayed diff changes `2 + 2 == 5` to `2 + 2 == 4`. Rejecting it preserves the source.
4. Approving a fresh proposal applies exactly that change. The demo verifies the backup, event order and content hashes.
5. A later proposal returns `CONFLICT` after an intervening edit. Both the newer content and the other file survive.

The demo checks the response and the files on disk. A failed check exits with a nonzero status. The temporary server, state and synthetic inventory are discarded after the run.

## Chat and web UI

Start the backend from the LOCALES root.

```bash
.venv/bin/python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

In another terminal, confirm that the API is reachable and serve the frontend.

```bash
curl -fsS http://127.0.0.1:8000/health
python3.12 -m http.server 3000 --bind 127.0.0.1 --directory frontend
```

Open [NúcleoChat](http://127.0.0.1:3000) or the [interactive API reference](http://127.0.0.1:8000/docs). Health reports that the API responds. Provider availability is a separate check.

- **Ollama** — Start a local Ollama service with a text model already installed. Use `ollama list` and `GET /api/models/chat` to inspect available names. Set `OLLAMA_MODEL` to an exact installed tag and `OLLAMA_BASE_URL` to the service URL, which defaults to `http://127.0.0.1:11434`. The desktop offers Ollama models only. The gateway also accepts `conversation_id` and `conversation_window` for context. The default window is zero, with a maximum of 20 messages.
- **OpenAI** — The backend accepts a separate [list of model IDs](app/adapters/openai_client.py) and requires `OPENAI_API_KEY` for live calls. Selecting this provider sends data off the machine and may incur charges. The catalog queries Ollama before listing OpenAI options. Model IDs in configuration or tests do not establish service availability.
- **Retrieval** — For a first chat use `use_rag=false`. Retrieval-augmented generation (RAG) adds matching document passages to the request. Configure a populated SQLite database with `DOCUMENTS_DB_PATH`, or set `USE_REMOTE_RAG=true` and `RAG_SERVICE_URL` for HTTP retrieval. The data corpus is separate. The optional PDF ingestion script also requires `pymupdf4llm`, which is outside the chat dependencies. A documentary question with insufficient evidence can return `safe_refusal`.
- **Other features** — `/creardoc` writes Markdown under `outputs/documents/`. The optional `/imagen` and `/anime` commands need a separate ComfyUI service and configured model files. [RolChat](docs/ROLCHAT_V0.1.md) uses separate routes and storage. [Telegram](docs/archive/telegram_legacy_runtime.md) is historical.

Keep the default `CHAT_AUTH_MODE=local_open` on a trusted local machine. The desktop chat client expects that local mode. If you require bearer authentication for chat, configure `CHAT_AUTH_MODE=bearer_required` and a private `JOSE_DEV_TOKEN` on the backend, and use a client that sends the token. Never embed credentials in static web files. Check each route and network binding separately before exposing any service.

### Optional Docker API

The [API image](Dockerfile) packages the gateway, retrieval code, roleplay schema and evaluation inputs. Build from the LOCALES root. This example maps the API to a different host port so it can run alongside the desktop.

```bash
docker build -t locales-api:local .
docker run --rm -p 127.0.0.1:8080:8000 locales-api:local
```

Check `curl -fsS http://127.0.0.1:8080/health` in another terminal. Container state is temporary with this command. Inference still requires a provider reachable from the container. [Development Compose](docker-compose.dev.yml) adds the frontend, retrieval service and bind mounts for local sources and data. It reads `.env.dev.example` and mounts the checkout. Review host port bindings and local data before starting the stack.

<a name="aplicación-de-escritorio-linux"></a>

## Linux desktop

Run `./scripts/locales-run` from the repository root. To use `locales-run` from another directory, install a symlink once if that name is free and ensure `$HOME/.local/bin` is on your `PATH`.

```bash
mkdir -p "$HOME/.local/bin"
ln -s "$PWD/scripts/locales-run" "$HOME/.local/bin/locales-run"
```

| Command | Desktop capabilities | Requirements |
| --- | --- | --- |
| `locales-run` | Local chat and resource monitor | LOCALES and Ollama for inference |
| `locales-run --nucleo` | Also prepare or discard a read-only inventory, approve it and analyze eligible files | Sibling NUCLEO and a reader or admin key |
| `locales-run --nucleo --editar` | Also propose a bounded change, inspect its diff and confirm or reject it | Managed NUCLEO session and admin key for edits |

[The launcher](scripts/locales-run) starts or reuses the LOCALES backend on port 8000. It can also use an optional sibling LocalEsp service on 8001. By default, NUCLEO tasks are off. The managed integration starts a single NUCLEO worker on `127.0.0.1:8010` and creates a temporary code session. If the sibling is unavailable or 8010 is occupied, the launcher keeps chat available. The [Spanish inventory guide](docs/LOCALES_NUCLEO_INTEGRATION.md) also covers a separately managed inventory server.

### Configure the managed session

NUCLEO reads `NUCLEO_READER_KEY` and `NUCLEO_ADMIN_KEY` at startup. Omit a key to disable that profile. If both are enabled, they must differ. The client must present a matching `NUCLEO_API_KEY` or enter it at the hidden prompt. Use environment variables in the launching shell. The LOCALES backend's `.env` does not configure the launcher.

For a one-session setup on your own machine, run **one** of these Bash blocks from LOCALES. Each generates a fresh key without printing or saving it. The subshell keeps the key out of your next command. Keep shell tracing disabled when handling credentials.

```bash
# Read-only session
(
  unset NUCLEO_ADMIN_KEY key
  key=$(.venv/bin/python -I -c 'import secrets; print(secrets.token_hex(32))') || exit 1
  NUCLEO_READER_KEY="$key" NUCLEO_API_KEY="$key" ./scripts/locales-run --nucleo
)
```

```bash
# Editing session. Use a disposable checkout when learning the controls.
(
  unset NUCLEO_READER_KEY key
  key=$(.venv/bin/python -I -c 'import secrets; print(secrets.token_hex(32))') || exit 1
  NUCLEO_ADMIN_KEY="$key" NUCLEO_API_KEY="$key" ./scripts/locales-run --nucleo --editar
)
```

### Review one file

In **Tareas NUCLEO**, check the root and depth, prepare the inventory, then approve it. Inventory lists relative names and sizes and needs no model. In **Archivos**, select an eligible Python file and click **Revisar código**. Analysis sends the selected source to Ollama on `127.0.0.1:11434`. NUCLEO requires local GGUF weights with completion capability. The [earlier desktop validation](docs/REVISION_CODIGO.md) reports using `qwen2.5-coder:7b`. The offline demo verifies behavior with simulated responses.

In editing mode, use **Proponer cambio** and review the diff. Choose **Descartar** to reject it or **Aplicar cambio** and confirm the filename. Proposals expire after five minutes. If a response is lost, use **Consultar estado** before doing anything else. An accepted edit changes the real checkout. Inspect the result and run its tests yourself. [ADR 006](docs/decisions/006-supervised-editing.md) explains the limits, recovery behavior and permission checks.

## Observability and evaluation

A `trace_id` links a chat response to its saved run when persistence succeeds. [Run storage](app/observability/chat_runs.py) defaults to `CHAT_RUNS/`. [Chat statistics](app/chat_runs/metrics.py) at `GET /api/chat-runs/stats` include error and fallback rates, latency percentiles and retrieval hit rate among RAG requests. Throughput uses output tokens per second when available, including derivation from Ollama's generation duration. Provider metrics can be missing. Chat traces, evaluation outputs, generated documents, source backups and local databases can contain sensitive data. Keep them private.

For deterministic checks run `python -m pytest -q tests/test_chat_eval_runner.py tests/test_chat_eval_foundation.py` in the activated environment. For **optional live evaluation**, inspect the [case](evals/cases/chat_cases.json) and [baseline](evals/baselines/chat_baseline.json) first. The supplied case expects `granite4.1:8b` and indexed evidence. A clean checkout lacks those resources. With the local backend and matching resources ready, run the following.

```bash
python -m scripts.run_chat_evals --base-url http://127.0.0.1:8000
```

[The evaluator](app/chat_eval_runner.py) checks status, retrieval state, expected filenames, minimum passage count and required or forbidden terms. It writes results to `evals/runs/`. An allowed provider error can satisfy a case, so read the error count alongside the pass rate. These checks cover response contracts and observable regressions. They do not measure semantic accuracy or human preference.

## Limitations and roadmap

| Current limitation | Proposed change and dependency | Risk and acceptance check |
| --- | --- | --- |
| Pending code reviews live in one NUCLEO process. A restart loses the active session. | Use the server's event and backup format to display a read-only recovery summary. | Stale records must never authorize edits. Restart after a lost response and verify the outcome or mark it unknown without resubmitting. |
| Live chat evaluation depends on a preloaded document and model. | Build a synthetic corpus from the existing SQLite schema and record the selected model with each evaluation. | A narrow fixture can hide regressions. An empty index must refuse a documentary answer and a populated index must cite the expected passage. |
| Two chat-run APIs expose different views of saved records. | Exercise `/api/chat/runs` and `/api/chat-runs` against the same versioned fixture. | Preserve existing client fields. A malformed record must leave valid traces visible and both views must agree on shared fields. |

See the [Spanish implementation notes](docs/README.es.md) for additional background and operating details.
