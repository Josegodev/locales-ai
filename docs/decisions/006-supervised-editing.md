# ADR 006 — Supervised editing of one inventoried Python file

## Status

Implemented in the desktop integration using `inventory.v1` and `code.v1`. This is a retrospective description of the current code. It makes no claim about when the project adopted the design.

## Context

LOCALES runs a chat gateway and a separate desktop client for NUCLEO. A user can ask a local model for an explanation or a proposed change to an existing Python file. NUCLEO owns the project root and the filesystem operations. LOCALES displays the result and collects a decision.

## Problem

The filename, source text and model response may disagree. A model can produce a plausible explanation alongside an invalid replacement or a fabricated approval. Another editor can save a new version while the user is reading the diff. How can approval apply to the exact change the user saw?

## Considered alternatives

| Concern | Generate again when approved | Retain and revalidate the reviewed change |
| --- | --- | --- |
| Reproducibility and consistency | Different model versions, context or sampling can yield a different edit. A new diff would require a new review. | Compare the current file with the stored original and apply the reviewed replacement only if checks still pass. |
| Compute and availability | Approval needs another inference and can fail if Ollama stops. | Approval needs local validation and file I/O. It requires no additional inference. |
| Authority | Even a fresh response requires independent checks for role, session and path. | Recheck the active inventory scope and policy. A session or role mismatch prevents use of the old proposal. |
| Traceability | Both generations need to be recorded and linked to their respective approvals. | A single trace links proposal, decision, content hashes and backup. |
| Persistence and complexity | Less intermediate source state, more model error handling and no way to guarantee the original diff without retaining it. | Hold both texts temporarily, track ownership and expiry, and deal with lost replies, restarts and stale proposals. |

Allowing the desktop to write directly would duplicate the server's path and policy checks. A second implementation could drift from the first.

## Decision

1. Ask NUCLEO to prepare a bounded inventory. After approval, choose one relative path from the files it actually returned. The inventory uses NUCLEO's agent runtime and approval store.
2. Send the inventory ID, path, model, instruction and review mode to `/agent/v1/code`. The separate code-review service verifies the session, scope and policy before reading the file. Only a managed session with editing enabled and an admin identity can propose a write.
3. For analysis, accept only an `analysis` field. For edits, also require `before` and `after`. The local Ollama adapter rejects extra fields, tool calls and ambiguous matches. NUCLEO checks syntax and computes the unified diff itself.
4. Keep the original and proposed text in the server's in-memory review record. The desktop displays the diff. Discarding closes the proposal. Accepting requires confirmation with the selected filename visible. The client sends the request ID, trace ID and decision without supplying another path or replacement.
5. On approval, recheck ownership, expiry, inventory membership, policy, content and edit restrictions. If the file content changed, return `CONFLICT`. Otherwise write an exclusive backup outside the project, stage a file in the same directory, check the file identities again and replace the target.
6. If the response is lost, query status for the same request. The client does not silently send a second approval.

## Consequences

The editable set is limited to `app/tools/local/{echo,disk_info,system_info}_tool.py` and direct `tests/test_*.py` files in NUCLEO, subject to further path and content filters. A source must be UTF-8 and at most 32 KiB. A proposal replaces one unique fragment and changes at most 120 lines and 8,192 bytes, counting removed and added lines together. It expires after five minutes.

Trace events are written under `${XDG_STATE_HOME:-$HOME/.local/state}/nucleo/inventory/<session>/`. The `.code.jsonl` file omits the instruction, analysis and diff. The `.original` backup contains source and must remain private. Compare the backup with the live file before any manual recovery.

## Trade-offs

- The service serializes decisions in one process. Its lock does not coordinate other editors or workers. A small race remains between the final check and replacement.
- A restart loses active review records. Disk events support inspection. They cannot restore authorization. If the final audit write fails after replacement, the file may already have changed.
- Syntax checks do not prove correctness or safety. No proposed code runs automatically. Review behavior and tests before loading the changed code.

## Verification

With both [environments installed](../../README.md#offline-editing-demo), run from LOCALES.

```bash
.venv/bin/python -m pytest -q tests/test_locales_run.py tests/test_nucleo_client.py tests/test_nucleo_code.py
.venv/bin/python -B -m examples.demo_locales
```

The demo uses scripted decisions and a simulated Ollama transport. Verify that a model-supplied path and approval fail, rejection leaves both files intact, approval produces the expected diff and backup, and the final conflict preserves a later edit. The demo does not exercise a live model or the Tk window.

## Related code

- [Launcher](../../scripts/locales-run), [HTTP client](../../nucleo_client.py), [inventory window](../../nucleo_tasks.py) and [code review controls](../../nucleo_code.py).
- In the sibling NUCLEO checkout, inspect `app/services/inventory.py`, `app/services/code_review.py`, `app/policies/engine.py`, `app/adapters/code_review.py` and `app/tools/local/source_files.py`.

## Related tests

- LOCALES covers [launcher isolation](../../tests/test_locales_run.py), [HTTP handling](../../tests/test_nucleo_client.py) and [review state transitions](../../tests/test_nucleo_code.py).
- NUCLEO covers provider output in `tests/test_code_review.py`, authorization and expiry in `tests/test_code_service.py`, and file checks in `tests/test_source_files.py`.
