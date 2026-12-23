# Transitional compatibility path.
# New code should pass dependencies explicitly.
# Fallback imports must be removed once ChatService owns retrieval/generation/persistence.

import re
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import TYPE_CHECKING, Any
from urllib.parse import quote

from fastapi import HTTPException

from DB.chunks.document_context import (
    build_document_prompt,
    detect_source_intent,
    is_referential_query,
    normalize_terms,
    source_intent_from_corpus_hint,
)
from app.chat.commands import (
    ANIME_COMMAND,
    ANIME_PREFIX,
    CREATE_DOCUMENT_COMMAND,
    IMAGE_COMMAND,
    IMAGE_PREFIX,
    parse_chat_command as parse_chat_command_impl,
)
from app.chat.evidence import (
    evidence_used_from_payload as evidence_used_from_payload_impl,
    extract_chunk_response_data as extract_chunk_response_data_impl,
    extract_chunk_source_filename as extract_chunk_source_filename_impl,
    normalize_source_filename as normalize_source_filename_impl,
)
from app.chat.fallback import (
    ACTIVE_CONTEXT_NO_EVIDENCE_WARNING,
    ANSWER_MODE_SAFE_REFUSAL,
    NO_EVIDENCE_WARNING,
    clear_evidence_trace as clear_evidence_trace_impl,
    finalize_rag_answer as finalize_rag_answer_impl,
    is_marker_only_no_evidence_answer as is_marker_only_no_evidence_answer_impl,
    no_evidence_answer as no_evidence_answer_impl,
    normalize_no_evidence_retrieval_status as normalize_no_evidence_retrieval_status_impl,
    strip_no_evidence_markers as strip_no_evidence_markers_impl,
)
from app.config import settings
from app.llm_client import LLMClientError, ask_chat, build_image_prompt, resolve_provider_model
from app import image_runtime
from app.observability.chat_runs import list_chat_runs, save_chat_run
from app.observability.logging import log_event
from app.observability.trace import new_trace_id
from app.rag_client import query_remote_rag
from app.schemas import (
    ChatRequest,
    ChatResponse,
    ImageGenerationRequest,
    RETRIEVAL_TOP_K_DEFAULT,
    RETRIEVAL_TOP_K_MAX,
    TEMPERATURE_DEFAULT,
    TOP_K_DEFAULT,
    TOP_P_DEFAULT,
)
from app.tools.create_document import (
    CREATE_DOCUMENT_SYSTEM_PROMPT,
    build_create_document_request,
    create_document_tool,
)

if TYPE_CHECKING:
    from app.chat.dependencies import ChatDependencies

NO_EVIDENCE_MARKER = "NO_EVIDENCE_FOR_ANSWER"
MARKER_ONLY_RETRIEVAL_STATUSES = {"NO_EVIDENCE", "NO_EVIDENCE_FOR_ANSWER"}
COMMON_QUERY_TERMS = {
    "about",
    "busca",
    "cosa",
    "dice",
    "does",
    "donde",
    "dónde",
    "evidencia",
    "existe",
    "mean",
    "meaning",
    "paper",
    "que",
    "qué",
    "say",
    "significa",
    "sobre",
    "thing",
    "what",
}


def _no_evidence_answer() -> str:
    return no_evidence_answer_impl()


def _message_preview(text: str, limit: int = 200) -> str:
    normalized = " ".join(text.split())
    if len(normalized) <= limit:
        return normalized
    return normalized[:limit].rstrip() + "..."


def _resolve_generation_top_p(value: float | None) -> float:
    if isinstance(value, (int, float)):
        return float(value)
    return TOP_P_DEFAULT


def _resolve_generation_top_k(value: int | None) -> int:
    if isinstance(value, int):
        return value
    return TOP_K_DEFAULT


def _resolve_retrieval_top_k(value: int | None) -> int:
    if not isinstance(value, int):
        return RETRIEVAL_TOP_K_DEFAULT
    return min(value, RETRIEVAL_TOP_K_MAX)


def _conversation_runs_for_context(
    *,
    list_chat_runs_fn,
    conversation_id: str | None,
) -> list:
    if not isinstance(conversation_id, str) or not conversation_id.strip():
        return []

    matching_runs: list = []
    for run in list_chat_runs_fn(limit=None):
        if getattr(run, "conversation_id", None) != conversation_id:
            continue
        if getattr(run, "status", None) != "ok":
            continue
        if getattr(run, "command", None):
            continue
        matching_runs.append(run)

    matching_runs.sort(
        key=lambda item: (
            getattr(item, "created_at", "") or "",
            getattr(item, "trace_id", "") or "",
        )
    )
    return matching_runs


def _conversation_messages_from_runs(runs: list, *, window: int) -> list[dict[str, str]]:
    if window <= 0:
        return []

    messages: list[dict[str, str]] = []
    for run in runs:
        user_message = getattr(run, "input", None)
        if isinstance(user_message, str) and user_message.strip():
            messages.append({"role": "user", "content": user_message.strip()})

        assistant_message = getattr(run, "response", None)
        if isinstance(assistant_message, str) and assistant_message.strip():
            messages.append({"role": "assistant", "content": assistant_message.strip()})

    return messages[-window:]


def _inject_conversation_history(prompt: str, history: list[dict[str, str]]) -> str:
    if not history:
        return prompt

    history_lines = [
        "Contexto conversacional previo.",
        "Usa este historial solo como continuidad; prioriza el mensaje actual y la evidencia recuperada si hay conflicto.",
    ]

    for index, message in enumerate(history, start=1):
        role_label = "Usuario" if message["role"] == "user" else "Asistente"
        history_lines.append(f"{index}. {role_label}: {message['content']}")

    history_block = "\n".join(history_lines)
    return f"{history_block}\n\nMensaje actual:\n{prompt}"


def parse_chat_command(message: str) -> dict | None:
    return parse_chat_command_impl(message)


def _chat_trace_source(user_id: int | None, chat_id: int | None) -> str:
    return "chat"


def _strip_no_evidence_markers(answer: str) -> str:
    return strip_no_evidence_markers_impl(answer)


def _is_marker_only_no_evidence_answer(answer: str | None) -> bool:
    return is_marker_only_no_evidence_answer_impl(answer)


def _normalize_no_evidence_retrieval_status(value: str) -> str:
    return normalize_no_evidence_retrieval_status_impl(value)


def _clear_evidence_trace(context: dict) -> None:
    clear_evidence_trace_impl(context)
    context["ranking_scores"] = []


def _evidence_used_from_payload(
    *,
    chunk_ids: list[int] | None,
    document_ids: list[int] | None,
    source_filenames: list[str] | None,
) -> bool:
    return evidence_used_from_payload_impl(
        chunk_ids=chunk_ids,
        document_ids=document_ids,
        source_filenames=source_filenames,
    )


def _fallback_used_from_state(
    *,
    retrieval_status: str | None,
    answer_mode: str | None,
    evidence_used: bool,
) -> bool:
    if retrieval_status in MARKER_ONLY_RETRIEVAL_STATUSES:
        return True
    return not evidence_used and answer_mode == ANSWER_MODE_SAFE_REFUSAL


def _fallback_reason_from_state(
    *,
    retrieval_status: str | None,
    answer_mode: str | None,
    evidence_used: bool,
) -> str | None:
    if not _fallback_used_from_state(
        retrieval_status=retrieval_status,
        answer_mode=answer_mode,
        evidence_used=evidence_used,
    ):
        return None
    if answer_mode == ANSWER_MODE_SAFE_REFUSAL:
        return "safe_refusal_no_evidence"
    if retrieval_status in MARKER_ONLY_RETRIEVAL_STATUSES:
        return "no_evidence"
    return "fallback_used"


