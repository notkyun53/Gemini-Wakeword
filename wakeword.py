"""
Wake-word listener built on openWakeWord.

openWakeWord runs fully offline/local (no API key needed just to detect the
wake word) and ships a handful of pretrained models. There's no pretrained
"Hey Gemini" model, so by default this listens for "hey_jarvis" — change
`wake_word` in config.yaml to "alexa", "hey_mycroft" or "hey_rhasspy" instead,
or train your own (see README.md).
"""

import numpy as np
import sounddevice as sd
from openwakeword.model import Model
import openwakeword


CHUNK_SAMPLES = 1280  # openWakeWord expects 80ms chunks @ 16kHz
SAMPLE_RATE = 16000


class WakeWordListener:
    def __init__(self, wake_word: str, threshold: float = 0.5, input_device=None):
        # Downloads the small pretrained models on first run.
        openwakeword.utils.download_models()
        self.model = Model(wakeword_models=[wake_word])
        self.wake_word = wake_word
        self.threshold = threshold
        self.input_device = input_device  # None = Windows' current default mic

    def wait_for_wake_word(self):
        """Blocks until the configured wake word is heard, then returns."""
        with sd.InputStream(
            samplerate=SAMPLE_RATE,
            channels=1,
            dtype="int16",
            blocksize=CHUNK_SAMPLES,
            device=self.input_device,
        ) as stream:
            while True:
                audio_chunk, _ = stream.read(CHUNK_SAMPLES)
                audio_chunk = audio_chunk.flatten().astype(np.int16)
                predictions = self.model.predict(audio_chunk)
                score = predictions.get(self.wake_word, 0.0)
                if score > self.threshold:
                    # Drain a tiny buffer so the next recording doesn't
                    # start with the tail end of the wake word itself.
                    self.model.reset()
                    return
