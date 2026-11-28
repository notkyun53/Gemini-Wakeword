"""
Lets the assistant actually operate the computer — click buttons, type into
fields, move the mouse — the way Kimi/other "computer use" agents do. Off by
default (enable_computer_control in config.yaml): this is a real step up in
risk from actions.py's fixed functions, since it's general-purpose GUI
control triggered by voice, with no voice ID.

How it finds things, and why: click_control() uses Windows' own UI
Automation tree (via pywinauto) to look up a button/menu/field by its real
accessible name — NOT by taking a screenshot and asking an LLM to guess
pixel coordinates. Gemini/Groq/NVIDIA aren't trained as screen-grounding
models, so coordinate-guessing from a picture is unreliable and the failure
mode is a real click landing on the wrong thing. UI Automation is far more
accurate, but only sees standard Win32/WinUI controls — games and most
custom-rendered canvases (many Electron apps too) won't expose a usable
tree, so this can't reliably drive those.

describe_screen() is the vision escape hatch for "what's on my screen right
now" — it sends a screenshot to Gemini and gets back a description in
words. It deliberately does NOT turn that description into click
coordinates automatically. A hallucinated coordinate becoming a real mouse
click is exactly the failure mode worth not building in.

Raw click_at()/move_mouse() coordinate functions are included for when you
already know the coordinates (e.g. you just asked where something is and
want to click there yourself via voice) — prefer click_control() whenever
the target is a named, standard UI control.
"""

import os
import platform

import pyautogui

pyautogui.FAILSAFE = True  # slam the mouse to a screen corner to abort pyautogui mid-action

IS_WINDOWS = platform.system() == "Windows"


def click_control(window_title_substr: str, control_name: str) -> str:
    """
    Finds a button, menu item, or field by its visible name inside a window
    whose title contains `window_title_substr`, and clicks it via Windows'
    accessibility tree (not pixel coordinates). E.g. window_title_substr=
    'Notepad', control_name='File'. Far more reliable than click_at() for
    standard Windows apps — try this first.
    """
    if not IS_WINDOWS:
        return "UI Automation control is Windows-only."
    try:
        from pywinauto import Desktop

        windows = Desktop(backend="uia").windows(title_re=f".*{window_title_substr}.*")
        if not windows:
            return f"No open window matching '{window_title_substr}'."
        win = windows[0]
        win.set_focus()
        control = win.child_window(title=control_name)
        if not control.exists():
            return f"Couldn't find a control named '{control_name}' in '{window_title_substr}'."
        control.click_input()
        return f"Clicked '{control_name}' in {window_title_substr}."
    except Exception as e:
        return f"Couldn't click that: {e}"


def list_window_controls(window_title_substr: str) -> str:
    """Lists the clickable control names visible in a window, so you know what's available to click."""
    if not IS_WINDOWS:
        return "UI Automation is Windows-only."
    try:
        from pywinauto import Desktop

        windows = Desktop(backend="uia").windows(title_re=f".*{window_title_substr}.*")
        if not windows:
            return f"No open window matching '{window_title_substr}'."
        names = sorted({c.window_text().strip() for c in windows[0].descendants() if c.window_text().strip()})
        return ", ".join(names[:40]) if names else "No labeled controls found."
    except Exception as e:
        return f"Couldn't inspect that window: {e}"


