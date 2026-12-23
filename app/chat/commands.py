from __future__ import annotations

CREATE_DOCUMENT_COMMAND = "creardoc"
CREATE_DOCUMENT_PREFIX = "/creardoc"
IMAGE_COMMAND = "image"
IMAGE_PREFIX = "/imagen"
ANIME_COMMAND = "anime"
ANIME_PREFIX = "/anime"

_COMMANDS = {
    CREATE_DOCUMENT_PREFIX: CREATE_DOCUMENT_COMMAND,
    IMAGE_PREFIX: IMAGE_COMMAND,
    ANIME_PREFIX: ANIME_COMMAND,
}


def parse_chat_command(message: str) -> dict[str, str] | None:
    if not isinstance(message, str):
        return None

    stripped_message = message.strip()
    if not stripped_message:
        return None

    parts = stripped_message.split(maxsplit=1)
    command = _COMMANDS.get(parts[0].casefold())
    if command is None:
        return None

    instruction = parts[1].strip() if len(parts) == 2 else ""
    return {
        "command": command,
        "instruction": instruction,
    }
