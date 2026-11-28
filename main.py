"""
Gemini WakeWord Popup
======================
Say the wake word -> it listens -> transcribes -> asks Gemini/Groq/NVIDIA ->
pops a small card bottom-right of the screen with the answer, like the
Google Assistant popup on Android. Runs quietly in the system tray.

With conversation_mode: true in config.yaml, it stays "awake" after the
first answer and keeps taking follow-up turns (Xiaozhi-style) using silence
detection instead of requiring the wake word every time, until you go quiet
for `conversation_silence_timeout` seconds.

No microphone? Right-click (or click) the tray icon -> "Type a prompt..."
opens the same card with a text box instead, like the keyboard fallback on
Android's Assistant. This works whether or not a mic is present; when none
is detected at startup, voice listening is skipped entirely and typing is
the only way in, same look either way.

Usage:
    python main.py
    (or run the packaged .exe built by the GitHub Actions workflow)
"""

import os
import queue
import sys
import threading
import time
import traceback

import sounddevice as sd

# When built with PyInstaller's --windowed flag there is no console, so
# sys.stdout/sys.stderr are None. Several dependencies (tqdm's download
# progress bar in openwakeword, print(), traceback.print_exc(), etc.)
# assume they can always write to them and crash with
# "AttributeError: 'NoneType' object has no attribute 'write'" otherwise.
#
# Point them at a real log file instead of throwing the output away, so
# there is still somewhere to look when "Something went wrong" pops up.
LOG_PATH = os.path.join(
    os.environ.get("LOCALAPPDATA") or os.path.expanduser("~"),
    "GeminiWakeWord",
    "log.txt",
)
LOGGING_TO_FILE = sys.stdout is None or sys.stderr is None
if LOGGING_TO_FILE:
    os.makedirs(os.path.dirname(LOG_PATH), exist_ok=True)
    _log_file = open(LOG_PATH, "a", encoding="utf-8", buffering=1)
    if sys.stdout is None:
        sys.stdout = _log_file
    if sys.stderr is None:
        sys.stderr = _log_file

import yaml
from PIL import Image, ImageDraw
import pystray

from wakeword import WakeWordListener
from stt import record_until_silence, transcribe
from llm import ask
from popup import show_popup, show_text_prompt
import startup

# Tkinter isn't officially thread-safe. Voice turns run on a background
# thread while typed prompts are handled on the main thread, and both call
# into popup.py, so every call is serialized through this lock to make
# sure only one Tk root ever exists at a time.
POPUP_LOCK = threading.Lock()


def safe_popup(*args, **kwargs):
    with POPUP_LOCK:
        show_popup(*args, **kwargs)


def safe_text_prompt(*args, **kwargs):
    with POPUP_LOCK:
        return show_text_prompt(*args, **kwargs)


def load_config(path: str = "config.yaml") -> dict:
    with open(path, "r", encoding="utf-8") as f:
        return yaml.safe_load(f)


def mic_available(input_device=None) -> bool:
    """
    Cheap check for a usable input device, so we can fall back to typed
    prompts instead of repeatedly hitting the same PortAudioError every
    time the wake-word listener tries to open the mic.
    """
    try:
        sd.check_input_settings(device=input_device, samplerate=16000, channels=1)
        return True
    except Exception:
        return False


def make_tray_icon() -> Image.Image:
    img = Image.new("RGB", (64, 64), "#1e1e24")
    draw = ImageDraw.Draw(img)
    draw.ellipse((12, 12, 52, 52), fill="#8ab4f8")
    return img


def run_tray(stop_event: threading.Event, text_queue: "queue.Queue"):
    def on_quit(icon, _item):
        stop_event.set()
        icon.stop()

    def on_type_prompt(icon, _item):
        text_queue.put(True)

    icon = pystray.Icon(
        "gemini-wakeword",
        make_tray_icon(),
        "Gemini WakeWord",
        menu=pystray.Menu(
            pystray.MenuItem("Type a prompt...", on_type_prompt, default=True),
            pystray.MenuItem("Quit", on_quit),
        ),
    )
    icon.run()


def answer_question(question: str, cfg: dict):
    answer = ask(cfg["provider"], question, cfg)
    safe_popup(
        answer,
        width=cfg["popup_width"],
        seconds=cfg["popup_seconds"],
        title=question,
    )


def handle_one_turn(wav_bytes: bytes, cfg: dict) -> bool:
    """Transcribes + answers one voice turn. Returns False if nothing was said."""
    question = transcribe(wav_bytes, api_key=cfg["groq_api_key"], model=cfg["stt_model"])
    if not question:
        return False
    answer_question(question, cfg)
    return True


def run_conversation(cfg: dict):
    """
    Keeps taking turns without needing the wake word again, until the person
    stops talking for conversation_silence_timeout seconds.
    """
    while True:
        wav_bytes = record_until_silence(
            max_seconds=cfg["max_turn_seconds"],
            silence_duration=cfg["end_of_turn_silence"],
            energy_threshold=cfg["energy_threshold"],
            start_timeout=cfg["conversation_silence_timeout"],
            input_device=cfg.get("input_device"),
        )
        if wav_bytes is None:
            # Nobody said anything for a while -> end of conversation.
            return
        handle_one_turn(wav_bytes, cfg)


