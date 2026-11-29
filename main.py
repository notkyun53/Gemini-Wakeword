"""
Gemini WakeWord
================
Say the wake word -> it listens -> transcribes -> asks Gemini/Groq/NVIDIA ->
shows the answer in a normal app window: a title bar, a taskbar icon, and a
scrolling log of every exchange, instead of a popup that appears on its own
and disappears.

With conversation_mode: true in config.yaml, it stays "awake" after the
first answer and keeps taking follow-up turns (Xiaozhi-style) using silence
detection instead of requiring the wake word every time, until you go quiet
for `conversation_silence_timeout` seconds.

Type into the bar at the bottom of the window any time and hit Enter, or
click the mic icon to speak instead. The mic icon still works even with the
window minimized to the tray. Closing the window (the X button) just hides
it — the wake-word listener keeps running in the background; use "Quit"
from the tray icon's menu to actually exit.

Usage:
    python main.py
    (or run the packaged .exe built by the GitHub Actions workflow)
"""

import os
import sys
import threading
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
from popup import AppWindow
import startup


def _app_dir() -> str:
    """
    Directory the exe (or script) lives in, regardless of the process's
    current working directory — which Windows does NOT set to the exe's
    folder when launching from the Run registry key at login, so a plain
    relative path like "config.yaml" can silently fail to be found there.
    """
    if getattr(sys, "frozen", False):
        return os.path.dirname(sys.executable)
    return os.path.dirname(os.path.abspath(__file__))


def load_config(path: str = None) -> dict:
    if path is None:
        path = os.path.join(_app_dir(), "config.yaml")
    with open(path, "r", encoding="utf-8") as f:
        return yaml.safe_load(f)


def mic_available(input_device=None) -> bool:
    """
    Cheap check for a usable input device, so we can fall back to typed
    prompts instead of repeatedly hitting the same PortAudioError every
    time something tries to open the mic.
    """
    try:
        sd.check_input_settings(device=input_device, samplerate=16000, channels=1)
        return True
    except Exception:
        return False


def make_app_icon() -> Image.Image:
    img = Image.new("RGB", (64, 64), "#000000")
    draw = ImageDraw.Draw(img)
    draw.ellipse((12, 12, 52, 52), outline="#FFFFFF", width=4)
    return img


def run_tray(stop_event: threading.Event, app: AppWindow):
    def on_quit(icon, _item):
        stop_event.set()
        icon.stop()
        app.quit()

    def on_show(icon, _item):
        app.show()

    icon = pystray.Icon(
        "gemini-wakeword",
        make_app_icon(),
        "Gemini WakeWord",
        menu=pystray.Menu(
            pystray.MenuItem("Show window", on_show, default=True),
            pystray.MenuItem("Quit", on_quit),
        ),
    )
    icon.run()


def _error_notice(app: AppWindow):
    # Keep the listener/window alive even if one round-trip fails (bad
    # wifi, API error, mic hiccup, etc.) — log for debugging.
    traceback.print_exc()
    app.notice(
        f"Something went wrong — see {LOG_PATH}"
        if LOGGING_TO_FILE
        else "Something went wrong — check the console."
    )


def answer_question(question: str, cfg: dict, app: AppWindow):
    app.set_status("Thinking…")
    try:
        answer = ask(cfg["provider"], question, cfg)
        app.add_exchange(question, answer)
    except Exception:
        _error_notice(app)
    finally:
        app.set_status(_idle_status(cfg))


def _idle_status(cfg: dict) -> str:
    return f"Idle — listening for “{cfg['wake_word']}”"


def handle_one_turn(wav_bytes: bytes, cfg: dict, app: AppWindow) -> bool:
    """Transcribes + answers one voice turn. Returns False if nothing was said."""
    question = transcribe(wav_bytes, api_key=cfg["groq_api_key"], model=cfg["stt_model"])
    if not question:
        return False
    answer_question(question, cfg, app)
    return True


def record_and_answer(cfg: dict, app: AppWindow):
    """Mic-icon ask (from the window, or the tray): record one turn, answer it."""
    app.set_status("Listening…")
    wav_bytes = record_until_silence(
        max_seconds=cfg["max_turn_seconds"],
        silence_duration=cfg["end_of_turn_silence"],
        energy_threshold=cfg["energy_threshold"],
        start_timeout=cfg["max_turn_seconds"],
        input_device=cfg.get("input_device"),
    )
    if not wav_bytes:
        app.notice("Didn't catch that.")
        app.set_status(_idle_status(cfg))
        return
    app.set_status("Thinking…")
    if not handle_one_turn(wav_bytes, cfg, app):
        app.set_status(_idle_status(cfg))


def run_conversation(cfg: dict, app: AppWindow):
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
        app.set_status("Thinking…")
        handle_one_turn(wav_bytes, cfg, app)
        app.set_status("Listening…")


def voice_loop(cfg: dict, stop_event: threading.Event, app: AppWindow):
    """Wake-word listening + voice turns. Only started when a mic is present."""
    listener = WakeWordListener(
        cfg["wake_word"], cfg["wake_word_threshold"], input_device=cfg.get("input_device")
    )
    app.set_status(_idle_status(cfg))
    print(f"Listening for wake word '{cfg['wake_word']}'... (tray icon to quit)")

    while not stop_event.is_set():
        try:
            listener.wait_for_wake_word()
            app.set_status("Listening…")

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
                    app.notice("Didn't catch that.")
                    app.set_status(_idle_status(cfg))
                    continue
                app.set_status("Thinking…")
                handle_one_turn(wav_bytes, cfg, app)
                run_conversation(cfg, app)  # keeps going until silence timeout
            else:
                wav_bytes = record_until_silence(
                    max_seconds=cfg["max_turn_seconds"],
                    silence_duration=cfg["end_of_turn_silence"],
                    energy_threshold=cfg["energy_threshold"],
                    start_timeout=cfg["max_turn_seconds"],
                    input_device=cfg.get("input_device"),
                )
                if not wav_bytes:
                    app.notice("Didn't catch that.")
                    app.set_status(_idle_status(cfg))
                    continue
                app.set_status("Thinking…")
                handle_one_turn(wav_bytes, cfg, app)

            app.set_status(_idle_status(cfg))

        except sd.PortAudioError:
            # Mic unplugged mid-run (or access revoked). Don't loop forever
            # spamming notices — log it, tell the person once, and stop this
            # thread; the window's mic icon and "Ask" bar still work for typing.
            traceback.print_exc()
            app.notice("Mic disconnected. Type in the window instead.")
            app.set_status("Idle — mic disconnected")
            return

        except Exception:
            _error_notice(app)
            app.set_status(_idle_status(cfg))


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

    app = AppWindow(icon_image=make_app_icon())
    app.on_submit_text = lambda question: answer_question(question, cfg, app)
    app.on_submit_voice = lambda: record_and_answer(cfg, app)

    tray_thread = threading.Thread(target=run_tray, args=(stop_event, app), daemon=True)
    tray_thread.start()

    if mic_available(cfg.get("input_device")):
        voice_thread = threading.Thread(target=voice_loop, args=(cfg, stop_event, app), daemon=True)
        voice_thread.start()
    else:
        app.set_status("Idle — no microphone detected, type below")
        print(
            "No microphone detected at startup — voice wake-word disabled; "
            "type in the window instead."
        )

    # The window owns the Tk mainloop on the main thread for the rest of
    # the program's life; it returns once "Quit" is chosen from the tray.
    app.start()
    stop_event.set()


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
