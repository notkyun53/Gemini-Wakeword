"""
Registers (or unregisters) this program to launch automatically when you
log into Windows, via the standard per-user Run registry key — no shortcut
file to drag into shell:startup by hand.

HKCU is used (not HKLM) so it needs no admin rights and only affects the
current Windows user.
"""

import sys
import os

IS_WINDOWS = sys.platform == "win32"
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
VALUE_NAME = "GeminiWakeWordPopup"


def _exe_path() -> str:
    # When frozen by PyInstaller, sys.executable IS the built exe.
    # When run as a plain script, point at `pythonw main.py` so no console
    # window flashes up on every login.
    if getattr(sys, "frozen", False):
        return f'"{sys.executable}"'
    script = os.path.abspath(__file__).replace("startup.py", "main.py")
    pythonw = sys.executable.replace("python.exe", "pythonw.exe")
    return f'"{pythonw}" "{script}"'


def install() -> str:
    if not IS_WINDOWS:
        return "Startup registration is Windows-only."
    import winreg

    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as key:
        winreg.SetValueEx(key, VALUE_NAME, 0, winreg.REG_SZ, _exe_path())
    return f"Registered to start on login as '{VALUE_NAME}'."


def uninstall() -> str:
    if not IS_WINDOWS:
        return "Startup registration is Windows-only."
    import winreg

    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as key:
            winreg.DeleteValue(key, VALUE_NAME)
        return "Removed from startup."
    except FileNotFoundError:
        return "Wasn't registered to start on login."


if __name__ == "__main__":
    if "--uninstall-startup" in sys.argv:
        print(uninstall())
    else:
        print(install())
