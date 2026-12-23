from __future__ import annotations

import json
import logging
import secrets
import time
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from typing import Any

from fastapi import HTTPException

from app.adapters.ollama_client import stream_chat as ollama_stream_chat
from app.adapters import comfyui_client
from app import image_runtime
from app.config import settings
from app.llm_client import (
    ROLEPLAY_FINAL_IMAGE_COMPOSER_SYSTEM_PROMPT,
    ROLEPLAY_IMAGE_PROMPT_SYSTEM_PROMPT,
    ROLEPLAY_MESSAGE_IMAGE_PROMPT_SYSTEM_PROMPT,
    build_image_prompt,
)
from app.llm_errors import LLMClientError
from app.observability.logging import log_event
from app.roleplay.analyzer import (
    AnalyzerContractError,
    accepted_memory_candidates,
    apply_explicit_clothing_request,
    apply_scene_patch,
    run_post_turn_analyzer,
    summarize_roleplay,
)
from app.roleplay.context import ContextBundle, build_roleplay_context, estimate_tokens
from app.roleplay.image_policy import (
    build_negative_prompt,
    build_roleplay_image_source,
    build_roleplay_message_image_source,
    build_visual_prompt,
    decide_image,
)
from app.roleplay.image_service import CharacterImageService
from app.roleplay.schemas import (
    Character,
    Message,
    RoleplayChatRequest,
    RoleplayImage,
    RoleplayImageRequest,
    RoleplayRegenerateRequest,
    Session,
    SessionPatch,
)
from app.schemas import ImageGenerationRequest
from app.roleplay.store import RoleplayStore, RoleplayStoreError


@dataclass(frozen=True)
class PreparedTurn:
    session: Session
    character: Character
    user_message: Message
    assistant_message: Message
    generation_token: int
    context: ContextBundle
    model: str
    temperature: float
    debug: bool
    explicit_image: bool = False
    regenerating: bool = False
    previous_content: str = ""


def encode_sse(event: str, data: dict[str, Any], *, event_id: str) -> str:
    payload = json.dumps(data, ensure_ascii=False, separators=(",", ":"), default=str)
    return f"id: {event_id}\nevent: {event}\ndata: {payload}\n\n"


