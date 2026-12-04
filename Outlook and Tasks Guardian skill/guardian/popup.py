"""The Sui island pop-up (pythonw -m guardian.popup '<json>'). Black box, dot grid, the
four stepped bars, the white tag with a blue triangle, light text, sliding stepped-blue
blocks on the right, mono action labels you click. Bottom-right (Jarvis's island owns the
bottom centre). Closes itself after `seconds` unless the pointer is on it."""
from __future__ import annotations

import ctypes
import json
import math
import sys
import time
import tkinter as tk
import tkinter.font as tkfont
import urllib.request

BLACK, LINE, BLUE, WHITE, DIM, TEXT = "#040509", "#283450", "#1e6cff", "#eef2fa", "#96a0b6", "#f4f6fc"
RAMP = [(4, 5, 9), (6, 15, 45), (8, 22, 70), (19, 62, 156), (30, 108, 255), (134, 174, 248), (238, 242, 250)]
VERB = {"Done": "done", "Snooze 15m": "snooze", "Reschedule": "move", "Start": "start", "Open": None}


def _hex(c):
    return "#%02x%02x%02x" % c


def main(n: dict):
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        pass
    root = tk.Tk()
    root.withdraw()
    s = root.winfo_fpixels("1i") / 96.0
    W, BW = round(440 * s), round(84 * s)
    f_tag = tkfont.Font(family="Consolas", size=-round(10 * s))
    f_txt = tkfont.Font(family="Segoe UI Light", size=-round(16 * s))
    f_body = tkfont.Font(family="Segoe UI", size=-round(12 * s))
    f_act = tkfont.Font(family="Consolas", size=-round(11 * s))
    pad, tx = round(16 * s), round(44 * s)
    txt_w = W - tx - BW - round(26 * s)          # room for the close X

    root.overrideredirect(True)
    root.attributes("-topmost", True)
    root.attributes("-alpha", 0.0)
    root.configure(bg=BLACK)
    cv = tk.Canvas(root, bg=BLACK, highlightthickness=1, highlightbackground=LINE, bd=0)
    cv.pack(fill="both", expand=True)

    # text (measure first, then size the window)
    y = pad
    label = n.get("tag", "Guardian").upper()
    tw = f_tag.measure(label) + round(16 * s)
    th = round(f_tag.metrics("linespace") * 1.25)
    cv.create_rectangle(tx, y, tx + tw, y + th, fill="#f0f3fa", width=0)
    t3 = round(3 * s)
    cy = y + th // 2
    cv.create_polygon(tx + t3, cy + t3, tx + 3 * t3, cy + t3, tx + 2 * t3, cy - t3, fill=BLUE, width=0)
    cv.create_text(tx + round(11 * s), cy, text=label, font=f_tag, fill="#080a10", anchor="w")
    y += th + round(8 * s)
    tid = cv.create_text(tx, y, text=n.get("title", ""), font=f_txt, fill=TEXT, anchor="nw", width=txt_w)
    y = cv.bbox(tid)[3] + round(3 * s)
    if n.get("body"):
        bid = cv.create_text(tx, y, text=n["body"], font=f_body, fill=DIM, anchor="nw", width=txt_w)
        y = cv.bbox(bid)[3] + round(2 * s)
    y += round(8 * s)
    x = tx
    api = n.get("api", "http://127.0.0.1:8781")

    def act(label):
        verb = VERB.get(label)
        if label == "Open" and n.get("link"):
            import webbrowser
            webbrowser.open(n["link"])
        elif verb and n.get("task_id"):
            try:
                urllib.request.urlopen(urllib.request.Request(
                    f"{api}/api/task/{n['task_id']}/{verb}", method="POST"), timeout=5)
            except Exception:
                pass
        close()

    for a in n.get("actions", []):
        t = cv.create_text(x, y, text=a.upper(), font=f_act, fill="#9cc0ff", anchor="nw")
        bb = cv.bbox(t)
        r = cv.create_rectangle(bb[0] - 5, bb[1] - 3, bb[2] + 5, bb[3] + 3, outline=LINE)
        for item in (t, r):
            cv.tag_bind(item, "<Button-1>", lambda e, a=a: act(a))
            cv.tag_bind(item, "<Enter>", lambda e, r=r: cv.itemconfig(r, outline=BLUE))
            cv.tag_bind(item, "<Leave>", lambda e, r=r: cv.itemconfig(r, outline=LINE))
        x = bb[2] + round(18 * s)
    H = max(round(84 * s), (cv.bbox("all")[3] if n.get("actions") else y) + pad)

    # close X, top right of the text column;
    # a wide invisible hit box so it's easy to click; Esc closes too
    xr, xc = round(5 * s), (W - BW - round(14 * s), pad + round(6 * s))
    xa = cv.create_line(xc[0] - xr, xc[1] - xr, xc[0] + xr, xc[1] + xr, fill=DIM, width=max(1, round(1.4 * s)))
    xb = cv.create_line(xc[0] - xr, xc[1] + xr, xc[0] + xr, xc[1] - xr, fill=DIM, width=max(1, round(1.4 * s)))
    on_x = lambda e: abs(e.x - xc[0]) <= 3 * xr and abs(e.y - xc[1]) <= 3 * xr   # noqa: E731  a 30 px hit box

    def x_hover(e):
        hot = on_x(e)
        cv.itemconfig(xa, fill=WHITE if hot else DIM)
        cv.itemconfig(xb, fill=WHITE if hot else DIM)
        cv.config(cursor="hand2" if hot else "")
    cv.bind("<Motion>", x_hover, add="+")
    cv.bind("<Button-1>", lambda e: close() if on_x(e) else None, add="+")
    root.bind("<Escape>", lambda e: close())

    # dot grid (static) and the meter
    step = max(4, round(5 * s))
    for yy in range(step // 2, H, step):
        for xx in range(step // 2, W - BW, step):
            cv.create_rectangle(xx, yy, xx, yy, outline="#141a28", width=1)
    cv.tag_lower("all")  # dots behind the text... then lift the text back
    for it in cv.find_all():
        if cv.type(it) in ("text", "polygon", "line") or (cv.type(it) == "rectangle" and cv.itemcget(it, "fill") == "#f0f3fa"):
            cv.tag_raise(it)
    bars, seg = [], round(5 * s)
    mx, mb = round(16 * s), H // 2 + 3 * seg
    for i, v in enumerate((3, 5, 4, 2)):
        col = []
        for k in range(6):
            col.append(cv.create_rectangle(mx + i * round(5 * s), mb - (k + 1) * seg + 1,
                                           mx + i * round(5 * s) + round(3 * s) - 1, mb - k * seg,
                                           fill=_hex(RAMP[min(6, k + 1)]) if k < v else BLACK, width=0))
        bars.append(col)

    # sliding blocks: rows of stepped gradient cells
    rows = max(4, round(H / (13 * s)))
    rh, cell = H / rows, max(3, round(5 * s))
    cells = []
    for i in range(rows):
        for cx in range(0, BW, cell):
            cells.append((i, cx, cv.create_rectangle(W - BW + cx, round(i * rh), W - BW + cx + cell,
                                                     round((i + 1) * rh) - 1, fill=BLACK, width=0)))
    speeds = (0.35, -0.5, 0.25, -0.3)
    root.geometry(f"{W}x{H}+0+0")

    # place: bottom-right of the work area
    class RECT(ctypes.Structure):
        _fields_ = [("l", ctypes.c_long), ("t", ctypes.c_long), ("r", ctypes.c_long), ("b", ctypes.c_long)]
    wa = RECT()
    ctypes.windll.user32.SystemParametersInfoW(0x30, 0, ctypes.byref(wa), 0)
    m = round(18 * s)
    root.geometry(f"{W}x{H}+{wa.r - W - m}+{wa.b - H - m}")
    root.deiconify()
    try:   # Windows 11 small rounded corners, like the island's 5 px
        hwnd = ctypes.windll.user32.GetParent(root.winfo_id())
        ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, 33, ctypes.byref(ctypes.c_int(3)), 4)
    except Exception:
        pass

    t0, hover = time.time(), [False]
    life = float(n.get("seconds", 14))
    root.bind("<Enter>", lambda e: hover.__setitem__(0, True))
    root.bind("<Leave>", lambda e: hover.__setitem__(0, False))
    closing = [False]

    def close():
        closing[0] = True

    def tick():
        t = time.time() - t0
        a = root.attributes("-alpha")
        if closing[0]:
            if a <= 0.05:
                root.destroy()
                return
            root.attributes("-alpha", max(0.0, a - 0.12))
        elif a < 0.97:
            root.attributes("-alpha", min(0.97, a + 0.12))
        for i, cx, it in cells:
            fade = min(1.0, max(0.0, cx / (BW * 0.9)))
            ph = ((cx / (W * 0.5) + t * speeds[i % 4] + i * 0.37) % 1.0)
            v = abs(math.sin(math.pi * ph)) * 0.8
            v = math.floor(min(v, 0.999) * 7) / 6 * fade
            cv.itemconfig(it, fill=_hex(RAMP[min(6, round(v * 6))]))
        for i, col in enumerate(bars):
            lvl = 2 + round(3 * (0.5 + 0.5 * math.sin(t * 3 + i * 1.3)))
            for k, it in enumerate(col):
                cv.itemconfig(it, fill=_hex(RAMP[min(6, k + 1)]) if k < lvl else BLACK)
        if not hover[0] and t > life:
            close()
        root.after(42, tick)

    root.after(10, tick)
    root.mainloop()


if __name__ == "__main__":
    main(json.loads(sys.argv[1]) if len(sys.argv) > 1 else {
        "tag": "Up next · 15:00", "title": "Draft Northbridge one-pager: market sizing",
        "body": "45 min block until 15:45 · Google Tasks", "actions": ["Start", "Snooze 15m", "Reschedule"]})
