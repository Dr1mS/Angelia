"""A small window over the game to type an open reply.

It takes the keyboard for itself, so the game and its overlays do not see the keys, and it
knows the whole layout. The relay starts it as a program of its own, gives it a JSON object
on stdin ({"name", "question", "icon", "max"}) and reads {"text"} on stdout. An empty text
means the player gave up.
"""
import ctypes
import json
import os
import sys
import tkinter as tk

DARK, PANEL, LINE, WHITE, GREY, ORANGE = "#17131f", "#241d30", "#3a3048", "#ffffff", "#a79fb5", "#d97757"


def take_keyboard(window):
    """Windows keeps a program in the background from taking the focus. One that has just
    pressed a key may, so press Alt first."""
    if os.name != "nt":
        window.focus_force()
        return
    user32 = ctypes.WinDLL("user32")
    user32.GetAncestor.restype = ctypes.c_void_p
    user32.GetAncestor.argtypes = [ctypes.c_void_p, ctypes.c_uint]
    user32.SetForegroundWindow.argtypes = [ctypes.c_void_p]
    user32.keybd_event(0x12, 0, 0, 0)
    user32.keybd_event(0x12, 0, 2, 0)
    user32.SetForegroundWindow(user32.GetAncestor(window.winfo_id(), 2))
    window.focus_force()


def build(ask, on_close):
    """The window, its text field, and what sends the reply."""
    root = tk.Tk()
    root.withdraw()
    root.title("Angelia")
    root.overrideredirect(True)
    root.attributes("-topmost", True)
    root.configure(bg=ORANGE)
    frame = tk.Frame(root, bg=DARK, padx=18, pady=16)
    frame.pack(padx=2, pady=2)
    head = tk.Frame(frame, bg=DARK)
    head.pack(fill="x")
    if ask.get("icon"):
        root.icon = tk.PhotoImage(file=ask["icon"]).subsample(5)
        tk.Label(head, image=root.icon, bg=DARK, bd=0).pack(side="left", padx=(0, 12))
    words = tk.Frame(head, bg=DARK)
    words.pack(side="left", fill="x")
    tk.Label(words, text=ask["name"], bg=DARK, fg=WHITE, font=("Segoe UI Semibold", 14)).pack(anchor="w")
    tk.Label(words, text=ask["question"], bg=DARK, fg=GREY, font=("Segoe UI", 11), justify="left",
             wraplength=440).pack(anchor="w")
    value = tk.StringVar()
    field = tk.Entry(frame, textvariable=value, width=46, bg=PANEL, fg=WHITE, insertbackground=ORANGE,
                     relief="flat", highlightthickness=1, highlightbackground=LINE, highlightcolor=ORANGE,
                     font=("Segoe UI", 14))
    field.pack(fill="x", pady=(14, 8), ipady=8)
    foot = tk.Frame(frame, bg=DARK)
    foot.pack(fill="x")
    tk.Label(foot, text="Enter to send, Esc to cancel", bg=DARK, fg=GREY, font=("Segoe UI", 10)).pack(side="left")
    count = tk.Label(foot, bg=DARK, fg=GREY, font=("Segoe UI", 10))
    count.pack(side="right")

    def changed(*_):
        text = value.get()
        kept = text.encode("utf-8")[:ask["max"]].decode("utf-8", "ignore")
        if kept != text:
            value.set(kept)
            return
        count.configure(text=f"{len(text.encode('utf-8'))} / {ask['max']}")

    def close(text):
        on_close(text)
        root.destroy()

    def send(_=None):
        # The Enter that picked the reply in the game may still be down.
        if value.get().strip():
            close(value.get().strip())

    value.trace_add("write", changed)
    changed()
    root.bind("<Return>", send)
    root.bind("<KP_Enter>", send)
    root.bind("<Escape>", lambda _: close(""))
    root.update_idletasks()
    x = (root.winfo_screenwidth() - root.winfo_reqwidth()) // 2
    y = int(root.winfo_screenheight() * 0.62)
    root.geometry(f"+{x}+{y}")
    return root, field


def main():
    ask = json.loads(sys.stdin.buffer.read().decode("utf-8"))
    user32 = ctypes.WinDLL("user32") if os.name == "nt" else None
    if user32:
        user32.SetProcessDPIAware()
        user32.GetForegroundWindow.restype = ctypes.c_void_p
        user32.SetForegroundWindow.argtypes = [ctypes.c_void_p]
        game = user32.GetForegroundWindow()
    reply = []
    root, field = build(ask, reply.append)
    root.deiconify()

    def focus(tries=10):
        take_keyboard(root)
        field.focus_set()
        if tries and root.focus_displayof() is None:
            root.after(50, focus, tries - 1)

    root.after(10, focus)
    root.mainloop()
    if user32 and game:
        user32.SetForegroundWindow(game)
    sys.stdout.buffer.write(json.dumps({"text": reply[0] if reply else ""}).encode("utf-8"))


if __name__ == "__main__":
    main()
