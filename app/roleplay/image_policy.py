from __future__ import annotations

import json
from dataclasses import dataclass

from app.roleplay.analyzer import ImageRecommendation
from app.roleplay.schemas import Character, RoleplayFrequency, SceneState


LOW_FREQUENCY_EVENTS = {
    "first_scene",
    "location_change",
    "appearance_change",
    "character_entry",
}


@dataclass(frozen=True)
class ImageDecision:
    should_generate: bool
    reason: str
    automatic: bool


def build_roleplay_image_source(
    *,
    character: Character,
    scene: SceneState,
    user_message: str,
    assistant_message: str,
) -> str:
    payload = {
        "CANONICAL_CHARACTER_IDENTITY": character.visual_identity or character.name,
        "SCENE_STATE": scene.model_dump(mode="json", exclude_none=True),
        "USER_VISUAL_REQUEST": user_message,
        "COMPLETED_ROLEPLAY_TEXT": assistant_message,
    }
    return json.dumps(payload, ensure_ascii=False, sort_keys=True)


def build_roleplay_message_image_source(
    *,
    character: Character,
    message_role: str,
    message_text: str,
) -> str:
    payload = {
        "CANONICAL_CHARACTER_IDENTITY": character.visual_identity or character.name,
        "SELECTED_MESSAGE_ROLE": message_role,
        "SELECTED_MESSAGE_TEXT": message_text,
        "VISUAL_STYLE": character.image_style,
    }
    return json.dumps(payload, ensure_ascii=False, sort_keys=True)


def decide_image(
    recommendation: ImageRecommendation,
    *,
    explicit_request: bool,
    auto_image_enabled: bool,
    frequency: RoleplayFrequency,
    current_turn: int,
    last_auto_image_turn: int | None,
    automatic_image_pending: bool,
    configured_cooldown: int,
) -> ImageDecision:
    if explicit_request:
        return ImageDecision(True, recommendation.reason or "explicit_request", False)
    if not auto_image_enabled:
        return ImageDecision(False, "auto_image_disabled", True)
    if automatic_image_pending:
        return ImageDecision(False, "automatic_image_already_pending", True)
    if not recommendation.should_generate:
        return ImageDecision(False, recommendation.reason or "analyzer_skipped", True)
    if frequency == "low" and (
        recommendation.event not in LOW_FREQUENCY_EVENTS or recommendation.importance < 0.75
    ):
        return ImageDecision(False, "low_frequency_threshold", True)
    if frequency == "medium" and recommendation.importance < 0.5:
        return ImageDecision(False, "medium_frequency_threshold", True)
    if frequency == "high" and recommendation.importance < 0.25:
        return ImageDecision(False, "high_frequency_threshold", True)

    cooldown = {
        "low": max(configured_cooldown, 5),
        "medium": configured_cooldown,
        "high": min(configured_cooldown, 1),
    }[frequency]
    if last_auto_image_turn is not None and current_turn - last_auto_image_turn < cooldown:
        return ImageDecision(False, "image_cooldown_active", True)
    return ImageDecision(True, recommendation.reason or recommendation.event, True)


def build_visual_prompt(
    *,
    character: Character,
    scene: SceneState,
    prompt_en: str,
    previous_prompt: str | None = None,
) -> str:
    clothing = scene.character_clothing or character.default_clothing
    if clothing == "none":
        clothing = "none (no clothing)"
    parts = [
        "MANDATORY VISUAL CONTINUITY. Follow every exact state below without substitution.",
        f"Canonical character identity (fixed): {character.visual_identity or character.name}.",
        f"Current clothing (exact): {clothing}.",
    ]
    if scene.character_appearance:
        parts.append(f"Current visible appearance (exact): {scene.character_appearance}.")
    if scene.current_action:
        parts.append(f"Current pose or action (exact): {scene.current_action}.")
    if scene.user_visible_description:
        parts.append(f"User visible appearance (exact): {scene.user_visible_description}.")
    if scene.location:
        parts.append(f"Current location (exact): {scene.location}.")
    if scene.time_of_day:
        parts.append(f"Current time: {scene.time_of_day}.")
    if scene.weather:
        parts.append(f"Current weather: {scene.weather}.")
    if scene.lighting:
        parts.append(f"Current lighting: {scene.lighting}.")
    if scene.mood:
        parts.append(f"Current mood: {scene.mood}.")
    if scene.important_objects:
        parts.append("Required objects: " + "; ".join(scene.important_objects) + ".")
    parts.append(f"Requested composition and context: {prompt_en.strip()}")
    if character.image_style:
        parts.append(f"Visual style: {character.image_style}.")
    if scene.visual_continuity_notes:
        parts.append("Continuity: " + "; ".join(scene.visual_continuity_notes) + ".")
    if previous_prompt:
        parts.append("Preserve established visual continuity from the previous image.")
    parts.append(
        "Do not change the exact identity, clothing, appearance, pose/action or location stated above."
    )
    return " ".join(part for part in parts if not part.endswith(": ."))


def build_negative_prompt(character: Character, recommendation: ImageRecommendation) -> str:
    return ", ".join(
        value.strip()
        for value in (character.negative_prompt, recommendation.negative_prompt_en or "")
        if value.strip()
    )