def voice_loop(cfg: dict, stop_event: threading.Event):
    """Wake-word listening + voice turns. Only started when a mic is present."""
    listener = WakeWordListener(
        cfg["wake_word"], cfg["wake_word_threshold"], input_device=cfg.get("input_device")
    )
    print(f"Listening for wake word '{cfg['wake_word']}'... (tray icon to quit)")

    while not stop_event.is_set():
        try:
            listener.wait_for_wake_word()
            safe_popup("", width=cfg["popup_width"], seconds=2, title="Gemini", mode="listening")

            if cfg.get("conversation_mode", True):
                # First turn: give a bit more patience to start talking, since
                # the wake word itself just fired.
                wav_bytes = record_until_silence(
                    max_seconds=cfg["max_turn_seconds"],
                    silence_duration=cfg["end_of_turn_silence"],
                    energy_threshold=cfg["energy_threshold"],
                    start_timeout=cfg["max_turn_seconds"],
                    input_device=cfg.get("input_device"),
                )
                if wav_bytes is None:
                    safe_popup("Didn't catch that.", width=cfg["popup_width"], seconds=cfg["popup_seconds"])
                    continue
                handle_one_turn(wav_bytes, cfg)
                run_conversation(cfg)  # keeps going until silence timeout
            else:
                wav_bytes = record_until_silence(
                    max_seconds=cfg["max_turn_seconds"],
                    silence_duration=cfg["end_of_turn_silence"],
                    energy_threshold=cfg["energy_threshold"],
                    start_timeout=cfg["max_turn_seconds"],
                    input_device=cfg.get("input_device"),
                )
                if not wav_bytes:
                    safe_popup("Didn't catch that.", width=cfg["popup_width"], seconds=cfg["popup_seconds"])
                    continue
                handle_one_turn(wav_bytes, cfg)

        except sd.PortAudioError:
            # No usable microphone (unplugged mid-run, mic access blocked in
            # Windows privacy settings, wrong input_device index, etc).
            # Retrying instantly in a loop just burns CPU and spams the
            # popup, so log once per failure, tell the person they can type
            # instead, and back off.
            traceback.print_exc()
            safe_popup(
                "No microphone found — use the tray icon's 'Type a "
                "prompt...' instead, or check Windows Sound/Privacy settings.",
                width=cfg.get("popup_width", 380),
                seconds=5,
            )
            time.sleep(5)

        except Exception:
            # Keep the listener alive even if one round-trip fails
            # (bad wifi, API error, mic hiccup, etc.) — log for debugging.
            traceback.print_exc()
            safe_popup(
                f"Something went wrong — see {LOG_PATH}"
                if LOGGING_TO_FILE
                else "Something went wrong — check the console.",
                width=cfg.get("popup_width", 380),
                seconds=5,
            )


def text_loop(cfg: dict, stop_event: threading.Event, text_queue: "queue.Queue"):
    """
    Handles "Type a prompt..." requests from the tray icon. Runs on the
    main thread for the lifetime of the app, whether or not a mic/voice
    loop is also running in the background.
    """
    while not stop_event.is_set():
        try:
            text_queue.get(timeout=0.5)
        except queue.Empty:
            continue

        question = safe_text_prompt(width=cfg.get("popup_width", 380), title="Ask Gemini")
        if not question:
            continue

        try:
            answer_question(question, cfg)
        except Exception:
            traceback.print_exc()
            safe_popup(
                f"Something went wrong — see {LOG_PATH}"
                if LOGGING_TO_FILE
                else "Something went wrong — check the console.",
                width=cfg.get("popup_width", 380),
                seconds=5,
            )


def main():
    if "--install-startup" in sys.argv:
        print(startup.install())
        return
    if "--uninstall-startup" in sys.argv:
        print(startup.uninstall())
        return

    cfg = load_config()
    # computer_control.describe_screen() uses Groq's vision model; it reads
    # the key via this env var since it's called as a bare tool function
    # with no direct access to cfg.
    os.environ["GROQ_API_KEY_RUNTIME"] = cfg.get("groq_api_key", "")
    stop_event = threading.Event()
    text_queue: "queue.Queue" = queue.Queue()

    tray_thread = threading.Thread(target=run_tray, args=(stop_event, text_queue), daemon=True)
    tray_thread.start()

    if mic_available(cfg.get("input_device")):
        voice_thread = threading.Thread(target=voice_loop, args=(cfg, stop_event), daemon=True)
        voice_thread.start()
    else:
        print("No microphone detected at startup — voice wake-word disabled; "
              "use the tray icon's 'Type a prompt...' instead.")
        safe_popup(
            "No microphone detected. Click the tray icon and choose "
            "'Type a prompt...' to ask Gemini by typing instead.",
            width=cfg.get("popup_width", 380),
            seconds=6,
        )

    # Typed prompts work whether or not voice is running, and keep the
    # process (and the tray icon) alive until Quit is chosen.
    text_loop(cfg, stop_event, text_queue)


if __name__ == "__main__":
    if LOGGING_TO_FILE:
        import datetime
        print(f"\n=== Gemini WakeWord started {datetime.datetime.now()} ===")
    try:
        main()
    except KeyboardInterrupt:
        sys.exit(0)
    except Exception:
        traceback.print_exc()
        raise
