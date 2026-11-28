"""
Records mic audio and transcribes it with Groq's Whisper endpoint.

Two recording modes:
- record_audio(seconds): old fixed-length recorder (kept for reference/simplicity).
- record_until_silence(...): used by conversation mode — records until the
  speaker stops talking (energy-based voice activity detection), instead of
  guessing a fixed duration. This is what makes multi-turn conversation feel
  natural instead of cutting people off or sitting there waiting after they're
  already done talking.
"""

import io
import wave
import time
import numpy as np
import sounddevice as sd
from groq import Groq

SAMPLE_RATE = 16000
CHUNK_SAMPLES = 1280  # 80ms chunks, same size wakeword.py uses


def record_audio(seconds: float, input_device=None) -> bytes:
    """Records a fixed-length clip. Simple, but doesn't know when you stop talking."""
    frames = sd.rec(
        int(seconds * SAMPLE_RATE),
        samplerate=SAMPLE_RATE,
        channels=1,
        dtype="int16",
        device=input_device,
    )
    sd.wait()
    return _wav_bytes(frames)


def record_until_silence(
    max_seconds: float = 15.0,
    silence_duration: float = 1.2,
    energy_threshold: int = 350,
    start_timeout: float = 4.0,
    input_device=None,
) -> bytes | None:
    """
    Records until `silence_duration` seconds of near-silence follow actual
    speech, or `max_seconds` is hit. Returns None if no speech is detected
    within `start_timeout` seconds (i.e. the person didn't say anything —
    used by conversation mode to decide "they're done, go back to sleep").

    `energy_threshold` is a simple RMS cutoff on int16 audio. Mic levels vary
    a lot by hardware, so nudge this up/down in config.yaml if it's cutting
    you off early or never detecting silence.
    """
    chunks = []
    speech_started = False
    silence_chunks = 0
    silence_chunks_needed = max(1, int(silence_duration / (CHUNK_SAMPLES / SAMPLE_RATE)))
    max_chunks = max(1, int(max_seconds / (CHUNK_SAMPLES / SAMPLE_RATE)))
    start_time = time.time()

    with sd.InputStream(
        samplerate=SAMPLE_RATE,
        channels=1,
        dtype="int16",
        blocksize=CHUNK_SAMPLES,
        device=input_device,
    ) as stream:
        for _ in range(max_chunks):
            audio_chunk, _ = stream.read(CHUNK_SAMPLES)
            audio_chunk = audio_chunk.flatten().astype(np.int16)
            rms = np.sqrt(np.mean(audio_chunk.astype(np.float64) ** 2))

            if rms > energy_threshold:
                speech_started = True
                silence_chunks = 0
                chunks.append(audio_chunk)
            elif speech_started:
                silence_chunks += 1
                chunks.append(audio_chunk)
                if silence_chunks >= silence_chunks_needed:
                    break
            else:
                # still waiting for speech to start at all
                if time.time() - start_time > start_timeout:
                    return None

    if not speech_started or not chunks:
        return None

    return _wav_bytes(np.concatenate(chunks).reshape(-1, 1))


def _wav_bytes(frames: np.ndarray) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)  # int16 = 2 bytes
        wf.setframerate(SAMPLE_RATE)
        wf.writeframes(frames.tobytes())
    buf.seek(0)
    return buf.read()


def transcribe(wav_bytes: bytes, api_key: str, model: str) -> str:
    client = Groq(api_key=api_key)
    result = client.audio.transcriptions.create(
        file=("speech.wav", wav_bytes),
        model=model,
        response_format="text",
    )
    # groq returns a plain string when response_format="text"
    return str(result).strip()
