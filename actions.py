"""
Real actions the assistant can perform on the machine, not just answer
questions about. Wired up to the LLM via tool/function calling in llm.py —
the model decides whether what you said should become an action ("open
notepad") or just a sentence ("what's the capital of France").

Safety notes — read these before you rely on this unattended:
- There's no voice ID. Anything within earshot of the mic that says the wake
  word and something command-shaped can trigger these — a TV, a podcast,
  someone else in the room, a misheard phrase.
- Shell-command execution is OFF by default (`allow_shell_commands` in
  config.yaml). It's the one action here that could do real damage if a
  transcription comes out wrong, so it's opt-in, not on by default.
- Shutdown/restart use Windows' own delayed shutdown instead of firing
  instantly, specifically so a misheard command doesn't actually turn your
  laptop off before you notice. Say "cancel shutdown" (or run `shutdown /a`
  yourself) during the delay to stop it.
"""

import os
import platform
import subprocess
import webbrowser
import ctypes
from datetime import datetime

IS_WINDOWS = platform.system() == "Windows"

# Add your own apps/aliases here as you run into ones it doesn't recognize.
COMMON_APPS = {
    "notepad": "notepad.exe",
    "calculator": "calc.exe",
    "calc": "calc.exe",
    "explorer": "explorer.exe",
    "file explorer": "explorer.exe",
    "task manager": "taskmgr.exe",
    "paint": "mspaint.exe",
    "chrome": "chrome",
    "google chrome": "chrome",
    "edge": "msedge",
    "spotify": "spotify",
    "vs code": "code",
    "visual studio code": "code",
}


def open_app(name: str) -> str:
    """Opens a desktop application by name, e.g. 'notepad', 'chrome', 'spotify'."""
    key = name.strip().lower()
    target = COMMON_APPS.get(key, name)
    try:
        if IS_WINDOWS:
            os.startfile(target)  # works for registered names and exes on PATH
        else:
            subprocess.Popen([target])
        return f"Opened {name}."
    except OSError:
        return f"Couldn't find an app called '{name}'."


def open_url(url: str) -> str:
    """Opens a URL or website in the default browser."""
    if not url.startswith(("http://", "https://")):
        url = "https://" + url
    webbrowser.open(url)
    return f"Opened {url}."


def open_folder(path: str) -> str:
    """Opens a folder in File Explorer, e.g. 'Desktop', 'Downloads', or a full path."""
    shortcuts = {
        "desktop": "~/Desktop",
        "downloads": "~/Downloads",
        "documents": "~/Documents",
        "pictures": "~/Pictures",
    }
    path = shortcuts.get(path.strip().lower(), path)
    path = os.path.expanduser(os.path.expandvars(path))
    if not os.path.exists(path):
        return f"That folder doesn't exist: {path}"
    if IS_WINDOWS:
        os.startfile(path)
    else:
        subprocess.Popen(["xdg-open", path])
    return f"Opened {path}."


def create_note(filename: str, content: str) -> str:
    """Appends a timestamped voice note to a text file in Documents/VoiceNotes."""
    notes_dir = os.path.join(os.path.expanduser("~"), "Documents", "VoiceNotes")
    os.makedirs(notes_dir, exist_ok=True)
    if not filename.endswith(".txt"):
        filename += ".txt"
    path = os.path.join(notes_dir, filename)
    with open(path, "a", encoding="utf-8") as f:
        f.write(f"[{datetime.now().strftime('%Y-%m-%d %H:%M')}] {content}\n")
    return f"Saved note to {path}."


def take_screenshot() -> str:
    """Takes a screenshot of the whole screen and saves it to Pictures/VoiceScreenshots."""
    from PIL import ImageGrab

    shots_dir = os.path.join(os.path.expanduser("~"), "Pictures", "VoiceScreenshots")
    os.makedirs(shots_dir, exist_ok=True)
    path = os.path.join(shots_dir, f"shot_{datetime.now().strftime('%Y%m%d_%H%M%S')}.png")
    ImageGrab.grab().save(path)
    return f"Saved screenshot to {path}."


def set_volume(percent: int) -> str:
    """Sets the system output volume to a percentage from 0 to 100."""
    if not IS_WINDOWS:
        return "Volume control is Windows-only in this build."
    try:
        from ctypes import cast, POINTER
        from comtypes import CLSCTX_ALL
        from pycaw.pycaw import AudioUtilities, IAudioEndpointVolume

        devices = AudioUtilities.GetSpeakers()
        interface = devices.Activate(IAudioEndpointVolume._iid_, CLSCTX_ALL, None)
        volume = cast(interface, POINTER(IAudioEndpointVolume))
        volume.SetMasterVolumeLevelScalar(max(0, min(100, percent)) / 100, None)
        return f"Volume set to {percent}%."
    except Exception as e:
        return f"Couldn't change volume: {e}"


def lock_computer() -> str:
    """Locks the Windows session (Win+L equivalent)."""
    if IS_WINDOWS:
        ctypes.windll.user32.LockWorkStation()
        return "Locked."
    return "Lock is Windows-only in this build."