def _no_evidence_warning_for_context(context: dict) -> str:
    if bool(context.get("active_context_used")):
        return ACTIVE_CONTEXT_NO_EVIDENCE_WARNING
    return NO_EVIDENCE_WARNING


def _build_safe_refusal_chat_response(
    *,
    trace_id: str,
    context: dict,
    provider: str,
    model: str,
    temperature: float,
    temperature_ignored: bool,
    use_rag: bool,
    latency_ms: int,
    conversation_id: str | None,
    conversation_window: int,
    conversation_messages_used: int,
) -> ChatResponse:
    response_warnings = list(context.get("warnings", []))
    no_evidence_warning = _no_evidence_warning_for_context(context)
    if no_evidence_warning not in response_warnings:
        response_warnings.append(no_evidence_warning)
    context["warnings"] = response_warnings
    _clear_evidence_trace(context)

    return ChatResponse(
        trace_id=trace_id,
        status="ok",
        provider=provider,
        model=model,
        temperature=temperature,
        temperature_ignored=temperature_ignored,
        use_rag=use_rag,
        answer=_no_evidence_answer(),
        latency_ms=latency_ms,
        retrieval_status=NO_EVIDENCE_MARKER,
        answer_mode=ANSWER_MODE_SAFE_REFUSAL,
        query_original=context.get("query_original"),
        query_normalized=context.get("query_normalized"),
        query_terms=context.get("query_terms", []),
        quoted_terms=context.get("quoted_terms", []),
        source_intent=context.get("source_intent"),
        selected_corpus=context.get("selected_corpus"),
        active_document_id=context.get("active_document_id"),
        active_document_title=context.get("active_document_title"),
        active_context_used=bool(context.get("active_context_used")),
        active_context_reason=context.get("active_context_reason"),
        evidence_used=False,
        fallback_used=True,
        query_expansion_used=bool(context.get("query_expansion_used")),
        query_expansion_reason=context.get("query_expansion_reason"),
        expanded_query_terms=context.get("expanded_query_terms", []),
        candidate_filenames=context.get("candidate_filenames", []),
        selected_filenames=[],
        chunks=[],
        chunk_ids=[],
        document_ids=[],
        source_filenames=[],
        scores=[],
        ranking_scores=[],
        warnings=response_warnings,
        conversation_id=conversation_id,
        conversation_window=conversation_window,
        conversation_messages_used=conversation_messages_used,
    )


def _finalize_rag_answer(
    *,
    retrieval_status: str,
    raw_answer: str | None,
) -> tuple[str, str]:
    return finalize_rag_answer_impl(
        retrieval_status=retrieval_status,
        raw_answer=raw_answer,
    )


def _extract_anchor_terms(query: str) -> list[str]:
    terms = re.findall(r"[\w:-]+", query.casefold())
    anchor_terms: list[str] = []

    for term in terms:
        if term in COMMON_QUERY_TERMS:
            continue

        has_explicit_anchor_shape = (
            len(term) >= 8
            and (any(character.isdigit() for character in term) or "_" in term or "-" in term)
        )
        has_rare_alpha_shape = (
            len(term) >= 6
            and term.isalpha()
            and sum(1 for character in term if character in {"j", "k", "q", "w", "x", "y", "z"}) >= 2
        )

        if (has_explicit_anchor_shape or has_rare_alpha_shape) and term not in anchor_terms:
            anchor_terms.append(term)

    return anchor_terms


def _should_force_no_evidence(query: str, chunks: list[dict]) -> bool:
    anchor_terms = _extract_anchor_terms(query)
    if not anchor_terms:
        return False

    chunk_texts = [
        str(chunk.get("text", "")).lower()
        for chunk in chunks
        if isinstance(chunk, dict)
    ]

    return not all(
        any(anchor_term in chunk_text for chunk_text in chunk_texts)
        for anchor_term in anchor_terms
    )


def _normalize_active_document_title(value: object) -> str | None:
    if not isinstance(value, str):
        return None

    candidate = Path(value.strip()).name
    return candidate or None


def _should_use_active_context(
    *,
    query: str,
    active_document_id: int | None,
    active_document_title: str | None,
    active_corpus: str | None = None,
    last_source_intent: str | None = None,
) -> tuple[bool, str | None]:
    if active_document_id is None and not active_document_title:
        return False, None

    source_intent = detect_source_intent(
        query,
        active_corpus=active_corpus,
        last_source_intent=last_source_intent,
    )
    query_terms = normalize_terms(query)
    query_word_count = len(query.strip().split())
    referential_query = is_referential_query(query)
    is_short_or_ambiguous = referential_query or len(query_terms) <= 2 or query_word_count <= 4
    if not is_short_or_ambiguous:
        return False, "query_specific_enough"

    active_document_intent = source_intent_from_corpus_hint(active_corpus)
    if active_document_intent is None and isinstance(active_document_title, str):
        normalized_title = active_document_title.strip().casefold()
        if normalized_title.endswith(".pdf"):
            active_document_intent = "official_docs"
        elif normalized_title.endswith(".md"):
            active_document_intent = "nucleo"

    if source_intent != "mixed" and active_document_intent and source_intent != active_document_intent:
        return False, "overridden_by_explicit_intent"

    if referential_query:
        return True, "referential_query"

    if is_short_or_ambiguous:
        return True, "short_or_ambiguous_query"

    return False, "query_specific_enough"


def _normalize_source_filename(value: object) -> str | None:
    return normalize_source_filename_impl(value)


def _extract_chunk_source_filename(chunk: dict) -> str | None:
    return extract_chunk_source_filename_impl(chunk)


def _extract_chunk_response_data(chunks: list[dict]) -> tuple[list[str], list[int], list[int], list[str]]:
    return extract_chunk_response_data_impl(chunks)


def _dependency_or_default(
    dependencies: "ChatDependencies | None",
    attribute: str,
    default: Any,
) -> Any:
    if dependencies is None:
        return default
    value = getattr(dependencies, attribute, None)
    if value is None:
        return default
    return value


