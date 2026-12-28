"""Recording and playback through PulseAudio's simple API.

Uses the libpulse-simple library already present on the system, which reaches
the Windows microphone and speakers through WSLg.
"""

import ctypes
import io
import threading
import time
import wave

SAMPLE_RATE = 16000  # What Whisper expects
_PLAYBACK, _RECORD = 1, 2
_S16LE = 3
_DEFAULT = 0xFFFFFFFF
_TAIL_CHUNKS = 4  # 200 ms


class AudioError(Exception):
    """A problem to show to the user as it is."""


class _SampleSpec(ctypes.Structure):
    _fields_ = [
        ("format", ctypes.c_int),
        ("rate", ctypes.c_uint32),
        ("channels", ctypes.c_uint8),
    ]


class _BufferAttr(ctypes.Structure):
    _fields_ = [
        ("maxlength", ctypes.c_uint32),
        ("tlength", ctypes.c_uint32),
        ("prebuf", ctypes.c_uint32),
        ("minreq", ctypes.c_uint32),
        ("fragsize", ctypes.c_uint32),
    ]


def _load():
    try:
        lib = ctypes.CDLL("libpulse-simple.so.0")
        pulse = ctypes.CDLL("libpulse.so.0")
    except OSError as error:
        raise AudioError(
            "libpulse is missing. Install it with 'sudo apt install libpulse0'."
        ) from error
    lib.pa_simple_new.restype = ctypes.c_void_p
    lib.pa_simple_new.argtypes = [
        ctypes.c_char_p,
        ctypes.c_char_p,
        ctypes.c_int,
        ctypes.c_char_p,
        ctypes.c_char_p,
        ctypes.POINTER(_SampleSpec),
        ctypes.c_void_p,
        ctypes.POINTER(_BufferAttr),
        ctypes.POINTER(ctypes.c_int),
    ]
    for name in ("pa_simple_read", "pa_simple_write"):
        getattr(lib, name).argtypes = [
            ctypes.c_void_p,
            ctypes.c_char_p,
            ctypes.c_size_t,
            ctypes.POINTER(ctypes.c_int),
        ]
    for name in ("pa_simple_drain", "pa_simple_flush"):
        getattr(lib, name).argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_int)]
    lib.pa_simple_free.argtypes = [ctypes.c_void_p]
    lib.pa_simple_free.restype = None
    pulse.pa_strerror.restype = ctypes.c_char_p
    return lib, pulse


class _Stream:
    """One mono 16-bit stream. Use as a context manager."""

    def __init__(self, direction: int, rate: int):
        self._lib, self._pulse = _load()
        self._error = ctypes.c_int()
        self.chunk = rate // 20 * 2  # 50 ms, in whole 16-bit samples
        spec = _SampleSpec(_S16LE, rate, 1)
        # Short buffers, so that stopping takes effect at once.
        attr = _BufferAttr(_DEFAULT, self.chunk * 4, _DEFAULT, _DEFAULT, self.chunk)
        device = "microphone" if direction == _RECORD else "speakers"
        self._handle = self._lib.pa_simple_new(
            None,
            b"local-language-tutor",
            direction,
            None,
            device.encode(),
            ctypes.byref(spec),
            None,
            ctypes.byref(attr),
            ctypes.byref(self._error),
        )
        if not self._handle:
            raise AudioError(f"Could not open the {device}: {self._reason()}")

    def _reason(self) -> str:
        return self._pulse.pa_strerror(self._error.value).decode()

    def _check(self, result: int) -> None:
        if result < 0:
            raise AudioError(f"Audio stream failed: {self._reason()}")

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self._lib.pa_simple_free(self._handle)

    def read(self) -> bytes:
        buffer = ctypes.create_string_buffer(self.chunk)
        self._check(
            self._lib.pa_simple_read(
                self._handle, buffer, self.chunk, ctypes.byref(self._error)
            )
        )
        return buffer.raw

    def write(self, data: bytes) -> None:
        self._check(
            self._lib.pa_simple_write(
                self._handle, data, len(data), ctypes.byref(self._error)
            )
        )

    def drain(self) -> None:
        self._check(self._lib.pa_simple_drain(self._handle, ctypes.byref(self._error)))

    def flush(self) -> None:
        self._check(self._lib.pa_simple_flush(self._handle, ctypes.byref(self._error)))


def _latest(samples: bytes, seconds: float) -> bytes:
    """Keep the newest samples only.

    After a pause, WSLg first delivers a backlog as long as the pause itself.
    """
    return samples[-max(1, round(seconds * SAMPLE_RATE)) * 2 :]


def record(stop: threading.Event) -> bytes:
    """Record from the microphone until stop is set. Returns a WAV file."""
    chunks = []
    with _Stream(_RECORD, SAMPLE_RATE) as stream:
        started = time.monotonic()
        while not stop.is_set():
            chunks.append(stream.read())
        # Sound arrives slightly late, so read on to keep the last word whole.
        for _ in range(_TAIL_CHUNKS):
            chunks.append(stream.read())
        elapsed = time.monotonic() - started
    samples = _latest(b"".join(chunks), elapsed)
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(SAMPLE_RATE)
        wav.writeframes(samples)
    return buffer.getvalue()


def play(data: bytes, stop: threading.Event) -> None:
    """Play a mono 16-bit WAV file, ending early if stop is set."""
    with wave.open(io.BytesIO(data)) as wav:
        rate, samples = wav.getframerate(), wav.readframes(wav.getnframes())
    with _Stream(_PLAYBACK, rate) as stream:
        for start in range(0, len(samples), stream.chunk):
            if stop.is_set():
                stream.flush()
                return
            stream.write(samples[start : start + stream.chunk])
        stream.drain()