def power_action(action: str, delay_seconds: int = 30) -> str:
    """
    Shuts down, restarts, or puts the machine to sleep. `action` must be
    'shutdown', 'restart', or 'sleep'. Shutdown/restart use a real delay so
    there's time to cancel a misheard command before it actually happens.
    """
    if not IS_WINDOWS:
        return "Power actions are Windows-only in this build."
    if action == "sleep":
        ctypes.windll.powrprof.SetSuspendState(False, True, False)
        return "Going to sleep."
    if action not in ("shutdown", "restart"):
        return f"Unknown power action '{action}'."
    flag = "/s" if action == "shutdown" else "/r"
    subprocess.run(["shutdown", flag, "/t", str(delay_seconds)])
    return f"{action.capitalize()} in {delay_seconds} seconds — say 'cancel shutdown' to stop it."


def cancel_power_action() -> str:
    """Cancels a pending shutdown or restart."""
    if not IS_WINDOWS:
        return "Nothing to cancel."
    subprocess.run(["shutdown", "/a"])
    return "Cancelled."


def run_shell_command(command: str) -> str:
    """
    Runs an arbitrary shell command and returns its output. DISABLED unless
    allow_shell_commands: true in config.yaml — this is the one action a
    misheard wake word could turn into real damage, so it's opt-in.
    """
    try:
        result = subprocess.run(
            command, shell=True, capture_output=True, text=True, timeout=20
        )
        output = (result.stdout or result.stderr or "").strip()
        return output[:500] if output else "Done (no output)."
    except Exception as e:
        return f"Command failed: {e}"


# name -> function, used by llm.py's manual tool-calling loop (Groq/NVIDIA).
# Gemini instead gets the functions themselves passed directly as tools.
REGISTRY = {
    "open_app": open_app,
    "open_url": open_url,
    "open_folder": open_folder,
    "create_note": create_note,
    "take_screenshot": take_screenshot,
    "set_volume": set_volume,
    "lock_computer": lock_computer,
    "power_action": power_action,
    "cancel_power_action": cancel_power_action,
    "run_shell_command": run_shell_command,
}

# OpenAI-style function schemas for the Groq/NVIDIA path.
TOOL_SCHEMAS = [
    {"type": "function", "function": {
        "name": "open_app", "description": open_app.__doc__,
        "parameters": {"type": "object", "properties": {
            "name": {"type": "string"}}, "required": ["name"]}}},
    {"type": "function", "function": {
        "name": "open_url", "description": open_url.__doc__,
        "parameters": {"type": "object", "properties": {
            "url": {"type": "string"}}, "required": ["url"]}}},
    {"type": "function", "function": {
        "name": "open_folder", "description": open_folder.__doc__,
        "parameters": {"type": "object", "properties": {
            "path": {"type": "string"}}, "required": ["path"]}}},
    {"type": "function", "function": {
        "name": "create_note", "description": create_note.__doc__,
        "parameters": {"type": "object", "properties": {
            "filename": {"type": "string"}, "content": {"type": "string"}},
            "required": ["filename", "content"]}}},
    {"type": "function", "function": {
        "name": "take_screenshot", "description": take_screenshot.__doc__,
        "parameters": {"type": "object", "properties": {}}}},
    {"type": "function", "function": {
        "name": "set_volume", "description": set_volume.__doc__,
        "parameters": {"type": "object", "properties": {
            "percent": {"type": "integer"}}, "required": ["percent"]}}},
    {"type": "function", "function": {
        "name": "lock_computer", "description": lock_computer.__doc__,
        "parameters": {"type": "object", "properties": {}}}},
    {"type": "function", "function": {
        "name": "power_action", "description": power_action.__doc__,
        "parameters": {"type": "object", "properties": {
            "action": {"type": "string", "enum": ["shutdown", "restart", "sleep"]},
            "delay_seconds": {"type": "integer"}},
            "required": ["action"]}}},
    {"type": "function", "function": {
        "name": "cancel_power_action", "description": cancel_power_action.__doc__,
        "parameters": {"type": "object", "properties": {}}}},
    {"type": "function", "function": {
        "name": "run_shell_command", "description": run_shell_command.__doc__,
        "parameters": {"type": "object", "properties": {
            "command": {"type": "string"}}, "required": ["command"]}}},
]


def enabled_tools(cfg: dict):
    """
    Builds the full tool list for this run: the fixed actions above (minus
    run_shell_command unless explicitly allowed), plus computer_control.py's
    click/type/screen tools when enable_computer_control: true.
    """
    allow_shell = cfg.get("allow_shell_commands", False)
    names = [n for n in REGISTRY if allow_shell or n != "run_shell_command"]
    schemas = [t for t in TOOL_SCHEMAS if allow_shell or t["function"]["name"] != "run_shell_command"]
    funcs = [REGISTRY[n] for n in names]

    if cfg.get("enable_computer_control", False):
        import computer_control

        funcs += list(computer_control.REGISTRY.values())
        schemas += computer_control.TOOL_SCHEMAS

    return funcs, schemas