def _persist_chat_run(
    *,
    save_chat_run_fn,
    trace_id: str,
    request: ChatRequest,
    final_answer: str,
    content_type: str,
    image_trace_id: str | None,
    image_filename: str | None,
    image_generation_time_seconds: float | None,
    provider: str,
    requested_model: str | None,
    model: str | None,
    temperature: float,
    max_tokens: int | None,
    top_p: float | None,
    top_k: int | None,
    status: str,
    retrieval_status: str,
    chunk_ids: list[int],
    document_ids: list[int],
    source_filenames: list[str],
    latency_ms: int,
    generation_latency_ms: int | None,
    retrieval_latency_ms: int | None,
    tool_latency_ms: int | None,
    error_code: str | None,
    error_message: str | None,
    warnings: list[str],
    use_rag: bool,
    evidence_used: bool,
    fallback_used: bool,
    fallback_reason: str | None,
    answer_mode: str | None,
    tokens_input: int | float | None,
    tokens_output: int | float | None,
    tokens_total: int | float | None,
    prompt_eval_count: int | float | None,
    eval_count: int | float | None,
    prompt_eval_duration: int | float | None,
    eval_duration: int | float | None,
    total_duration: int | float | None,
    load_duration: int | float | None,
    trace_source: str,
    command: str | None,
    tool_called: str | None,
    tool_result_status: str | None,
    document_path: str | None,
    document_filename: str | None,
    chars_written: int | None,
    overwrite_requested: bool | None,
    overwrite_applied: bool | None,
    overwrite_reason: str | None,
    source_intent: str | None,
    selected_corpus: str | None,
    active_document_id: int | None,
    active_document_title: str | None,
    active_context_used: bool,
    ranking_scores: list[int],
    conversation_id: str | None,
    conversation_window: int,
    conversation_messages_used: int,
) -> None:
    created_at = datetime.now(timezone.utc).isoformat()
    save_chat_run_fn(
        {
            "trace_id": trace_id,
            "created_at": created_at,
            "timestamp": created_at,
            "source": trace_source,
            "endpoint": "/chat",
            "input": request.message,
            "response": final_answer or None,
            "content_type": content_type,
            "image_trace_id": image_trace_id,
            "image_filename": image_filename,
            "image_generation_time_seconds": image_generation_time_seconds,
            "provider": provider,
            "requested_model": requested_model,
            "model": model,
            "temperature": temperature,
            "max_tokens": max_tokens,
            "top_p": top_p,
            "top_k": top_k,
            "generation_config": {
                key: value
                for key, value in {
                    "temperature": temperature,
                    "max_tokens": max_tokens,
                    "top_p": top_p,
                    "top_k": top_k,
                }.items()
                if value is not None
            } or None,
            "status": status,
            "retrieval_status": retrieval_status,
            "chunk_ids": chunk_ids,
            "document_ids": document_ids,
            "source_filenames": source_filenames,
            "source_intent": source_intent,
            "selected_corpus": selected_corpus,
            "active_document_id": active_document_id,
            "active_document_title": active_document_title,
            "active_context_used": active_context_used,
            "ranking_scores": ranking_scores,
            "latency_ms": latency_ms,
            "generation_latency_ms": generation_latency_ms,
            "retrieval_latency_ms": retrieval_latency_ms,
            "tool_latency_ms": tool_latency_ms,
            "error_code": error_code,
            "error_message": error_message,
            "warnings": warnings,
            "tokens_input": tokens_input,
            "tokens_output": tokens_output,
            "tokens_total": tokens_total,
            "prompt_eval_count": prompt_eval_count,
            "eval_count": eval_count,
            "prompt_eval_duration": prompt_eval_duration,
            "eval_duration": eval_duration,
            "total_duration": total_duration,
            "load_duration": load_duration,
            "use_rag": use_rag,
            "evidence_used": evidence_used,
            "fallback_used": fallback_used,
            "fallback_reason": fallback_reason,
            "answer_mode": answer_mode,
            "command": command,
            "tool_called": tool_called,
            "tool_result_status": tool_result_status,
            "document_path": document_path,
            "document_filename": document_filename,
            "chars_written": chars_written,
            "overwrite_requested": overwrite_requested,
            "overwrite_applied": overwrite_applied,
            "overwrite_reason": overwrite_reason,
            "error_type": error_code,
            "conversation_id": conversation_id,
            "conversation_window": conversation_window,
            "conversation_messages_used": conversation_messages_used,
        }
    )


def _run_create_document_command(
    *,
    ask_chat_fn,
    create_document_tool_fn,
    request: ChatRequest,
    trace_id: str,
    provider: str,
    model: str,
    temperature: float,
    top_p: float | None,
    top_k: int | None,
    effective_max_tokens: int | None,
) -> tuple[ChatResponse, dict]:
    parsed_command = parse_chat_command(request.message)
    instruction = parsed_command.get("instruction", "") if isinstance(parsed_command, dict) else ""
    if not instruction:
        raise HTTPException(
            status_code=400,
            detail={
                "trace_id": trace_id,
                "status": "error",
                "code": "missing_instruction",
                "message": "El comando /creardoc requiere una instruccion despues del prefijo.",
                "retrieval_status": "DISABLED",
                "chunk_ids": [],
                "document_ids": [],
                "source_filenames": [],
                "query_original": request.message,
                "use_rag": False,
                "warnings": [],
                "command": CREATE_DOCUMENT_COMMAND,
                "tool_called": "create_document",
            },
        )

    llm_started_at = time.perf_counter()
    generation_result = ask_chat_fn(
        message=instruction,
        provider=provider,
        model=model,
        max_tokens=request.max_tokens,
        temperature=temperature,
        top_p=top_p,
        top_k=top_k,
        use_rag=False,
        system_prompt=CREATE_DOCUMENT_SYSTEM_PROMPT,
    )
    generation_latency_ms = int((time.perf_counter() - llm_started_at) * 1000)
    generation_result["latency_ms"] = generation_latency_ms
    generated_content = generation_result.get("answer")
    if not isinstance(generated_content, str) or not generated_content.strip():
        raise HTTPException(
            status_code=502,
            detail={
                "trace_id": trace_id,
                "status": "error",
                "code": "document_generation_failed",
                "message": "El modelo no devolvio contenido Markdown para /creardoc.",
                "retrieval_status": "DISABLED",
                "chunk_ids": [],
                "document_ids": [],
                "source_filenames": [],
                "query_original": request.message,
                "use_rag": False,
                "warnings": [],
                "command": CREATE_DOCUMENT_COMMAND,
                "tool_called": "create_document",
            },
        )

    document_request = build_create_document_request(
        request_id=trace_id,
        instruction=instruction,
        content=generated_content,
        user_id=request.user_id,
        chat_id=request.chat_id,
        overwrite=False,
    )

    tool_started_at = time.perf_counter()
    tool_result = _run_async_document_tool(
        request=document_request,
        create_document_tool_fn=create_document_tool_fn,
    )
    tool_latency_ms = int((time.perf_counter() - tool_started_at) * 1000)
    if tool_result.get("status") != "ok":
        error_type = tool_result.get("error_type") if isinstance(tool_result.get("error_type"), str) else "document_write_failed"
        raise HTTPException(
            status_code=500,
            detail={
                "trace_id": trace_id,
                "status": "error",
                "code": "document_write_failed",
                "message": tool_result.get("error_message") if isinstance(tool_result.get("error_message"), str) else "No se pudo escribir el documento Markdown.",
                "retrieval_status": "DISABLED",
                "chunk_ids": [],
                "document_ids": [],
                "source_filenames": [],
                "query_original": request.message,
                "use_rag": False,
                "warnings": [],
                "command": CREATE_DOCUMENT_COMMAND,
                "tool_called": "create_document",
                "tool_result_status": tool_result.get("status"),
                "error_type": error_type,
            },
        )

    provider_name = generation_result.get("provider")
    if isinstance(provider_name, str) and provider_name.strip():
        provider = provider_name.strip().lower()
    model_name = generation_result.get("model")
    if isinstance(model_name, str) and model_name.strip():
        model = model_name.strip()
    if isinstance(generation_result.get("temperature"), (int, float)):
        temperature = float(generation_result["temperature"])
    if isinstance(generation_result.get("top_p"), (int, float)):
        top_p = float(generation_result["top_p"])
    if isinstance(generation_result.get("top_k"), int):
        top_k = generation_result["top_k"]
    if isinstance(generation_result.get("max_tokens"), int):
        effective_max_tokens = generation_result["max_tokens"]

    response = ChatResponse(
        trace_id=trace_id,
        status="ok",
        provider=provider,
        model=model,
        temperature=temperature,
        temperature_ignored=bool(generation_result.get("temperature_ignored", False)),
        use_rag=False,
        answer=f"Documento creado: {tool_result.get('document_path')}",
        latency_ms=generation_latency_ms + tool_latency_ms,
        retrieval_status="DISABLED",
        answer_mode="tool_result",
        warnings=[],
        tool_latency_ms=tool_latency_ms,
        command=CREATE_DOCUMENT_COMMAND,
        tool_called="create_document",
        tool_result_status=tool_result.get("status") if isinstance(tool_result.get("status"), str) else None,
        document_path=tool_result.get("document_path") if isinstance(tool_result.get("document_path"), str) else None,
        document_filename=tool_result.get("document_filename") if isinstance(tool_result.get("document_filename"), str) else None,
        chars_written=tool_result.get("chars_written") if isinstance(tool_result.get("chars_written"), int) else None,
        overwrite_requested=tool_result.get("overwrite_requested") if isinstance(tool_result.get("overwrite_requested"), bool) else False,
        overwrite_applied=tool_result.get("overwrite_applied") if isinstance(tool_result.get("overwrite_applied"), bool) else False,
        overwrite_reason=tool_result.get("overwrite_reason") if isinstance(tool_result.get("overwrite_reason"), str) else None,
        prompt_eval_count=generation_result.get("prompt_eval_count") if isinstance(generation_result.get("prompt_eval_count"), int) else None,
        eval_count=generation_result.get("eval_count") if isinstance(generation_result.get("eval_count"), int) else None,
        prompt_eval_duration=generation_result.get("prompt_eval_duration") if isinstance(generation_result.get("prompt_eval_duration"), int) else None,
        eval_duration=generation_result.get("eval_duration") if isinstance(generation_result.get("eval_duration"), int) else None,
        total_duration=generation_result.get("total_duration") if isinstance(generation_result.get("total_duration"), int) else None,
        load_duration=generation_result.get("load_duration") if isinstance(generation_result.get("load_duration"), int) else None,
    )
    return response, {
        "generation_latency_ms": generation_latency_ms,
        "tool_latency_ms": tool_latency_ms,
        "provider": provider,
        "model": model,
        "temperature": temperature,
        "top_p": top_p,
        "top_k": top_k,
        "effective_max_tokens": effective_max_tokens,
        "tokens_input": generation_result.get("prompt_eval_count"),
        "tokens_output": generation_result.get("eval_count"),
        "tokens_total": generation_result.get("tokens_total"),
        "prompt_eval_count": generation_result.get("prompt_eval_count"),
        "eval_count": generation_result.get("eval_count"),
        "prompt_eval_duration": generation_result.get("prompt_eval_duration"),
        "eval_duration": generation_result.get("eval_duration"),
        "total_duration": generation_result.get("total_duration"),
        "load_duration": generation_result.get("load_duration"),
    }


