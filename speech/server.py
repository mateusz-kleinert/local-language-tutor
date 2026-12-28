"""Speech service: faster-whisper for recognition, Piper for synthesis."""

import io
import os
import re
import tempfile
import threading
import wave
from pathlib import Path

import numpy as np
from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.concurrency import run_in_threadpool
from faster_whisper import WhisperModel, decode_audio
from piper import PiperVoice
from piper.download_voices import download_voice
from pydantic import BaseModel

WHISPER_MODEL = os.environ.get("WHISPER_MODEL", "large-v3-turbo")
COMPUTE_TYPE = os.environ.get("WHISPER_COMPUTE_TYPE", "int8_float16")
VOICE_DIR = Path("/models/piper")
VOICE_DIR.mkdir(parents=True, exist_ok=True)
VOICE_NAME = re.compile(r"[a-z]{2,3}_[A-Z]{2}-\w+-(x_low|low|medium|high)")

whisper = WhisperModel(
    WHISPER_MODEL,
    device="cuda",
    compute_type=COMPUTE_TYPE,
    download_root="/models/whisper",
)
# The first run initialises CUDA and takes seconds, so do it before going ready.
whisper.detect_language(np.zeros(16000, dtype=np.float32))
voices: dict[str, PiperVoice] = {}
whisper_lock = threading.Lock()
voice_lock = threading.Lock()

app = FastAPI()


@app.get("/health")
def health():
    return {"status": "ok", "whisper": WHISPER_MODEL, "compute_type": COMPUTE_TYPE}


def recognise(data: bytes, languages: list[str]) -> dict:
    try:
        audio = decode_audio(io.BytesIO(data))
    except Exception as error:
        raise HTTPException(422, f"Could not read the audio: {error}")
    with whisper_lock:
        # Only the learner's two languages are possible, so ignore the others.
        _, _, scores = whisper.detect_language(audio)
        scores = dict(scores)
        language = max(languages, key=lambda code: scores.get(code, 0.0))
        segments, _ = whisper.transcribe(
            audio,
            language=language,
            vad_filter=True,
            condition_on_previous_text=False,
        )
        text = " ".join(segment.text.strip() for segment in segments).strip()
    return {"text": text, "language": language}


@app.post("/transcribe")
async def transcribe(request: Request, languages: str):
    codes = [code for code in languages.split(",") if code]
    if not codes:
        raise HTTPException(422, "No languages given")
    return await run_in_threadpool(recognise, await request.body(), codes)


def load_voice(name: str) -> PiperVoice:
    if name in voices:
        return voices[name]
    model = VOICE_DIR / f"{name}.onnx"
    if not model.exists():
        # Download aside, so an interrupted download never looks complete.
        with tempfile.TemporaryDirectory(dir=VOICE_DIR) as tmp:
            download_voice(name, Path(tmp))
            (Path(tmp) / f"{name}.onnx.json").rename(VOICE_DIR / f"{name}.onnx.json")
            (Path(tmp) / f"{name}.onnx").rename(model)
    voices[name] = PiperVoice.load(model)
    return voices[name]


class SpeakRequest(BaseModel):
    text: str
    voice: str


@app.post("/speak")
def speak(request: SpeakRequest):
    if not VOICE_NAME.fullmatch(request.voice):
        raise HTTPException(422, "Invalid voice name")
    with voice_lock:
        try:
            voice = load_voice(request.voice)
        except Exception as error:
            raise HTTPException(502, f"Could not load voice {request.voice}: {error}")
        buffer = io.BytesIO()
        with wave.open(buffer, "wb") as wav:
            voice.synthesize_wav(request.text, wav)
    return Response(buffer.getvalue(), media_type="audio/wav")
