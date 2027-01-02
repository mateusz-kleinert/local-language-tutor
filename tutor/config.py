"""Settings from the environment, which compose.yaml sets for the app container."""

import os
from pathlib import Path

DATA_DIR = Path(os.environ.get("DATA_DIR") or "/data")
LLM_MODEL = os.environ.get("LLM_MODEL") or "gemma4:e4b"
SPEECH_URL = os.environ.get("SPEECH_URL") or "http://speech:8000"
OLLAMA_URL = os.environ.get("OLLAMA_URL") or "http://ollama:11434"