def _run_image_command(
    *,
    ask_chat_fn,
    run_image_request_fn,
    request: ChatRequest,
    trace_id: str,
    provider: str,
    model: str,
    command: str,
    image_model: str | None,
    effective_max_tokens: int | None,
    settings_obj,
) -> tuple[ChatResponse, dict]:
    parsed_command = parse_chat_command(request.message)
    instruction = parsed_command.get("instruction", "") if isinstance(parsed_command, dict) else ""
    if not instruction:
        command_prefix = ANIME_PREFIX if command == ANIME_COMMAND else IMAGE_PREFIX
        raise HTTPException(
            status_code=400,
            detail={
                "trace_id": trace_id,
                "status": "error",
                "code": "missing_instruction",
                "message": f"El comando {command_prefix} requiere una descripción después del prefijo.",
                "retrieval_status": "DISABLED",
                "chunk_ids": [],
                "document_ids": [],
                "source_filenames": [],
                "query_original": request.message,
                "use_rag": False,
                "warnings": [],
                "command": command,
                "tool_called": "image_generation",
            },
        )

    configured_prompt_model = settings_obj.effective_image_prompt_model()
    prompt_model = configured_prompt_model or (model if provider == "ollama" else None)
    llm_started_at = time.perf_counter()
    try:
        prompt_result = build_image_prompt(
            instruction,
            model=prompt_model,
            max_tokens=effective_max_tokens,
            ask_chat_fn=ask_chat_fn,
        )
    except LLMClientError as exc:
        http_status = 504 if exc.code == "llm_timeout" else 503 if exc.code in {"llm_unavailable", "llm_network_error"} else 502
        raise HTTPException(
            status_code=http_status,
            detail={
                "trace_id": trace_id,
                "status": "error",
                "code": exc.code,
                "message": "No he podido preparar el prompt de imagen con el modelo local.",
                "retrieval_status": "DISABLED",
                "chunk_ids": [],
                "document_ids": [],
                "source_filenames": [],
                "query_original": request.message,
                "use_rag": False,
                "warnings": [],
                "command": command,
                "tool_called": "image_prompt_adapter",
            },
        ) from exc
    generation_latency_ms = int((time.perf_counter() - llm_started_at) * 1000)
    english_prompt = prompt_result["answer"]

    image_started_at = time.perf_counter()
    try:
        image_request_data: dict[str, Any] = {
            "prompt": english_prompt,
            "model": image_model,
        }
        if image_model == "anime":
            image_request_data.update({"width": 512, "height": 512})
        image_response = run_image_request_fn(
            ImageGenerationRequest(**image_request_data),
            trace_id=trace_id,
            source="chat",
            command=command,
            settings_obj=settings_obj,
        )
    except HTTPException as exc:
        detail = exc.detail if isinstance(exc.detail, dict) else {}
        code = detail.get("code") if isinstance(detail.get("code"), str) else "image_generation_failed"
        messages = {
            "image_backend_unavailable": "No he podido generar la imagen porque el servicio de imágenes no está disponible.",
            "image_timeout": "La generación de imagen ha superado el tiempo máximo.",
        }
        raise HTTPException(
            status_code=exc.status_code,
            detail={
                "trace_id": trace_id,
                "status": "error",
                "code": code,
                "message": messages.get(code, "No he podido generar la imagen."),
                "retrieval_status": "DISABLED",
                "chunk_ids": [],
                "document_ids": [],
                "source_filenames": [],
                "query_original": request.message,
                "use_rag": False,
                "warnings": [],
                "command": command,
                "tool_called": "image_generation",
                "tool_result_status": "error",
            },
        ) from exc
    tool_latency_ms = int((time.perf_counter() - image_started_at) * 1000)

    if image_response.trace_id != trace_id:
        raise HTTPException(
            status_code=502,
            detail={
                "trace_id": trace_id,
                "status": "error",
                "code": "image_trace_mismatch",
                "message": "La generación terminó con una traza distinta a la conversación.",
                "retrieval_status": "DISABLED",
                "chunk_ids": [],
                "document_ids": [],
                "source_filenames": [],
                "query_original": request.message,
                "use_rag": False,
                "warnings": [],
                "command": command,
                "tool_called": "image_generation",
                "tool_result_status": "error",
            },
        )

    filename = image_response.image_filename
    if image_response.status != "completed" or not isinstance(filename, str) or not filename:
        raise HTTPException(
            status_code=502,
            detail={
                "trace_id": trace_id,
                "status": "error",
                "code": "image_invalid_response",
                "message": "La generación terminó sin un nombre de imagen válido.",
                "retrieval_status": "DISABLED",
                "chunk_ids": [],
                "document_ids": [],
                "source_filenames": [],
                "query_original": request.message,
                "use_rag": False,
                "warnings": [],
                "command": command,
                "tool_called": "image_generation",
                "tool_result_status": "error",
            },
        )

    response_provider = prompt_result.get("provider")
    response_model = prompt_result.get("model")
    response_temperature = prompt_result.get("temperature")
    response = ChatResponse(
        trace_id=trace_id,
        status="ok",
        provider=response_provider if isinstance(response_provider, str) else "ollama",
        model=response_model if isinstance(response_model, str) else (prompt_model or "ollama"),
        temperature=float(response_temperature) if isinstance(response_temperature, (int, float)) else 0.0,
        temperature_ignored=bool(prompt_result.get("temperature_ignored", False)),
        use_rag=False,
        answer="Imagen generada.",
        latency_ms=generation_latency_ms + tool_latency_ms,
        retrieval_status="DISABLED",
        answer_mode="image",
        warnings=[],
        command=command,
        tool_called="image_generation",
        tool_result_status="completed",
        content_type="image",
        image_url=f"/api/images/output/{quote(filename, safe='')}",
        image_filename=filename,
        image_generation_time_seconds=image_response.generation_time_seconds,
    )
    return response, {
        "generation_latency_ms": generation_latency_ms,
        "tool_latency_ms": tool_latency_ms,
        "provider": response.provider,
        "model": response.model,
        "temperature": response.temperature,
        "top_p": prompt_result.get("top_p"),
        "top_k": prompt_result.get("top_k"),
        "effective_max_tokens": prompt_result.get("max_tokens", effective_max_tokens),
        "tokens_input": prompt_result.get("prompt_eval_count"),
        "tokens_output": prompt_result.get("eval_count"),
        "tokens_total": prompt_result.get("tokens_total"),
        "prompt_eval_count": prompt_result.get("prompt_eval_count"),
        "eval_count": prompt_result.get("eval_count"),
        "prompt_eval_duration": prompt_result.get("prompt_eval_duration"),
        "eval_duration": prompt_result.get("eval_duration"),
        "total_duration": prompt_result.get("total_duration"),
        "load_duration": prompt_result.get("load_duration"),
        "image_generation_time_seconds": image_response.generation_time_seconds,
        "image_filename": filename,
    }


