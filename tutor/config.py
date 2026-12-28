"""Settings shared with compose.yaml through the .env file."""

import os
from pathlib import Path

from dotenv import dotenv_values

PROJECT_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = (
    Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share")
    / "local-language-tutor"
)


def read_settings(env_file: Path) -> dict[str, str]:
    """As podman-compose 1.0.6 reads them, or the containers would get other values.

    It uses the same parser, and .env wins over real environment variables.
    """
    values = {**os.environ, **dotenv_values(env_file)}
    return {key: value for key, value in values.items() if value is not None}


_values = read_settings(PROJECT_DIR / ".env")

LLM_MODEL = _values.get("LLM_MODEL", "gemma4:e4b")
SPEECH_URL = f"http://127.0.0.1:{_values.get('SPEECH_PORT', '8100')}"
OLLAMA_URL = f"http://127.0.0.1:{_values.get('OLLAMA_PORT', '11435')}"
