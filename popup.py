"""
The popup card — minimal black-and-white design (Resend-style: pure black
card, a hairline white-on-black border instead of a colored accent, tight
uppercase micro-labels, plenty of negative space).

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

# --- Minimal black/white palette ---
CARD_BG = (8, 8, 8, 255)           # near-pure-black card body
CARD_BG_HEX = "#080808"
FIELD_BG_HEX = "#121212"           # entry/button fill, one shade up from the card
BORDER = (255, 255, 255, 46)       # faint white hairline, ~18% opacity
TEXT_PRIMARY = "#FFFFFF"
TEXT_MUTED = "#8A8A8A"
SENTINEL = "#FE01FE"               # arbitrary magenta used only as the "see-through" marker
RADIUS = 12
BORDER_W = 1


def _rounded_card_image(width: int, height: int) -> Image.Image:
    """Flat black card, rounded corners, a single faint hairline border — no accent color."""
    base = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    draw = ImageDraw.Draw(base)
    draw.rounded_rectangle([0, 0, width - 1, height - 1], radius=RADIUS, fill=CARD_BG)
    draw.rounded_rectangle(
        [0, 0, width - 1, height - 1], radius=RADIUS, outline=BORDER, width=BORDER_W
    )
    return base


def _mic_icon(size: int = 20, color: str = TEXT_PRIMARY) -> Image.Image:
    """A plain outline mic glyph, drawn flat (no external icon assets needed)."""
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    w = size
    cap_w = w * 0.30
    cap_h = w * 0.46
    cx = w / 2
    cap_top = w * 0.08
    d.rounded_rectangle(
        [cx - cap_w / 2, cap_top, cx + cap_w / 2, cap_top + cap_h],
        radius=cap_w / 2,
        outline=color,
        width=2,
    )
    arc_top = cap_top + cap_h - w * 0.08
    arc_bottom = w * 0.76
    d.arc(
        [cx - cap_w * 0.95, arc_top, cx + cap_w * 0.95, arc_bottom],
        start=0,
        end=180,
        fill=color,
        width=2,
    )
    stem_y0 = (arc_top + arc_bottom) / 2
    d.line([cx, stem_y0, cx, w * 0.90], fill=color, width=2)
    base_w = cap_w * 0.85
    d.line([cx - base_w / 2, w * 0.90, cx + base_w / 2, w * 0.90], fill=color, width=2)
    return img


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


def _new_card_root():
    root = tk.Tk()
    root.overrideredirect(True)
    root.attributes("-topmost", True)
    if IS_WINDOWS:
        root.configure(bg=SENTINEL)
        root.attributes("-transparentcolor", SENTINEL)
    else:
        root.configure(bg=CARD_BG_HEX)
    return root


def _place_bottom_right(root, width, card_h):
    root.update_idletasks()
    screen_w = root.winfo_screenwidth()
    screen_h = root.winfo_screenheight()
    target_x = screen_w - width - 20
    target_y = screen_h - card_h - 60
    _animate_slide(root, target_x, target_y, width, card_h)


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
    root = _new_card_root()

    pad_x, pad_y = 18, 16
    header_font = ("Segoe UI", 9, "bold")
    body_font = ("Segoe UI", 11)
    title_label = title.upper()

    header_h = _measure_height(root, title_label, width - pad_x * 2, header_font)
    body_h = 36 if mode == "listening" else _measure_height(
        root, text, width - pad_x * 2, body_font
    )
    card_h = pad_y * 2 + header_h + 8 + body_h

    card_img = _rounded_card_image(width, card_h)
    photo = ImageTk.PhotoImage(card_img)

    bg_label = tk.Label(root, image=photo, bg=SENTINEL if IS_WINDOWS else CARD_BG_HEX, bd=0)
    bg_label.image = photo
    bg_label.place(x=0, y=0)

    header = tk.Label(
        root, text=title_label, bg=CARD_BG_HEX, fg=TEXT_MUTED, font=header_font, anchor="w"
    )
    header.place(x=pad_x, y=pad_y, width=width - pad_x * 2)

    if mode == "listening":
        canvas = tk.Canvas(root, width=60, height=body_h, bg=CARD_BG_HEX, highlightthickness=0)
        canvas.place(x=pad_x, y=pad_y + header_h + 8)
        bar_w, gap = 6, 10
        bars = []
        y_base = body_h - 4
        for i in range(4):
            x0 = i * (bar_w + gap)
            bar = canvas.create_rectangle(
                x0, y_base - 6, x0 + bar_w, y_base, fill=TEXT_PRIMARY, outline=""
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
            wraplength=width - pad_x * 2,
            justify="left",
            anchor="nw",
        )
        body.place(x=pad_x, y=pad_y + header_h + 8, width=width - pad_x * 2, height=body_h)
        body.bind("<Button-1>", lambda _e: root.destroy())

    header.bind("<Button-1>", lambda _e: root.destroy())
    bg_label.bind("<Button-1>", lambda _e: root.destroy())

    _place_bottom_right(root, width, card_h)

    root.after(seconds * 1000, root.destroy)
    root.mainloop()


def show_ask_bar(width: int = 380, title: str = "Ask Gemini", mic_enabled: bool = True):
    """
    One input bar: type a prompt and hit Enter, or click the mic icon to
    speak instead (when a microphone is available). Escape or closing the
    window cancels.

    Returns a (mode, value) tuple:
      ("text", "what you typed")  — Enter with non-empty text
      ("voice", None)             — mic icon clicked
      (None, None)                — cancelled / closed empty
    """
    root = _new_card_root()

    pad_x, pad_y = 16, 14
    header_font = ("Segoe UI", 9, "bold")
    entry_font = ("Segoe UI", 12)
    row_h = 36
    mic_btn_w = 36 if mic_enabled else 0
    gap = 8 if mic_enabled else 0

    header_h = _measure_height(root, title.upper(), width - pad_x * 2, header_font)
    card_h = pad_y * 2 + header_h + 10 + row_h

    card_img = _rounded_card_image(width, card_h)
    photo = ImageTk.PhotoImage(card_img)
    bg_label = tk.Label(root, image=photo, bg=SENTINEL if IS_WINDOWS else CARD_BG_HEX, bd=0)
    bg_label.image = photo
    bg_label.place(x=0, y=0)

    header = tk.Label(
        root, text=title.upper(), bg=CARD_BG_HEX, fg=TEXT_MUTED, font=header_font, anchor="w"
    )
    header.place(x=pad_x, y=pad_y, width=width - pad_x * 2)

    row_y = pad_y + header_h + 10
    entry_w = width - pad_x * 2 - mic_btn_w - gap

    entry_var = tk.StringVar()
    entry = tk.Entry(
        root,
        textvariable=entry_var,
        font=entry_font,
        bg=FIELD_BG_HEX,
        fg=TEXT_PRIMARY,
        insertbackground=TEXT_PRIMARY,
        relief="flat",
        highlightthickness=1,
        highlightbackground="#2A2A2A",
        highlightcolor=TEXT_PRIMARY,
    )
    entry.place(x=pad_x, y=row_y, width=entry_w, height=row_h)

    result = {"mode": None, "value": None}

    def submit_text(_event=None):
        typed = entry_var.get().strip()
        if typed:
            result["mode"], result["value"] = "text", typed
            root.destroy()

    def cancel(_event=None):
        root.destroy()

    def trigger_voice():
        result["mode"] = "voice"
        root.destroy()

    entry.bind("<Return>", submit_text)
    entry.bind("<Escape>", cancel)
    root.protocol("WM_DELETE_WINDOW", cancel)

    if mic_enabled:
        mic_photo = ImageTk.PhotoImage(_mic_icon(18, TEXT_PRIMARY))
        mic_btn = tk.Button(
            root,
            image=mic_photo,
            bg=FIELD_BG_HEX,
            activebackground="#1C1C1C",
            bd=0,
            relief="flat",
            highlightthickness=1,
            highlightbackground="#2A2A2A",
            cursor="hand2",
            command=trigger_voice,
        )
        mic_btn.image = mic_photo
        mic_btn.place(x=pad_x + entry_w + gap, y=row_y, width=mic_btn_w, height=row_h)

    _place_bottom_right(root, width, card_h)
    root.after(50, lambda: (root.focus_force(), entry.focus_set()))

    root.mainloop()
    return result["mode"], result["value"]
