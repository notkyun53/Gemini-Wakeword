"""
The popup card — redesigned as a floating, rounded, dark card in Claude's
orange/black palette (a left accent bar in Claude's brand orange "Crail",
near-black body, cream text), with a slide-up entrance and an animated
3-bar "listening" waveform instead of a static "Listening..." label.

Rounded + truly transparent corners (so it reads as a floating card on the
desktop, not a gray rectangle) uses a Windows-only Tkinter trick:
`-transparentcolor` makes one sentinel color fully see-through, and the
card itself is a PIL-rendered RGBA image with alpha-transparent corners
that reveal that sentinel. On non-Windows this degrades gracefully to a
plain (square-cornered) window.
"""

import sys
import tkinter as tk
from PIL import Image, ImageDraw, ImageTk, ImageChops

IS_WINDOWS = sys.platform == "win32"

# --- Claude-ish orange/black palette ---
CARD_BG = (25, 24, 23, 255)        # near-black card body
CARD_BG_HEX = "#191817"
ACCENT = (217, 119, 87, 255)       # "Crail" orange
ACCENT_HEX = "#D97757"
TEXT_PRIMARY = "#F5F4ED"           # warm off-white
TEXT_MUTED = "#A39E97"
SENTINEL = "#FE01FE"               # arbitrary magenta used only as the "see-through" marker
RADIUS = 20
ACCENT_BAR_W = 5


def _rounded_card_image(width: int, height: int) -> Image.Image:
    """
    Builds the rounded card with its left accent strip. The strip is drawn
    as a flat rectangle, then its alpha is clipped against the main card's
    own rounded-corner silhouette (via ImageChops.multiply on the alpha
    channels) so it naturally follows the curve at the top/bottom-left
    corners instead of squaring them off.
    """
    base = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    ImageDraw.Draw(base).rounded_rectangle(
        [0, 0, width - 1, height - 1], radius=RADIUS, fill=CARD_BG
    )

    accent_layer = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    ImageDraw.Draw(accent_layer).rectangle(
        [0, 0, ACCENT_BAR_W, height], fill=ACCENT
    )
    clipped_alpha = ImageChops.multiply(base.split()[3], accent_layer.split()[3])
    accent_layer.putalpha(clipped_alpha)

    return Image.alpha_composite(base, accent_layer)


def _measure_height(root, text, wraplength, font) -> int:
    probe = tk.Label(root, text=text, font=font, wraplength=wraplength, justify="left")
    probe.update_idletasks()
    h = probe.winfo_reqheight()
    probe.destroy()
    return h


def _animate_slide(root, target_x, target_y, width, height, steps=10, delay=12):
    start_y = target_y + 40
    for i in range(steps + 1):
        t = i / steps
        eased = 1 - (1 - t) ** 3  # ease-out cubic
        y = int(start_y + (target_y - start_y) * eased)
        root.geometry(f"{width}x{height}+{target_x}+{y}")
        root.update()
        root.after(delay)


def _start_listening_animation(canvas, bars):
    import math

    frame = {"n": 0}

    def step():
        heights = [6 + 10 * abs(math.sin((frame["n"] + i * 7) / 6)) for i in range(len(bars))]
        for idx, bar in enumerate(bars):
            x0, _, x1, y1 = canvas.coords(bar)
            canvas.coords(bar, x0, y1 - heights[idx], x1, y1)
        frame["n"] += 1
        canvas.after(60, step)

    step()