class RoleplayService:
    def __init__(
        self,
        store: RoleplayStore,
        *,
        stream_chat_fn: Callable[..., Iterator[str]] = ollama_stream_chat,
        analyzer_fn: Callable[..., Any] = run_post_turn_analyzer,
        summarize_fn: Callable[..., str] = summarize_roleplay,
        image_runner: Callable[..., Any] = image_runtime.run_image_request,
        image_prompt_fn: Callable[..., dict] = build_image_prompt,
        character_image_service: CharacterImageService | None = None,
        image_output_loader: Callable[..., dict[str, Any]] | None = None,
        settings_obj=settings,
        monotonic_fn: Callable[[], float] = time.monotonic,
        new_seed_fn: Callable[[], int] | None = None,
    ) -> None:
        self.store = store
        self.stream_chat_fn = stream_chat_fn
        self.analyzer_fn = analyzer_fn
        self.summarize_fn = summarize_fn
        self.image_runner = image_runner
        self.image_prompt_fn = image_prompt_fn
        self.settings = settings_obj
        self.character_image_service = character_image_service or CharacterImageService(
            store,
            settings_obj=settings_obj,
        )
        self.image_output_loader = image_output_loader
        if image_output_loader is None and image_runner is image_runtime.run_image_request:
            self.image_output_loader = comfyui_client.get_output_image
        self.monotonic = monotonic_fn
        self.new_seed = new_seed_fn or (lambda: secrets.randbelow(2**63))

    def _roleplay_model(self, requested_model: str | None) -> str:
        model = requested_model or self.settings.effective_roleplay_model()
        allowed = set(self.settings.effective_roleplay_allowed_models())
        if not model:
            raise RoleplayStoreError("roleplay_model_required", "Configura un modelo Ollama para RolChat")
        if model not in allowed:
            raise RoleplayStoreError(
                "roleplay_model_not_allowed",
                "RolChat solo permite los modelos uncensored configurados",
            )
        return model

    def prepare_turn(self, session_id: str, request: RoleplayChatRequest) -> PreparedTurn:
        model = self._roleplay_model(request.model)
        token, user_message, assistant_message = self.store.begin_turn(session_id, request.message)
        try:
            session = self.store.get_session(session_id)
            character = self.store.get_character(str(session.character_id))
            context = self._context(
                character=character,
                session=session,
                user_message=user_message,
            )
        except Exception:
            self.store.fail_turn(
                session_id,
                generation_token=token,
                assistant_message_id=str(assistant_message.id),
                error_code="context_build_failed",
            )
            raise
        return PreparedTurn(
            session=session,
            character=character,
            user_message=user_message,
            assistant_message=assistant_message,
            generation_token=token,
            context=context,
            model=model,
            temperature=request.temperature,
            debug=request.debug,
            explicit_image=request.explicit_image,
        )

    def prepare_regeneration(
        self,
        message_id: str,
        request: RoleplayRegenerateRequest,
    ) -> PreparedTurn:
        model = self._roleplay_model(request.model)
        token, user_message, assistant_message = self.store.begin_regeneration(message_id)
        session_id = str(assistant_message.session_id)
        try:
            session = self.store.get_session(session_id)
            character = self.store.get_character(str(session.character_id))
            context = self._context(
                character=character,
                session=session,
                user_message=user_message,
            )
        except Exception:
            self.store.fail_regeneration(
                generation_token=token,
                assistant_message_id=str(assistant_message.id),
                previous_content=assistant_message.content,
                error_code="context_build_failed",
            )
            raise
        return PreparedTurn(
            session=session,
            character=character,
            user_message=user_message,
            assistant_message=assistant_message,
            generation_token=token,
            context=context,
            model=model,
            temperature=request.temperature,
            debug=request.debug,
            explicit_image=False,
            regenerating=True,
            previous_content=assistant_message.content,
        )

    def _context(
        self,
        *,
        character: Character,
        session: Session,
        user_message: Message,
    ) -> ContextBundle:
        return build_roleplay_context(
            character=character,
            session=session,
            memories=self.store.list_memories(str(session.id)),
            messages=self.store.list_messages(
                str(session.id),
                before_ordinal=user_message.ordinal,
            ),
            new_message=user_message.content,
            recent_limit=self.settings.roleplay_recent_messages,
            memory_limit=self.settings.roleplay_memory_limit,
            max_context_tokens=self.settings.roleplay_summary_trigger_tokens,
        )

    def stream_prepared_turn(self, prepared: PreparedTurn) -> Iterator[str]:
        session_id = str(prepared.session.id)
        message_id = str(prepared.assistant_message.id)
        started_at = self.monotonic()
        first_token_at: float | None = None
        chunks: list[str] = []
        sequence = 0

        def event(name: str, payload: dict[str, Any]) -> str:
            nonlocal sequence
            sequence += 1
            return encode_sse(name, payload, event_id=f"{message_id}:{sequence}")

        yield event(
            "message.started",
            {
                "session_id": session_id,
                "user_message_id": str(prepared.user_message.id),
                "message_id": message_id,
                "model": prepared.model,
                "regenerating": prepared.regenerating,
            },
        )
        stream_messages = [*prepared.context.recent_messages]
        stream_messages.append({"role": "user", "content": prepared.user_message.content})
        try:
            for delta in self.stream_chat_fn(
                stream_messages,
                model=prepared.model,
                temperature=prepared.temperature,
                top_p=0.9,
                top_k=40,
                num_predict=self.settings.max_tokens,
                system_prompt=prepared.context.system_prompt,
                timeout_seconds=self.settings.ollama_timeout_seconds,
            ):
                if not isinstance(delta, str) or not delta:
                    continue
                if first_token_at is None:
                    first_token_at = self.monotonic()
                chunks.append(delta)
                yield event("message.delta", {"message_id": message_id, "delta": delta})
            content = "".join(chunks).strip()
            if not content:
                raise LLMClientError("llm_missing_content", "Ollama no devolvió contenido")
            completed_at = self.monotonic()
            metadata = {
                "model": prepared.model,
                "temperature": prepared.temperature,
                "first_token_ms": round(((first_token_at or completed_at) - started_at) * 1000),
                "duration_ms": round((completed_at - started_at) * 1000),
                "selected_memory_ids": list(prepared.context.selected_memory_ids),
                "context_estimated_tokens": prepared.context.estimated_tokens,
            }
            if prepared.regenerating:
                completed_message = self.store.complete_regeneration(
                    generation_token=prepared.generation_token,
                    assistant_message_id=message_id,
                    content=content,
                    metadata=metadata,
                )
                completed_session = self.store.get_session(session_id)
            else:
                completed_message, completed_session = self.store.complete_turn(
                    session_id,
                    generation_token=prepared.generation_token,
                    assistant_message_id=message_id,
                    content=content,
                    metadata=metadata,
                )
            yield event(
                "message.completed",
                {
                    "message": completed_message.model_dump(mode="json"),
                    "turn_count": completed_session.turn_count,
                },
            )
        except GeneratorExit:
            if prepared.regenerating:
                self.store.fail_regeneration(
                    generation_token=prepared.generation_token,
                    assistant_message_id=message_id,
                    previous_content=prepared.previous_content,
                    error_code="generation_cancelled",
                )
            else:
                self.store.fail_turn(
                    session_id,
                    generation_token=prepared.generation_token,
                    assistant_message_id=message_id,
                    error_code="generation_cancelled",
                )
            raise
        except Exception as exc:
            error_code = getattr(exc, "code", "roleplay_generation_failed")
            if prepared.regenerating:
                self.store.fail_regeneration(
                    generation_token=prepared.generation_token,
                    assistant_message_id=message_id,
                    previous_content=prepared.previous_content,
                    error_code=error_code,
                )
            else:
                self.store.fail_turn(
                    session_id,
                    generation_token=prepared.generation_token,
                    assistant_message_id=message_id,
                    error_code=error_code,
                )
            log_event(
                component="roleplay.chat",
                event="message_failed",
                level=logging.WARNING,
                session_id=session_id,
                message_id=message_id,
                error_code=error_code,
            )
            yield event(
                "message.failed",
                {"session_id": session_id, "message_id": message_id, "code": error_code},
            )
            return

        yield from self._analyze(prepared, content, completed_session, event)

    def _analyze(
        self,
        prepared: PreparedTurn,
        content: str,
        completed_session: Session,
        event: Callable[[str, dict[str, Any]], str],
    ) -> Iterator[str]:
        session_id = str(prepared.session.id)
        message_id = str(prepared.assistant_message.id)
        analysis_started = self.monotonic()
        try:
            analyzer_model = self._roleplay_model(self.settings.effective_roleplay_analyzer_model())
            analysis = self.analyzer_fn(
                user_message=prepared.user_message.content,
                assistant_message=content,
                previous_scene=prepared.session.scene_state,
                model=analyzer_model,
                source_message_ids=(str(prepared.user_message.id), message_id),
                explicit_visual_request=prepared.explicit_image,
                timeout_seconds=self.settings.roleplay_analyzer_timeout_seconds,
            )
            previous_memories = self.store.list_memories(session_id)
            accepted = accepted_memory_candidates(analysis.memory_candidates, previous_memories)
            scene_patch = apply_explicit_clothing_request(
                analysis.scene_patch,
                user_message=prepared.user_message.content,
            )
            scene = apply_scene_patch(
                completed_session.scene_state,
                scene_patch,
                source_message_id=prepared.assistant_message.id,
            )
            inserted = self.store.apply_analysis(
                session_id,
                scene_state=scene,
                memories=accepted,
            )
            self.store.record_analysis_effects(
                message_id,
                previous_scene=completed_session.scene_state,
                applied_scene=scene,
                memory_ids=[str(memory.id) for memory in inserted],
            )
            try:
                summary_updated = self._maybe_summarize(
                    session_id=session_id,
                    model=analyzer_model,
                    requested=analysis.summary_needed,
                )
            except Exception as summary_exc:
                summary_updated = False
                log_event(
                    component="roleplay.summary",
                    event="summary_failed",
                    level=logging.WARNING,
                    session_id=session_id,
                    message_id=message_id,
                    error_type=type(summary_exc).__name__,
                )
            duration_ms = round((self.monotonic() - analysis_started) * 1000)
            log_event(
                component="roleplay.analyzer",
                event="analysis_completed",
                session_id=session_id,
                message_id=message_id,
                duration_ms=duration_ms,
                memories_created=len(inserted),
                image_recommended=analysis.image.should_generate,
                image_reason=analysis.image.reason,
            )
            payload: dict[str, Any] = {
                "status": "completed",
                "session_id": session_id,
                "message_id": message_id,
                "scene_state": scene.model_dump(mode="json"),
                "memory_ids": [str(memory.id) for memory in inserted],
                "summary_updated": summary_updated,
                "image_recommendation": analysis.image.model_dump(mode="json"),
                "duration_ms": duration_ms,
            }
            last_auto_turn, automatic_pending = self.store.image_policy_state(session_id)
            image_decision = decide_image(
                analysis.image,
                explicit_request=prepared.explicit_image,
                auto_image_enabled=completed_session.auto_image_enabled,
                frequency=completed_session.image_frequency,
                current_turn=completed_session.turn_count,
                last_auto_image_turn=last_auto_turn,
                automatic_image_pending=automatic_pending,
                configured_cooldown=getattr(self.settings, "roleplay_image_cooldown_turns", 3),
            )
            payload["image_decision"] = {
                "should_generate": image_decision.should_generate,
                "reason": image_decision.reason,
                "automatic": image_decision.automatic,
            }
            if prepared.debug:
                payload["context"] = {
                    "selected_memory_ids": list(prepared.context.selected_memory_ids),
                    "memory_audit": [audit.__dict__ for audit in prepared.context.memory_audit],
                    "estimated_tokens": prepared.context.estimated_tokens,
                }
            yield event("analysis.completed", payload)
            if image_decision.should_generate:
                yield from self._stream_analysis_image(
                    prepared=prepared,
                    completed_content=content,
                    scene=scene,
                    recommendation=analysis.image,
                    automatic=image_decision.automatic,
                    event=event,
                )
        except Exception as exc:
            code = (
                "analyzer_invalid_json"
                if isinstance(exc, AnalyzerContractError)
                else "analyzer_failed"
            )
            log_event(
                component="roleplay.analyzer",
                event="analysis_failed",
                level=logging.WARNING,
                session_id=session_id,
                message_id=message_id,
                error_code=code,
                error_type=type(exc).__name__,
            )
            yield event(
                "analysis.completed",
                {
                    "status": "skipped",
                    "session_id": session_id,
                    "message_id": message_id,
                    "code": code,
                },
            )

    def _maybe_summarize(self, *, session_id: str, model: str, requested: bool) -> bool:
        messages = [message for message in self.store.list_messages(session_id) if message.status == "completed"]
        total_tokens = estimate_tokens("\n".join(message.content for message in messages))
        if not requested and total_tokens < self.settings.roleplay_summary_trigger_tokens:
            return False
        older = messages[: -self.settings.roleplay_recent_messages]
        if not older:
            return False
        session = self.store.get_session(session_id)
        summary = self.summarize_fn(
            current_summary=session.summary,
            older_messages=[{"role": message.role, "content": message.content} for message in older],
            model=model,
            timeout_seconds=self.settings.roleplay_analyzer_timeout_seconds,
        )
        self.store.update_session(session_id, SessionPatch(summary=summary))
        return True

    def prepare_manual_image(
        self,
        message_id: str,
        request: RoleplayImageRequest,
    ) -> RoleplayImage:
        source_message = self.store.get_message(message_id)
        if source_message.status != "completed":
            raise RoleplayStoreError(
                "image_source_not_completed",
                "Solo se puede generar una imagen desde un mensaje completado",
            )
        session = self.store.get_session(str(source_message.session_id))
        character = self.store.get_character(str(session.character_id))
        if request.prompt_en:
            prompt = request.prompt_en
        else:
            prompt_fragment = self._adapt_visual_prompt(
                build_roleplay_message_image_source(
                    character=character,
                    message_role=source_message.role,
                    message_text=source_message.content,
                ),
                system_prompt=ROLEPLAY_MESSAGE_IMAGE_PROMPT_SYSTEM_PROMPT,
            )
            prompt = self._adapt_visual_prompt(
                prompt_fragment,
                system_prompt=ROLEPLAY_FINAL_IMAGE_COMPOSER_SYSTEM_PROMPT,
            )
        negative_prompt = "\n".join(
            part for part in (character.negative_prompt, request.negative_prompt_en or "") if part
        )
        return self._create_image_record(
            session=session,
            character=character,
            source_message_id=message_id,
            prompt=prompt,
            negative_prompt=negative_prompt,
            automatic=False,
            request=request,
        )

    def retry_image(self, image_id: str) -> RoleplayImage:
        return self.store.retry_image(image_id)

    def process_image(self, image_id: str) -> RoleplayImage:
        image = self.store.start_image(image_id)
        return self._run_started_image(image)

    def _stream_analysis_image(
        self,
        *,
        prepared: PreparedTurn,
        completed_content: str,
        scene,
        recommendation,
        automatic: bool,
        event: Callable[[str, dict[str, Any]], str],
    ) -> Iterator[str]:
        try:
            prompt_fragment = self._adapt_visual_prompt(
                build_roleplay_image_source(
                    character=prepared.character,
                    scene=scene,
                    user_message=prepared.user_message.content,
                    assistant_message=completed_content,
                )
            )
            assembled_prompt = build_visual_prompt(
                character=prepared.character,
                scene=scene,
                prompt_en=prompt_fragment,
            )
            prompt = self._adapt_visual_prompt(
                assembled_prompt,
                system_prompt=ROLEPLAY_FINAL_IMAGE_COMPOSER_SYSTEM_PROMPT,
            )
            negative_prompt = build_negative_prompt(prepared.character, recommendation)
            session = self.store.get_session(str(prepared.session.id))
            image = self._create_image_record(
                session=session,
                character=prepared.character,
                source_message_id=str(prepared.assistant_message.id),
                prompt=prompt,
                negative_prompt=negative_prompt,
                automatic=automatic,
                request=RoleplayImageRequest(),
            )
            yield event("image.queued", {"image": image.model_dump(mode="json")})
            image = self.store.start_image(str(image.id))
            yield event("image.generating", {"image": image.model_dump(mode="json")})
            image = self._run_started_image(image)
            yield event(
                "image.completed" if image.status == "completed" else "image.failed",
                {"image": image.model_dump(mode="json")},
            )
        except Exception as exc:
            log_event(
                component="roleplay.image",
                event="image_enqueue_failed",
                level=logging.WARNING,
                session_id=str(prepared.session.id),
                message_id=str(prepared.assistant_message.id),
                error_code=getattr(exc, "code", "image_enqueue_failed"),
            )
            yield event(
                "image.failed",
                {
                    "session_id": str(prepared.session.id),
                    "message_id": str(prepared.assistant_message.id),
                    "code": getattr(exc, "code", "image_enqueue_failed"),
                },
            )

    def _adapt_visual_prompt(
        self,
        content: str,
        *,
        system_prompt: str = ROLEPLAY_IMAGE_PROMPT_SYSTEM_PROMPT,
    ) -> str:
        result = self.image_prompt_fn(
            content,
            model=self._roleplay_model(self.settings.effective_roleplay_model()),
            max_tokens=400,
            system_prompt=system_prompt,
        )
        answer = result.get("answer") if isinstance(result, dict) else None
        if not isinstance(answer, str) or not answer.strip():
            raise RoleplayStoreError("image_prompt_invalid", "No se pudo construir el prompt visual")
        return answer.strip()

    def _create_image_record(
        self,
        *,
        session: Session,
        character: Character,
        source_message_id: str,
        prompt: str,
        negative_prompt: str,
        automatic: bool,
        request: RoleplayImageRequest,
    ) -> RoleplayImage:
        model = request.model or self.settings.image_default_model
        if request.seed is not None:
            seed = request.seed
        elif character.default_seed is not None:
            seed = character.default_seed
        else:
            previous_images = self.store.list_images(str(session.id))
            seed = previous_images[-1].seed if previous_images else self.new_seed()
        reference = self.character_image_service.resolve_reference_image(
            str(character.id),
            session_id=str(session.id),
            requested_image_id=request.reference_image_id,
        )
        return self.store.create_image(
            session_id=str(session.id),
            source_message_id=source_message_id,
            prompt=prompt,
            negative_prompt=negative_prompt,
            workflow=f"controlled:{model}",
            model=model,
            seed=seed,
            width=request.width or self.settings.image_default_width,
            height=request.height or self.settings.image_default_height,
            steps=request.steps or self.settings.image_default_steps,
            automatic=automatic,
            reference_image_id=reference.id if reference is not None else None,
        )

    def _run_started_image(self, image: RoleplayImage) -> RoleplayImage:
        started_at = self.monotonic()
        try:
            generation_context = None
            if image.reference_image_id is not None or self.image_output_loader is not None:
                generation_context = self.character_image_service.build_generation_context(
                    str(image.session_id),
                    requested_image_id=image.reference_image_id,
                )
            runner_options: dict[str, Any] = {
                "trace_id": str(image.id),
                "source": "api",
                "command": "image",
                "settings_obj": self.settings,
            }
            if generation_context is not None and generation_context.reference_image_path is not None:
                runner_options["reference_image_path"] = generation_context.reference_image_path
            result = self.image_runner(
                ImageGenerationRequest(
                    prompt=image.prompt,
                    negative_prompt=image.negative_prompt or None,
                    model=image.model,
                    width=image.width,
                    height=image.height,
                    steps=image.steps,
                    seed=image.seed,
                ),
                **runner_options,
            )
            filename = getattr(result, "image_filename", None)
            job_id = getattr(result, "trace_id", None) or str(image.id)
            if not isinstance(filename, str) or not filename:
                raise RoleplayStoreError("image_output_missing", "ComfyUI no devolvió una imagen")
            character_image_id = None
            if self.image_output_loader is not None:
                if generation_context is None:
                    generation_context = self.character_image_service.build_generation_context(
                        str(image.session_id),
                        requested_image_id=image.reference_image_id,
                    )
                output = self.image_output_loader(filename, settings_obj=self.settings)
                content = output.get("content") if isinstance(output, dict) else None
                media_type = output.get("media_type") if isinstance(output, dict) else None
                if not isinstance(content, bytes) or not content:
                    raise RoleplayStoreError(
                        "image_output_invalid",
                        "ComfyUI no devolvió bytes de imagen persistibles",
                    )
                persisted = self.character_image_service.register_generated_image(
                    generation_context.character_id,
                    content=content,
                    source_filename=filename,
                    declared_mime=media_type if isinstance(media_type, str) else None,
                )
                character_image_id = persisted.id
            completed = self.store.complete_image(
                str(image.id),
                job_id=str(job_id),
                output_filename=filename,
                character_image_id=character_image_id,
            )
            log_event(
                component="roleplay.image",
                event="image_completed",
                session_id=str(image.session_id),
                message_id=str(image.source_message_id),
                image_id=str(image.id),
                job_id=str(job_id),
                duration_ms=round((self.monotonic() - started_at) * 1000),
            )
            return completed
        except Exception as exc:
            detail = exc.detail if isinstance(exc, HTTPException) and isinstance(exc.detail, dict) else {}
            code = detail.get("code") or getattr(exc, "code", "image_generation_failed")
            message = detail.get("message") or getattr(exc, "message", "No se pudo generar la imagen")
            try:
                failed = self.store.fail_image(
                    str(image.id),
                    error_code=str(code),
                    error_message=str(message),
                )
            except RoleplayStoreError:
                return self.store.get_image(str(image.id))
            log_event(
                component="roleplay.image",
                event="image_failed",
                level=logging.WARNING,
                session_id=str(image.session_id),
                message_id=str(image.source_message_id),
                image_id=str(image.id),
                duration_ms=round((self.monotonic() - started_at) * 1000),
                error_code=code,
            )
            return failed