def _run_async_document_tool(*, request, create_document_tool_fn=None) -> dict:
    import asyncio

    tool_fn = create_document_tool_fn or create_document_tool
    return asyncio.run(tool_fn(request=request))


def run_chat_request(
    request: ChatRequest,
    *,
    persist_trace: bool = True,
    dependencies: "ChatDependencies | None" = None,
) -> ChatResponse:
    ask_chat_fn = _dependency_or_default(dependencies, "ask_chat", ask_chat)
    build_document_prompt_fn = _dependency_or_default(
        dependencies,
        "build_document_prompt",
        build_document_prompt,
    )
    query_remote_rag_fn = _dependency_or_default(dependencies, "query_remote_rag", query_remote_rag)
    resolve_provider_model_fn = _dependency_or_default(
        dependencies,
        "resolve_provider_model",
        resolve_provider_model,
    )
    list_chat_runs_fn = _dependency_or_default(dependencies, "list_chat_runs", list_chat_runs)
    save_chat_run_fn = _dependency_or_default(dependencies, "save_chat_run", save_chat_run)
    log_event_fn = _dependency_or_default(dependencies, "log_event", log_event)
    new_trace_id_fn = _dependency_or_default(dependencies, "new_trace_id", new_trace_id)
    settings_obj = _dependency_or_default(dependencies, "settings", settings)
    create_document_tool_fn = _dependency_or_default(
        dependencies,
        "create_document_tool",
        create_document_tool,
    )
    run_image_request_fn = _dependency_or_default(
        dependencies,
        "run_image_request",
        image_runtime.run_image_request,
    )

    trace_id = request.trace_id or new_trace_id_fn()
    requested_model = request.model.strip() if isinstance(request.model, str) and request.model.strip() else None
    started_at = time.perf_counter()
    status = "error"
    error_code: str | None = None
    retrieval_status = "unknown"
    provider = (request.provider or "ollama").strip().lower()
    model = request.model or ""
    temperature = request.temperature if isinstance(request.temperature, (int, float)) else TEMPERATURE_DEFAULT
    top_p = _resolve_generation_top_p(request.top_p)
    top_k = _resolve_generation_top_k(request.top_k)
    effective_max_tokens = request.max_tokens if isinstance(request.max_tokens, int) else settings_obj.max_tokens
    temperature_ignored = False
    use_rag = True if request.use_rag is None else bool(request.use_rag)
    retrieval_latency_ms: int | None = None
    generation_latency_ms = 0
    answer_mode = "unknown"
    final_answer = ""
    content_type = "text"
    image_trace_id: str | None = None
    image_filename: str | None = None
    image_generation_time_seconds: float | None = None
    error_message: str | None = None
    trace_source = _chat_trace_source(request.user_id, request.chat_id)
    conversation_id = request.conversation_id
    conversation_window = request.conversation_window
    conversation_messages_used = 0
    command: str | None = None
    tool_called: str | None = None
    tool_result_status: str | None = None
    document_path: str | None = None
    document_filename: str | None = None
    chars_written: int | None = None
    overwrite_requested: bool | None = None
    overwrite_applied: bool | None = None
    overwrite_reason: str | None = None
    tool_latency_ms: int | None = None
    response_chunk_ids: list[int] = []
    llm_metrics: dict[str, int | float | None] = {
        "tokens_input": None,
        "tokens_output": None,
        "tokens_total": None,
        "prompt_eval_count": None,
        "eval_count": None,
        "prompt_eval_duration": None,
        "eval_duration": None,
        "total_duration": None,
        "load_duration": None,
    }
    warnings: list[str] = []
    context = {
        "status": "DISABLED" if not use_rag else "unknown",
        "retrieval_status": "DISABLED" if not use_rag else "unknown",
        "prompt": request.message,
        "query_original": request.message,
        "query_normalized": request.message.strip().casefold(),
        "query_terms": [],
        "quoted_terms": [],
        "source_intent": "mixed",
        "selected_corpus": "mixed",
        "active_document_id": None,
        "active_document_title": None,
        "active_context_used": False,
        "active_context_reason": None,
        "candidate_filenames": [],
        "selected_filenames": [],
        "chunks": [],
        "chunk_ids": [],
        "document_ids": [],
        "source_filenames": [],
        "scores": [],
        "ranking_scores": [],
        "warnings": [],
    }
    parsed_command = parse_chat_command(request.message)

    log_event_fn(
        component="fastapi.chat.request",
        event="main_chat_request_received",
        trace_id=trace_id,
        endpoint="/chat",
        provider=provider,
        model=request.model,
        rag_enabled=use_rag,
        conversation_id=conversation_id,
        conversation_window=conversation_window,
        message_length=len(request.message),
        command=parsed_command.get("command") if isinstance(parsed_command, dict) else None,
    )

    try:
        if not isinstance(request.model, str) or not request.model.strip():
            raise HTTPException(
                status_code=400,
                detail={
                    "trace_id": trace_id,
                    "status": "error",
                    "code": "model_required",
                    "message": "El contrato de /chat requiere un model explicito.",
                    "retrieval_status": retrieval_status,
                    "chunk_ids": [],
                    "document_ids": [],
                    "source_filenames": [],
                    "query_original": context.get("query_original"),
                    "use_rag": use_rag,
                    "warnings": [],
                },
            )
        provider, model = resolve_provider_model_fn(provider, request.model)
        if parsed_command is not None:
            command = parsed_command["command"]
            use_rag = False
            context["retrieval_status"] = "DISABLED"
            if command == CREATE_DOCUMENT_COMMAND:
                trace_source = "frontend"
                tool_called = "create_document"
                command_response, command_metadata = _run_create_document_command(
                    ask_chat_fn=ask_chat_fn,
                    create_document_tool_fn=create_document_tool_fn,
                    request=request,
                    trace_id=trace_id,
                    provider=provider,
                    model=model,
                    temperature=temperature,
                    top_p=top_p,
                    top_k=top_k,
                    effective_max_tokens=effective_max_tokens,
                )
            elif command in {IMAGE_COMMAND, ANIME_COMMAND}:
                trace_source = "chat"
                tool_called = "image_generation"
                content_type = "image"
                if parsed_command.get("instruction"):
                    image_trace_id = trace_id
                command_response, command_metadata = _run_image_command(
                    ask_chat_fn=ask_chat_fn,
                    run_image_request_fn=run_image_request_fn,
                    request=request,
                    trace_id=trace_id,
                    provider=provider,
                    model=model,
                    command=command,
                    image_model="anime" if command == ANIME_COMMAND else None,
                    effective_max_tokens=effective_max_tokens,
                    settings_obj=settings_obj,
                )
            else:
                raise HTTPException(status_code=400, detail={"code": "unknown_command"})
            retrieval_status = "DISABLED"
            answer_mode = command_response.answer_mode or "tool_result"
            final_answer = command_response.answer
            generation_latency_ms = command_metadata["generation_latency_ms"]
            tool_latency_ms = command_metadata["tool_latency_ms"]
            provider = command_metadata["provider"]
            model = command_metadata["model"]
            temperature = command_metadata["temperature"]
            top_p = command_metadata.get("top_p")
            top_k = command_metadata.get("top_k")
            effective_max_tokens = command_metadata["effective_max_tokens"]
            llm_metrics["tokens_input"] = command_metadata["tokens_input"]
            llm_metrics["tokens_output"] = command_metadata["tokens_output"]
            llm_metrics["tokens_total"] = command_metadata["tokens_total"]
            llm_metrics["prompt_eval_count"] = command_metadata["prompt_eval_count"]
            llm_metrics["eval_count"] = command_metadata["eval_count"]
            llm_metrics["prompt_eval_duration"] = command_metadata["prompt_eval_duration"]
            llm_metrics["eval_duration"] = command_metadata["eval_duration"]
            llm_metrics["total_duration"] = command_metadata["total_duration"]
            llm_metrics["load_duration"] = command_metadata["load_duration"]
            tool_called = command_response.tool_called
            tool_result_status = command_response.tool_result_status
            document_path = command_response.document_path
            document_filename = command_response.document_filename
            chars_written = command_response.chars_written
            overwrite_requested = command_response.overwrite_requested
            overwrite_applied = command_response.overwrite_applied
            overwrite_reason = command_response.overwrite_reason
            content_type = command_response.content_type
            image_filename = command_response.image_filename
            image_generation_time_seconds = command_response.image_generation_time_seconds
            command_response = command_response.model_copy(
                update={
                    "conversation_id": conversation_id,
                    "conversation_window": conversation_window,
                    "conversation_messages_used": 0,
                }
            )
            status = "ok"
            return command_response
        active_document_title = _normalize_active_document_title(request.active_document_title)
        use_active_context, active_context_reason = _should_use_active_context(
            query=request.message,
            active_document_id=request.active_document_id,
            active_document_title=active_document_title,
            active_corpus=request.active_corpus,
            last_source_intent=request.last_source_intent,
        )
        if use_rag:
            retrieval_started_at = time.perf_counter()
            retrieval_top_k = _resolve_retrieval_top_k(request.top_k)
            if settings_obj.use_remote_rag:
                remote_rag_kwargs = {
                    "query": request.message,
                    "top_k": retrieval_top_k,
                    "trace_id": trace_id,
                    "allowed_source_filenames": request.allowed_source_filenames,
                }
                if use_active_context and request.active_document_id is not None:
                    remote_rag_kwargs["active_document_id"] = request.active_document_id
                if use_active_context and active_document_title is not None:
                    remote_rag_kwargs["active_document_title"] = active_document_title
                if isinstance(request.active_corpus, str) and request.active_corpus.strip():
                    remote_rag_kwargs["active_corpus"] = request.active_corpus
                if isinstance(request.last_source_intent, str) and request.last_source_intent.strip():
                    remote_rag_kwargs["last_source_intent"] = request.last_source_intent
                context = query_remote_rag_fn(**remote_rag_kwargs)
            else:
                rag_kwargs = {
                    "limit": retrieval_top_k,
                    "allowed_source_filenames": request.allowed_source_filenames,
                    "active_corpus": request.active_corpus,
                    "last_source_intent": request.last_source_intent,
                }
                if request.active_document_id is not None or active_document_title is not None:
                    rag_kwargs.update(
                        active_document_id=request.active_document_id if use_active_context else None,
                        active_document_title=active_document_title if use_active_context else None,
                        allow_active_document_fallback=use_active_context,
                        active_context_reason=active_context_reason,
                    )
                context = build_document_prompt_fn(
                    request.message,
                    **rag_kwargs,
                )
            context.setdefault("status", context.get("retrieval_status", "unknown"))
            context.setdefault("prompt", request.message)
            context.setdefault("chunks", [])
            context.setdefault("warnings", [])
            context["active_document_id"] = request.active_document_id
            context["active_document_title"] = active_document_title
            context["active_context_used"] = bool(context.get("active_context_used"))
            context["active_context_reason"] = active_context_reason
            retrieval_status = _normalize_no_evidence_retrieval_status(str(context["status"]))
            context["retrieval_status"] = retrieval_status
            if context["status"] == "EVIDENCE_FOUND" and _should_force_no_evidence(
                request.message,
                context.get("chunks", []),
            ):
                retrieval_status = NO_EVIDENCE_MARKER
                context["retrieval_status"] = retrieval_status
            retrieval_latency_ms = int((time.perf_counter() - retrieval_started_at) * 1000)
        else:
            retrieval_status = "DISABLED"
            context["retrieval_status"] = retrieval_status

        if use_rag and retrieval_status in MARKER_ONLY_RETRIEVAL_STATUSES:
            final_answer = _no_evidence_answer()
            answer_mode = ANSWER_MODE_SAFE_REFUSAL
            safe_refusal_response = _build_safe_refusal_chat_response(
                trace_id=trace_id,
                context=context,
                provider=provider,
                model=model,
                temperature=temperature,
                temperature_ignored=temperature_ignored,
                use_rag=True,
                latency_ms=int((time.perf_counter() - started_at) * 1000),
                conversation_id=conversation_id,
                conversation_window=conversation_window,
                conversation_messages_used=conversation_messages_used,
            )
            warnings = [item for item in safe_refusal_response.warnings if isinstance(item, str)]
            status = "ok"
            return safe_refusal_response

        llm_started_at = time.perf_counter()
        llm_message = context["prompt"]
        if conversation_id and conversation_window > 0:
            conversation_history = _conversation_messages_from_runs(
                _conversation_runs_for_context(
                    list_chat_runs_fn=list_chat_runs_fn,
                    conversation_id=conversation_id,
                ),
                window=conversation_window,
            )
            conversation_messages_used = len(conversation_history)
            llm_message = _inject_conversation_history(llm_message, conversation_history)
        llm_use_rag = use_rag
        result = ask_chat_fn(
            message=llm_message,
            provider=provider,
            model=model,
            max_tokens=request.max_tokens,
            temperature=temperature,
            top_p=top_p,
            top_k=top_k,
            use_rag=llm_use_rag,
        )
        result["latency_ms"] = int((time.perf_counter() - llm_started_at) * 1000)
        generation_latency_ms += result["latency_ms"]
        llm_metrics["tokens_input"] = result.get("prompt_eval_count")
        llm_metrics["tokens_output"] = result.get("eval_count")
        llm_metrics["prompt_eval_count"] = result.get("prompt_eval_count")
        llm_metrics["eval_count"] = result.get("eval_count")
        llm_metrics["prompt_eval_duration"] = result.get("prompt_eval_duration")
        llm_metrics["eval_duration"] = result.get("eval_duration")
        llm_metrics["total_duration"] = result.get("total_duration")
        llm_metrics["load_duration"] = result.get("load_duration")
        # TODO: when the run schema can evolve safely, persist an explicit
        # observability_level to distinguish local runtime metrics from API-only providers.
        llm_metrics["tokens_total"] = (
            result.get("tokens_total")
            if isinstance(result.get("tokens_total"), (int, float))
            else None
        )
        if llm_metrics["tokens_total"] is None:
            prompt_eval_count = llm_metrics["tokens_input"]
            eval_count = llm_metrics["tokens_output"]
            if isinstance(prompt_eval_count, (int, float)) and isinstance(eval_count, (int, float)):
                llm_metrics["tokens_total"] = prompt_eval_count + eval_count
        response_provider = result.get("provider")
        if isinstance(response_provider, str) and response_provider.strip():
            provider = response_provider.strip().lower()
        model = result["model"]
        if isinstance(result.get("temperature"), (int, float)):
            temperature = float(result["temperature"])
        if isinstance(result.get("top_p"), (int, float)):
            top_p = float(result["top_p"])
        if isinstance(result.get("top_k"), int):
            top_k = result["top_k"]
        if isinstance(result.get("max_tokens"), int):
            effective_max_tokens = result["max_tokens"]
        if isinstance(result.get("temperature_ignored"), bool):
            temperature_ignored = result["temperature_ignored"]
        if isinstance(result.get("use_rag"), bool):
            use_rag = result["use_rag"]
        if temperature_ignored and "temperature_ignored_by_provider" not in warnings:
            warnings.append("temperature_ignored_by_provider")
        chunk_texts, chunk_ids, document_ids, source_filenames = _extract_chunk_response_data(context.get("chunks", [])) if use_rag else ([], [], [], [])
        context["chunk_ids"] = list(chunk_ids)
        context["document_ids"] = list(document_ids)
        context["source_filenames"] = list(source_filenames)
        response_payload = dict(result)
        response_payload.pop("retrieval_status", None)
        response_payload.pop("chunks", None)
        response_payload.pop("chunk_ids", None)
        response_payload.pop("document_ids", None)
        response_payload.pop("source_filenames", None)
        if not isinstance(response_payload.get("provider"), str) or not response_payload["provider"].strip():
            response_payload["provider"] = provider
        if not isinstance(response_payload.get("temperature"), (int, float)):
            response_payload["temperature"] = temperature
        if not isinstance(response_payload.get("temperature_ignored"), bool):
            response_payload["temperature_ignored"] = temperature_ignored
        if not isinstance(response_payload.get("use_rag"), bool):
            response_payload["use_rag"] = use_rag
        if use_rag and retrieval_status == "EVIDENCE_FOUND" and _is_marker_only_no_evidence_answer(
            response_payload.get("answer"),
        ):
            retrieval_status = NO_EVIDENCE_MARKER
            context["retrieval_status"] = retrieval_status
            final_answer = _no_evidence_answer()
            answer_mode = ANSWER_MODE_SAFE_REFUSAL
            safe_refusal_response = _build_safe_refusal_chat_response(
                trace_id=trace_id,
                context=context,
                provider=provider,
                model=model,
                temperature=temperature,
                temperature_ignored=temperature_ignored,
                use_rag=True,
                latency_ms=result["latency_ms"],
                conversation_id=conversation_id,
                conversation_window=conversation_window,
                conversation_messages_used=conversation_messages_used,
            )
            response_chunk_ids = list(safe_refusal_response.chunk_ids)
            warnings = [item for item in safe_refusal_response.warnings if isinstance(item, str)]
            status = "ok"
            return safe_refusal_response

        final_answer, answer_mode = _finalize_rag_answer(
            retrieval_status=retrieval_status,
            raw_answer=response_payload.get("answer"),
        )
        response_payload["answer"] = final_answer
        evidence_used = _evidence_used_from_payload(
            chunk_ids=chunk_ids,
            document_ids=document_ids,
            source_filenames=source_filenames,
        )
        fallback_used = _fallback_used_from_state(
            retrieval_status=retrieval_status,
            answer_mode=answer_mode,
            evidence_used=evidence_used,
        )

        chat_response = ChatResponse(
            trace_id=trace_id,
            **response_payload,
            retrieval_status=retrieval_status,
            answer_mode=answer_mode,
            query_original=context.get("query_original"),
            query_normalized=context.get("query_normalized"),
            query_terms=context.get("query_terms", []),
            quoted_terms=context.get("quoted_terms", []),
            source_intent=context.get("source_intent"),
            selected_corpus=context.get("selected_corpus"),
            active_document_id=context.get("active_document_id"),
            active_document_title=context.get("active_document_title"),
            active_context_used=bool(context.get("active_context_used")),
            active_context_reason=context.get("active_context_reason"),
            evidence_used=evidence_used,
            fallback_used=fallback_used,
            query_expansion_used=bool(context.get("query_expansion_used")),
            query_expansion_reason=context.get("query_expansion_reason"),
            expanded_query_terms=context.get("expanded_query_terms", []),
            candidate_filenames=context.get("candidate_filenames", []),
            selected_filenames=context.get("selected_filenames", []),
            chunks=chunk_texts,
            chunk_ids=chunk_ids,
            document_ids=document_ids,
            source_filenames=source_filenames,
            scores=context.get("scores", []),
            ranking_scores=context.get("ranking_scores", context.get("scores", [])),
            warnings=context.get("warnings", []),
            conversation_id=conversation_id,
            conversation_window=conversation_window,
            conversation_messages_used=conversation_messages_used,
        )
        final_answer = chat_response.answer
        warnings = [item for item in chat_response.warnings if isinstance(item, str)]
        response_chunk_ids = list(chat_response.chunk_ids)
        status = "ok"
        return chat_response

    except LLMClientError as exc:
        error_code = exc.code
        error_message = str(exc)
        raise HTTPException(
            status_code=exc.http_status,
            detail={
                "trace_id": trace_id,
                "status": "error",
                "code": exc.code,
                "message": "No se pudo generar respuesta del modelo.",
                "retrieval_status": retrieval_status,
                "chunk_ids": context.get("chunk_ids", []),
                "document_ids": context.get("document_ids", []),
                "source_filenames": context.get("source_filenames", []),
                "query_original": context.get("query_original"),
                "use_rag": use_rag,
                "warnings": context.get("warnings", []),
            },
        )
    except HTTPException as exc:
        detail = exc.detail if isinstance(exc.detail, dict) else {}
        if isinstance(detail, dict):
            error_code = detail.get("code") if isinstance(detail.get("code"), str) else error_code
            error_message = detail.get("message") if isinstance(detail.get("message"), str) else error_message
            command = detail.get("command") if isinstance(detail.get("command"), str) else command
            tool_called = detail.get("tool_called") if isinstance(detail.get("tool_called"), str) else tool_called
            tool_result_status = (
                detail.get("tool_result_status")
                if isinstance(detail.get("tool_result_status"), str)
                else tool_result_status
            )
            document_path = detail.get("document_path") if isinstance(detail.get("document_path"), str) else document_path
            document_filename = (
                detail.get("document_filename")
                if isinstance(detail.get("document_filename"), str)
                else document_filename
            )
            detail_retrieval_status = detail.get("retrieval_status")
            if isinstance(detail_retrieval_status, str) and detail_retrieval_status.strip():
                retrieval_status = detail_retrieval_status
        raise
    except Exception as exc:
        error_code = "chat_internal_error"
        error_message = str(exc)
        raise HTTPException(
            status_code=500,
            detail={
                "trace_id": trace_id,
                "status": "error",
                "code": "chat_internal_error",
                "message": str(exc),
                "retrieval_status": retrieval_status,
                "chunk_ids": context.get("chunk_ids", []),
                "document_ids": context.get("document_ids", []),
                "source_filenames": context.get("source_filenames", []),
                "query_original": context.get("query_original"),
                "use_rag": use_rag,
                "warnings": context.get("warnings", []),
            },
        )
    finally:
        trace_chunk_ids = response_chunk_ids or list(context.get("chunk_ids", []))
        evidence_used = _evidence_used_from_payload(
            chunk_ids=trace_chunk_ids,
            document_ids=context.get("document_ids", []),
            source_filenames=context.get("source_filenames", []),
        )
        fallback_used = _fallback_used_from_state(
            retrieval_status=retrieval_status,
            answer_mode=answer_mode,
            evidence_used=evidence_used,
        )
        fallback_reason = _fallback_reason_from_state(
            retrieval_status=retrieval_status,
            answer_mode=answer_mode,
            evidence_used=evidence_used,
        )
        trace_warnings = warnings or [item for item in context.get("warnings", []) if isinstance(item, str)]
        if temperature_ignored and "temperature_ignored_by_provider" not in trace_warnings:
            trace_warnings = [*trace_warnings, "temperature_ignored_by_provider"]
        trace_latency_ms = int((time.perf_counter() - started_at) * 1000)
        if persist_trace:
            try:
                _persist_chat_run(
                    save_chat_run_fn=save_chat_run_fn,
                    trace_id=trace_id,
                    request=request,
                    final_answer=final_answer,
                    content_type=content_type,
                    image_trace_id=image_trace_id,
                    image_filename=image_filename,
                    image_generation_time_seconds=image_generation_time_seconds,
                    provider=provider,
                    requested_model=requested_model,
                    model=model.strip() if isinstance(model, str) and model.strip() else None,
                    temperature=temperature,
                    max_tokens=effective_max_tokens,
                    top_p=top_p,
                    top_k=top_k,
                    status=status,
                    retrieval_status=retrieval_status,
                    chunk_ids=trace_chunk_ids,
                    document_ids=context.get("document_ids", []),
                    source_filenames=context.get("source_filenames", []),
                    latency_ms=trace_latency_ms,
                    generation_latency_ms=generation_latency_ms or None,
                    retrieval_latency_ms=retrieval_latency_ms,
                    tool_latency_ms=tool_latency_ms,
                    error_code=error_code,
                    error_message=error_message,
                    warnings=trace_warnings,
                    use_rag=use_rag,
                    evidence_used=evidence_used,
                    fallback_used=fallback_used,
                    fallback_reason=fallback_reason,
                    answer_mode=answer_mode,
                    tokens_input=llm_metrics["tokens_input"],
                    tokens_output=llm_metrics["tokens_output"],
                    tokens_total=llm_metrics["tokens_total"],
                    prompt_eval_count=llm_metrics["prompt_eval_count"],
                    eval_count=llm_metrics["eval_count"],
                    prompt_eval_duration=llm_metrics["prompt_eval_duration"],
                    eval_duration=llm_metrics["eval_duration"],
                    total_duration=llm_metrics["total_duration"],
                    load_duration=llm_metrics["load_duration"],
                    trace_source=trace_source,
                    command=command,
                    tool_called=tool_called,
                    tool_result_status=tool_result_status,
                    document_path=document_path,
                    document_filename=document_filename,
                    chars_written=chars_written,
                    overwrite_requested=overwrite_requested,
                    overwrite_applied=overwrite_applied,
                    overwrite_reason=overwrite_reason,
                    source_intent=context.get("source_intent"),
                    selected_corpus=context.get("selected_corpus"),
                    active_document_id=context.get("active_document_id"),
                    active_document_title=context.get("active_document_title"),
                    active_context_used=bool(context.get("active_context_used")),
                    ranking_scores=context.get("ranking_scores", context.get("scores", [])),
                    conversation_id=conversation_id,
                    conversation_window=conversation_window,
                    conversation_messages_used=conversation_messages_used,
                )
            except Exception as exc:
                log_event_fn(
                    component="fastapi.chat.trace",
                    event="fastapi.chat.trace.persist_failed",
                    trace_id=trace_id,
                    error_code="chat_trace_persist_failed",
                    error_message=str(exc),
                )
        log_event_fn(
            component="fastapi.chat",
            event="fastapi.chat.completed" if status == "ok" else "fastapi.chat.failed",
            trace_id=trace_id,
            endpoint="/chat",
            chat_id=request.chat_id,
            user_id=request.user_id,
            provider=provider,
            requested_model=requested_model,
            model=model,
            temperature=temperature,
            top_p=top_p,
            top_k=top_k,
            max_tokens=effective_max_tokens,
            temperature_ignored=temperature_ignored,
            use_rag=use_rag,
            status=status,
            latency_ms=trace_latency_ms,
            error_code=error_code,
            error_type=error_code,
            retrieval_status=retrieval_status,
            rag_enabled=use_rag,
            conversation_id=conversation_id,
            conversation_window=conversation_window,
            conversation_messages_used=conversation_messages_used,
            command=command,
            tool_called=tool_called,
            tool_result_status=tool_result_status,
            content_type=content_type,
            image_trace_id=image_trace_id,
            image_filename=image_filename,
            image_generation_time_seconds=image_generation_time_seconds,
            document_path=document_path,
            document_filename=document_filename,
            chars_written=chars_written,
            overwrite_requested=overwrite_requested,
            overwrite_applied=overwrite_applied,
            overwrite_reason=overwrite_reason,
            tool_latency_ms=tool_latency_ms,
            message_length=len(request.message),
            chunks_found=len(context.get("chunks", [])),
            query_original=context.get("query_original"),
            query_normalized=context.get("query_normalized"),
            query_terms=context.get("query_terms", []),
            quoted_terms=context.get("quoted_terms", []),
            source_intent=context.get("source_intent"),
            selected_corpus=context.get("selected_corpus"),
            active_document_id=context.get("active_document_id"),
            active_document_title=context.get("active_document_title"),
            active_context_used=bool(context.get("active_context_used")),
            active_context_reason=context.get("active_context_reason"),
            evidence_used=evidence_used,
            fallback_used=fallback_used,
            fallback_reason=fallback_reason,
            query_expansion_used=bool(context.get("query_expansion_used")),
            query_expansion_reason=context.get("query_expansion_reason"),
            expanded_query_terms=context.get("expanded_query_terms", []),
            candidate_filenames=context.get("candidate_filenames", []),
            selected_filenames=context.get("selected_filenames", []),
            chunk_ids=trace_chunk_ids,
            document_ids=context.get("document_ids", []),
            source_filenames=context.get("source_filenames", []),
            scores=context.get("scores", []),
            answer_mode=answer_mode,
            warnings=trace_warnings,
            final_message_preview=_message_preview(final_answer) if final_answer else "",
        )
