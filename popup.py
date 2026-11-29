"""
The app window — a normal Windows window (title bar, taskbar icon, shows
up in Alt-Tab, can be minimized/resized/closed) instead of a borderless
popup that appears and vanishes on its own. It stays open for the whole
life of the program: a status line at the top, a scrolling log of every
question/answer exchange in the middle, and an always-available type-or-
speak bar at the bottom.

Threading: Tk only runs safely on the thread that created it. `AppWindow`
is constructed and `start()`-ed on the main thread, which then owns the
Tk mainloop for the rest of the program's life. Every other thread (the
wake-word listener, a voice turn in progress, etc.) talks to it only
through the public methods below (`set_status`, `add_exchange`, `notice`,
`show`), which just drop a message on a thread-safe queue; the window
drains that queue on its own `root.after` timer, so nothing ever touches
a Tk widget from a background thread directly.
"""

import queue
import tkinter as tk
from tkinter import scrolledtext

from PIL import ImageTk

CARD_BG_HEX = "#080808"
FIELD_BG_HEX = "#121212"
TEXT_PRIMARY = "#FFFFFF"
TEXT_MUTED = "#8A8A8A"
ACCENT = "#2A2A2A"

DEFAULT_WIDTH = 440
DEFAULT_HEIGHT = 380


class AppWindow:
    def __init__(self, icon_image=None, width: int = DEFAULT_WIDTH, height: int = DEFAULT_HEIGHT):
        self.icon_image = icon_image
        self.width = width
        self.height = height
        self._queue: "queue.Queue" = queue.Queue()
        self.root = None

        # Set from main.py after construction, before start(). Each is
        # called from a background thread spawned per request, so they
        # must not block the UI thread themselves.
        self.on_submit_text = None
        self.on_submit_voice = None

    # ---------------------------------------------------------------
    # Thread-safe calls — safe from the wake-word thread, a voice-turn
    # thread, or anywhere else. Never touch Tk widgets directly here.
    # ---------------------------------------------------------------
    def set_status(self, text: str):
        self._queue.put(("status", text))

    def add_exchange(self, question: str, answer: str):
        self._queue.put(("exchange", (question, answer)))

    def notice(self, text: str):
        self._queue.put(("notice", text))

    def show(self):
        self._queue.put(("show", None))

    def quit(self):
        self._queue.put(("quit", None))

    # ---------------------------------------------------------------
    # Main-thread only: build the window and run the Tk mainloop.
    # Blocks until the window is told to quit.
    # ---------------------------------------------------------------
    def start(self):
        self.root = tk.Tk()
        self.root.title("Gemini WakeWord")
        self.root.configure(bg=CARD_BG_HEX)
        self.root.minsize(360, 260)
        self._place_bottom_right()
        if self.icon_image is not None:
            self._icon_photo = ImageTk.PhotoImage(self.icon_image)
            self.root.iconphoto(True, self._icon_photo)
        # Closing the window just hides it (tray icon brings it back) so
        # the always-on wake-word listener in the background isn't killed
        # by an accidental click on the X button; "Quit" from the tray
        # menu is the real exit.
        self.root.protocol("WM_DELETE_WINDOW", self.root.withdraw)

        self.status_var = tk.StringVar(value="Starting…")
        status = tk.Label(
            self.root,
            textvariable=self.status_var,
            bg=CARD_BG_HEX,
            fg=TEXT_MUTED,
            font=("Segoe UI", 9, "bold"),
            anchor="w",
        )
        status.pack(fill="x", padx=14, pady=(12, 6))

        self.log = scrolledtext.ScrolledText(
            self.root,
            bg=CARD_BG_HEX,
            fg=TEXT_PRIMARY,
            insertbackground=TEXT_PRIMARY,
            font=("Segoe UI", 10),
            wrap="word",
            relief="flat",
            borderwidth=0,
            state="disabled",
        )
        self.log.pack(fill="both", expand=True, padx=14, pady=(0, 10))
        self.log.tag_configure("q", foreground=TEXT_MUTED, font=("Segoe UI", 9, "bold"))
        self.log.tag_configure("a", foreground=TEXT_PRIMARY, font=("Segoe UI", 10))
        self.log.tag_configure("n", foreground=TEXT_MUTED, font=("Segoe UI", 9, "italic"))

        row = tk.Frame(self.root, bg=CARD_BG_HEX)
        row.pack(fill="x", padx=14, pady=(0, 14))

        self.entry_var = tk.StringVar()
        entry = tk.Entry(
            row,
            textvariable=self.entry_var,
            font=("Segoe UI", 11),
            bg=FIELD_BG_HEX,
            fg=TEXT_PRIMARY,
            insertbackground=TEXT_PRIMARY,
            relief="flat",
            highlightthickness=1,
            highlightbackground=ACCENT,
            highlightcolor=TEXT_PRIMARY,
        )
        entry.pack(side="left", fill="x", expand=True, ipady=6)
        entry.bind("<Return>", self._submit_text)
        self.entry = entry

        self.mic_btn = tk.Button(
            row,
            text="\U0001F3A4",
            bg=FIELD_BG_HEX,
            fg=TEXT_PRIMARY,
            activebackground="#1C1C1C",
            bd=0,
            relief="flat",
            cursor="hand2",
            command=self._submit_voice,
        )
        self.mic_btn.pack(side="left", padx=(8, 0), ipady=4, ipadx=6)

        self.root.after(50, lambda: (self.root.focus_force(), entry.focus_set()))
        self._poll_queue()
        self.root.mainloop()

    def _place_bottom_right(self):
        self.root.update_idletasks()
        sw, sh = self.root.winfo_screenwidth(), self.root.winfo_screenheight()
        x = sw - self.width - 30
        y = sh - self.height - 70
        self.root.geometry(f"{self.width}x{self.height}+{x}+{y}")

    def _submit_text(self, _event=None):
        typed = self.entry_var.get().strip()
        if not typed or self.on_submit_text is None:
            return
        self.entry_var.set("")
        self._run_in_background(self.on_submit_text, typed)

    def _submit_voice(self):
        if self.on_submit_voice is not None:
            self._run_in_background(self.on_submit_voice)

    @staticmethod
    def _run_in_background(fn, *args):
        import threading

        threading.Thread(target=fn, args=args, daemon=True).start()

    def _poll_queue(self):
        try:
            while True:
                kind, payload = self._queue.get_nowait()
                if kind == "status":
                    self.status_var.set(payload)
                elif kind == "exchange":
                    question, answer = payload
                    self._append(f"YOU  {question}\n", "q")
                    self._append(f"{answer}\n\n", "a")
                elif kind == "notice":
                    self._append(f"{payload}\n\n", "n")
                elif kind == "show":
                    self.root.deiconify()
                    self.root.lift()
                    self.root.focus_force()
                elif kind == "quit":
                    self.root.destroy()
                    return  # stop polling, nothing left to do
        except queue.Empty:
            pass
        self.root.after(80, self._poll_queue)

    def _append(self, text, tag):
        self.log.configure(state="normal")
        self.log.insert("end", text, tag)
        self.log.see("end")
        self.log.configure(state="disabled")
