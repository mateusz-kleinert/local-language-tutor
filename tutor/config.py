"""Settings shared with compose.yaml through the .env file."""

import os
from pathlib import Path

PROJECT_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = (
    Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share")
    / "local-language-tutor"
)


def _read_env_file(path: Path) -> dict[str, str]:
    if not path.exists():
        return {}
    pairs = (
        line.split("=", 1)
        for line in path.read_text().splitlines()
        if "=" in line and not line.lstrip().startswith("#")
    )
    return {key.strip(): value.strip() for key, value in pairs}


# Real environment variables win over .env, as they do in compose.
_values = {**_read_env_file(PROJECT_DIR / ".env"), **os.environ}

LLM_MODEL = _values.get("LLM_MODEL", "gemma4:e4b")
SPEECH_URL = f"http://127.0.0.1:{_values.get('SPEECH_PORT', '8100')}"
OLLAMA_URL = f"http://127.0.0.1:{_values.get('OLLAMA_PORT', '11435')}"