def show_popup(
    text: str,
    width: int = 380,
    seconds: int = 10,
    title: str = "Gemini",
    mode: str = "answer",
):
    """
    mode: "answer" (default) shows title + text. "listening" shows an
    animated 3-bar waveform instead of static text, for the brief moment
    right after the wake word fires.
    """
    root = tk.Tk()
    root.overrideredirect(True)
    root.attributes("-topmost", True)

    if IS_WINDOWS:
        root.configure(bg=SENTINEL)
        root.attributes("-transparentcolor", SENTINEL)
    else:
        root.configure(bg=CARD_BG_HEX)

    pad_x, pad_y = 18, 16
    header_font = ("Segoe UI", 10, "bold")
    body_font = ("Segoe UI", 11)

    # Measure content height first so the rounded card image matches.
    header_h = _measure_height(root, title, width - pad_x * 2, header_font)
    body_h = 36 if mode == "listening" else _measure_height(
        root, text, width - pad_x * 2, body_font
    )
    card_h = pad_y * 2 + header_h + 8 + body_h

    card_img = _rounded_card_image(width, card_h)
    photo = ImageTk.PhotoImage(card_img)

    bg_label = tk.Label(root, image=photo, bg=SENTINEL if IS_WINDOWS else CARD_BG_HEX, bd=0)
    bg_label.image = photo  # keep a reference alive
    bg_label.place(x=0, y=0)

    header = tk.Label(
        root, text=title, bg=CARD_BG_HEX, fg=ACCENT_HEX, font=header_font, anchor="w"
    )
    header.place(x=pad_x + ACCENT_BAR_W, y=pad_y, width=width - pad_x * 2 - ACCENT_BAR_W)

    if mode == "listening":
        canvas = tk.Canvas(
            root, width=60, height=body_h, bg=CARD_BG_HEX, highlightthickness=0
        )
        canvas.place(x=pad_x + ACCENT_BAR_W, y=pad_y + header_h + 8)
        bar_w, gap = 6, 10
        bars = []
        y_base = body_h - 4
        for i in range(4):
            x0 = i * (bar_w + gap)
            bar = canvas.create_rectangle(
                x0, y_base - 6, x0 + bar_w, y_base, fill=ACCENT_HEX, outline=""
            )
            bars.append(bar)
        _start_listening_animation(canvas, bars)
    else:
        body = tk.Label(
            root,
            text=text,
            bg=CARD_BG_HEX,
            fg=TEXT_PRIMARY,
            font=body_font,
            wraplength=width - pad_x * 2 - ACCENT_BAR_W,
            justify="left",
            anchor="nw",
        )
        body.place(
            x=pad_x + ACCENT_BAR_W,
            y=pad_y + header_h + 8,
            width=width - pad_x * 2 - ACCENT_BAR_W,
            height=body_h,
        )
        body.bind("<Button-1>", lambda _e: root.destroy())

    header.bind("<Button-1>", lambda _e: root.destroy())
    bg_label.bind("<Button-1>", lambda _e: root.destroy())

    root.update_idletasks()
    screen_w = root.winfo_screenwidth()
    screen_h = root.winfo_screenheight()
    target_x = screen_w - width - 20
    target_y = screen_h - card_h - 60

    _animate_slide(root, target_x, target_y, width, card_h)

    root.after(seconds * 1000, root.destroy)
    root.mainloop()


def show_text_prompt(width: int = 380, title: str = "Ask Gemini"):
    """
    Same floating card, but with a text box instead of an answer — the
    "type instead of speak" fallback, like the keyboard icon on Android's
    Assistant when it can't hear you. Enter submits, Escape/closing the
    window cancels. Blocks until one of those happens and returns the
    typed text, or None if cancelled / left blank.
    """
    root = tk.Tk()
    root.overrideredirect(True)
    root.attributes("-topmost", True)

    if IS_WINDOWS:
        root.configure(bg=SENTINEL)
        root.attributes("-transparentcolor", SENTINEL)
    else:
        root.configure(bg=CARD_BG_HEX)

    pad_x, pad_y = 18, 16
    header_font = ("Segoe UI", 10, "bold")
    entry_font = ("Segoe UI", 12)
    entry_h = 32

    header_h = _measure_height(root, title, width - pad_x * 2, header_font)
    card_h = pad_y * 2 + header_h + 10 + entry_h

    card_img = _rounded_card_image(width, card_h)
    photo = ImageTk.PhotoImage(card_img)

    bg_label = tk.Label(root, image=photo, bg=SENTINEL if IS_WINDOWS else CARD_BG_HEX, bd=0)
    bg_label.image = photo
    bg_label.place(x=0, y=0)

    header = tk.Label(
        root, text=title, bg=CARD_BG_HEX, fg=ACCENT_HEX, font=header_font, anchor="w"
    )
    header.place(x=pad_x + ACCENT_BAR_W, y=pad_y, width=width - pad_x * 2 - ACCENT_BAR_W)

    entry_var = tk.StringVar()
    entry = tk.Entry(
        root,
        textvariable=entry_var,
        font=entry_font,
        bg="#2A2825",
        fg=TEXT_PRIMARY,
        insertbackground=TEXT_PRIMARY,
        relief="flat",
    )
    entry.place(
        x=pad_x + ACCENT_BAR_W,
        y=pad_y + header_h + 10,
        width=width - pad_x * 2 - ACCENT_BAR_W - 10,
        height=entry_h,
    )

    result = {"text": None}

    def submit(_event=None):
        result["text"] = entry_var.get().strip() or None
        root.destroy()

    def cancel(_event=None):
        result["text"] = None
        root.destroy()

    entry.bind("<Return>", submit)
    entry.bind("<Escape>", cancel)
    root.protocol("WM_DELETE_WINDOW", cancel)

    root.update_idletasks()
    screen_w = root.winfo_screenwidth()
    screen_h = root.winfo_screenheight()
    target_x = screen_w - width - 20
    target_y = screen_h - card_h - 60

    _animate_slide(root, target_x, target_y, width, card_h)
    root.after(50, lambda: (root.focus_force(), entry.focus_set()))

    root.mainloop()
    return result["text"]