def describe_screen(question: str = "What's on the screen right now?") -> str:
    """
    Takes a screenshot and asks a vision model to describe it, or answer a
    specific question about what's visible. Does NOT click or interact with
    anything — purely descriptive.
    """
    api_key = os.environ.get("GROQ_API_KEY_RUNTIME")
    if not api_key:
        return "Vision needs a Groq API key filled in config.yaml."

    try:
        import base64
        import io
        from openai import OpenAI

        shot = pyautogui.screenshot()
        buf = io.BytesIO()
        shot.save(buf, format="PNG")
        b64_image = base64.b64encode(buf.getvalue()).decode("utf-8")

        client = OpenAI(api_key=api_key, base_url="https://api.groq.com/openai/v1")
        completion = client.chat.completions.create(
            # Groq's current vision-capable model; swap here if they rename
            # or retire it (check console.groq.com/docs/vision).
            model="qwen/qwen3.8-27b",
            messages=[{
                "role": "user",
                "content": [
                    {"type": "text", "text": question},
                    {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{b64_image}"}},
                ],
            }],
            max_completion_tokens=500,
        )
        return completion.choices[0].message.content.strip()
    except Exception as e:
        return f"Couldn't read the screen: {e}"


def type_text(text: str) -> str:
    """Types text into whatever currently has keyboard focus."""
    pyautogui.write(text, interval=0.02)
    return f"Typed: {text}"


def press_key(key: str) -> str:
    """Presses a single key, e.g. 'enter', 'esc', 'tab', 'pagedown'."""
    pyautogui.press(key)
    return f"Pressed {key}."


def hotkey(keys: str) -> str:
    """Presses a key combination. Pass keys space-separated, e.g. 'ctrl s' for Ctrl+S."""
    pyautogui.hotkey(*keys.split())
    return f"Pressed {keys.replace(' ', '+')}."


def scroll(amount: int) -> str:
    """Scrolls the mouse wheel. Positive scrolls up, negative scrolls down."""
    pyautogui.scroll(amount)
    return f"Scrolled {amount}."


def move_mouse(x: int, y: int) -> str:
    """Moves the mouse cursor to absolute screen coordinates x, y."""
    pyautogui.moveTo(x, y, duration=0.2)
    return f"Moved mouse to ({x}, {y})."


def click_at(x: int, y: int) -> str:
    """
    Clicks at absolute screen coordinates x, y. This is a blind coordinate
    click with no vision-grounding behind it — prefer click_control() for
    named buttons/fields in standard apps, since this can land on the
    wrong thing if the coordinates are off.
    """
    pyautogui.click(x, y)
    return f"Clicked at ({x}, {y})."


REGISTRY = {
    "click_control": click_control,
    "list_window_controls": list_window_controls,
    "describe_screen": describe_screen,
    "type_text": type_text,
    "press_key": press_key,
    "hotkey": hotkey,
    "scroll": scroll,
    "move_mouse": move_mouse,
    "click_at": click_at,
}

TOOL_SCHEMAS = [
    {"type": "function", "function": {
        "name": "click_control", "description": click_control.__doc__,
        "parameters": {"type": "object", "properties": {
            "window_title_substr": {"type": "string"}, "control_name": {"type": "string"}},
            "required": ["window_title_substr", "control_name"]}}},
    {"type": "function", "function": {
        "name": "list_window_controls", "description": list_window_controls.__doc__,
        "parameters": {"type": "object", "properties": {
            "window_title_substr": {"type": "string"}}, "required": ["window_title_substr"]}}},
    {"type": "function", "function": {
        "name": "describe_screen", "description": describe_screen.__doc__,
        "parameters": {"type": "object", "properties": {
            "question": {"type": "string"}}, "required": []}}},
    {"type": "function", "function": {
        "name": "type_text", "description": type_text.__doc__,
        "parameters": {"type": "object", "properties": {
            "text": {"type": "string"}}, "required": ["text"]}}},
    {"type": "function", "function": {
        "name": "press_key", "description": press_key.__doc__,
        "parameters": {"type": "object", "properties": {
            "key": {"type": "string"}}, "required": ["key"]}}},
    {"type": "function", "function": {
        "name": "hotkey", "description": hotkey.__doc__,
        "parameters": {"type": "object", "properties": {
            "keys": {"type": "string"}}, "required": ["keys"]}}},
    {"type": "function", "function": {
        "name": "scroll", "description": scroll.__doc__,
        "parameters": {"type": "object", "properties": {
            "amount": {"type": "integer"}}, "required": ["amount"]}}},
    {"type": "function", "function": {
        "name": "move_mouse", "description": move_mouse.__doc__,
        "parameters": {"type": "object", "properties": {
            "x": {"type": "integer"}, "y": {"type": "integer"}}, "required": ["x", "y"]}}},
    {"type": "function", "function": {
        "name": "click_at", "description": click_at.__doc__,
        "parameters": {"type": "object", "properties": {
            "x": {"type": "integer"}, "y": {"type": "integer"}}, "required": ["x", "y"]}}},
]
