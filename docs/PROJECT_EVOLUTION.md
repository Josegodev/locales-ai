# How LOCALES evolved

An early document command and the current desktop editor share a design question. If a model returns text that looks like an instruction to write a file, who decides where it goes? The first command validated the destination before generation. Today the desktop displays a proposed change and NUCLEO checks the approved file again before writing.

## What the history shows

Dates below come from the linked commits. The explanations are a retrospective reading of the changes and their tests. A test added in a commit records an expectation. It does not establish that the full suite passed on that date.

### 6–8 May 2026 · Document commands and observable model calls

The [initial document runtime](https://github.com/Josegodev/locales-ai/commit/b6e081108aecb51934b834ad765cbe28681cbee0) accepted commands through Telegram. Its tests rejected invalid filenames before calling the model and checked that a failed generation never reached the writer. A response formatted as JSON still counted as document content.

An [Ollama adapter and evaluation cases](https://github.com/Josegodev/locales-ai/commit/2f56efa83be3ffeea9121a1a29bb69ee587922aa) made provider failures and missing timing data observable. The runner compared outputs against expected terms and a saved baseline. These checks could flag a changed answer without settling its factual accuracy.

### 9–11 May · Which documents can support an answer?

A search can find a plausible passage in the wrong document. The [retrieval changes](https://github.com/Josegodev/locales-ai/commit/edd86a8a8d968aabe8eef12cfc2ff92bbfbf2911) carried an explicit list of permitted sources through the search paths. An unmatched list had to yield no evidence. The [HTTP retrieval tests](https://github.com/Josegodev/locales-ai/commit/f84505004d1ad5ca6939b7ac0bd240233e237349) exercised the same restriction across the service boundary.

An empty result could also indicate a setup problem. [SQLite checks](https://github.com/Josegodev/locales-ai/commit/29494cd1b16ff032abaafac3374e147b6f652bc4) distinguished a missing database, an invalid schema and an empty index. That distinction gives an operator a reason to inspect the index before changing the prompt.

### 15–17 May · Chat became independently testable

The [chat tests](https://github.com/Josegodev/locales-ai/commit/37419b6bb7a39a90e97de10de4b9c2d1d5343a19) checked that the API could start without Telegram configuration. A [model selection check](https://github.com/Josegodev/locales-ai/commit/867042f5d9bb8d1f2330c395df4abb0496d942f4) gave a missing selection an explicit error.

Recording only successful requests would hide failures from operators. [Run persistence](https://github.com/Josegodev/locales-ai/commit/94b97f79f64ed829a16dbe9a538689bbb17b21f0) covered controlled errors as well as successful calls. The [metrics tests](https://github.com/Josegodev/locales-ai/commit/0b2eb3fb24fb9bd054c7d8f3e01826d7fd1d186b) kept missing measurements distinct from zero and reported skipped files. A latency percentile is meaningful only for runs that supplied a usable duration.

### 23–30 May · Separating chat decisions

The [`/creardoc` command](https://github.com/Josegodev/locales-ai/commit/8412e690a2f663214a52ef333c7d47ed416fbae3) gave document creation a dedicated path through chat. It bypassed retrieval and wrote Markdown under unique filenames. Ordinary messages continued through the chat flow.

The [chat service extraction](https://github.com/Josegodev/locales-ai/commit/adf80ef005dd7477c632006d8bf1caebc38faf75) separated retrieval, fallback handling and response construction. Its tests checked that a refusal retained the request's trace identifier. The [FastAPI routes](https://github.com/Josegodev/locales-ai/commit/56a970ed120b1b54ea2ca8c8ea5780f30a92f737) moved into smaller modules. The [runtime](../app/chat_runtime.py) still coordinates these decisions, so a change to the response format needs an endpoint test too.

### 31 May–1 June · Bounded context and provider differences

The [conversation window](https://github.com/Josegodev/locales-ai/commit/87624c40a39733cbe4e5b10df4819df7b9b515f8) defaults to zero. A positive window requires a conversation ID and accepts at most 20 messages. [Generation controls](https://github.com/Josegodev/locales-ai/commit/93c4d1107b2e3ec14bf4d7e7842894302380735d) exposed another boundary. The Ollama adapter forwards both `top_p` and `top_k`. The OpenAI adapter forwards `top_p` and omits `top_k`. [Development Compose](https://github.com/Josegodev/locales-ai/commit/2ba7f881c558a041edc8d1d2cc94a1c191f7b99d) brought the frontend, gateway and retrieval service into one local setup.

## Current implementation

This section describes the source in this checkout. The dated milestones above do not establish when these additions first ran.

- **Document output.** A [regression test](../tests/test_chat_create_document_command.py) feeds the writer model output that resembles a command. The generated JSON remains document content. The application controls the destination.
- **Supervised editing.** The [desktop](../desktop_app.py) uses a [separate HTTP client](../nucleo_client.py) for NUCLEO. The user selects a file from an approved inventory and reviews a diff. NUCLEO rechecks permissions and file contents on approval. If another editor saved a change, the proposal fails with `CONFLICT`. A lost reply triggers a status check. [ADR 006](decisions/006-supervised-editing.md) explains the remaining race with external writers and why a restart invalidates pending reviews.
- **Reproducible tests.** [Test fixtures](../tests/conftest.py) direct chat records into temporary directories and fail unexpected calls through Requests. The [API image](../Dockerfile) includes retrieval code, the roleplay schema and evaluation inputs. Live retrieval still requires an independently populated index.

## Reproduce the checks

Follow the [installation instructions](../README.md#install-and-test) and [sibling checkout setup](../README.md#offline-editing-demo). From the LOCALES root, run the suite and the [editing demo](../examples/demo_locales.py).

```bash
.venv/bin/python -m pytest -q
.venv/bin/python -B -m examples.demo_locales
```

The demo uses real loopback HTTP, a temporary project, scripted decisions and simulated Ollama responses. Its five checks cover analysis, rejection of model-supplied control fields, discard, approval with a backup and preservation of a later edit. They verify the review procedure. Model quality and the behavior of a live graphical session require separate evaluation.

## Authorship

I [created the repository](https://github.com/Josegodev/locales-ai/commit/a02cc51249113f46a659b070a346aa07b7877b78) as [@Josegodev](https://github.com/Josegodev) and committed the [initial runtime code](https://github.com/Josegodev/locales-ai/commit/b6e081108aecb51934b834ad765cbe28681cbee0) under my previous account, `@lince69p`. Both accounts are mine. I now maintain LOCALES as `@Josegodev`.
