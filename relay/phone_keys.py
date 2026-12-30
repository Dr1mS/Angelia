"""Types an open reply on the phone of the game, without the game's launcher and the other mods
seeing the keys.

While the player writes, and only then, it takes the keys that would reach the game. Each thing
typed goes to the mod as presses of keys that no keyboard has, which nothing else listens to:
the mod can show it at once. The relay starts this as a program of its own, gives it a JSON object
on stdin ({"max", "folder"}), and reads {"text"} on stdout. An empty text means the player gave up.
It stops when its stdin closes: with the relay, at the latest.

It only starts when the window in front belongs to a program of the game's `folder`: a player who
just went to another window must keep the keyboard there.

Nothing is kept: the text only goes to the relay. When this program ends, for any reason,
Windows gives the keyboard back.
"""
import collections
import ctypes
import json
import os
import sys
import threading
import time
from ctypes import wintypes

# Codes Windows leaves unassigned. The mod reads the same ones: SIGNAL in angelia.luau.
DATA = tuple(range(0x97, 0x9F))  # the bits of a byte
CLOCK, PRESENT = 0x9F, 0xE8  # CLOCK changes with each byte
HOLD = 0.045  # seconds a byte stays: a frame, even at 25 a second
READY, ERASE, SEND, CANCEL = 0x02, 0x08, 0x0D, 0x1B
LONGEST = 600  # seconds: a forgotten text gives the keyboard back

SHIFT, CONTROL, MENU, CAPS = 0x10, 0x11, 0x12, 0x14
SIDES = {0xA0: SHIFT, 0xA1: SHIFT, 0xA2: CONTROL, 0xA3: CONTROL, 0xA5: MENU}
LEFT_ALT, ALTGR, WINDOWS = 0xA4, 0xA5, (0x5B, 0x5C)
LEFT_ALONE = {*WINDOWS, LEFT_ALT, 0x2C, *range(0x70, 0x88), *range(0xA6, 0xB8)}  # Print Screen, F keys, volume


class Writer:
    """What the keys type, with the layout of the player. `translate(code, scan, held, caps)`
    gives the characters, and keeps the dead keys."""

    def __init__(self, translate, most, caps=False):
        self.translate, self.most, self.caps = translate, most, caps
        self.text, self.held = "", set()

    def key(self, code, scan, down):
        """The bytes to show on the phone."""
        if code in SIDES:
            (self.held.add if down else self.held.discard)(code)
            return b""
        if not down:
            return b""
        if code == CAPS:
            self.caps = not self.caps
            return b""
        if code == 0x08:
            had, self.text = self.text, self.text[:-1]
            return bytes([ERASE if had else CANCEL])
        if code == 0x0D:
            return bytes([SEND]) if self.text.strip() else b""
        if code == 0x1B:
            return bytes([CANCEL])
        shown = b""
        for char in self.translate(code, scan, self.held, self.caps):
            data = char.encode("utf-8", "ignore")
            if char.isprintable() and len(self.text.encode("utf-8")) + len(data) <= self.most:
                self.text += char
                shown += data
        return shown


class Taken:
    """Which keys to keep from the game. One that was down before stays the game's until it is
    released, or it would look held for ever."""

    def __init__(self, held=()):
        self.ours, self.passing = set(), set(held)

    def __call__(self, code, down, in_game):
        if not down:
            self.passing.discard(code)
            if code in self.ours:
                self.ours.discard(code)
                return True
            return False
        if code in self.ours:
            return True
        if code in self.passing:
            return False
        if code in LEFT_ALONE or not in_game or self.passing & {LEFT_ALT, *WINDOWS}:
            self.passing.add(code)
            return False
        self.ours.add(code)
        return True


def signal(byte, clock):
    """[(code, down)] that shows a byte. The clock is last: the bits are settled by then."""
    return [(code, bool(byte >> bit & 1)) for bit, code in enumerate(DATA)] + [(CLOCK, clock)]


# ---------------------------------------------------------------- Windows

ULONG_PTR = ctypes.c_size_t


class KeyEvent(ctypes.Structure):  # KBDLLHOOKSTRUCT
    _fields_ = [("code", wintypes.DWORD), ("scan", wintypes.DWORD), ("flags", wintypes.DWORD),
                ("time", wintypes.DWORD), ("extra", ULONG_PTR)]


class KeyInput(ctypes.Structure):
    _fields_ = [("code", wintypes.WORD), ("scan", wintypes.WORD), ("flags", wintypes.DWORD),
                ("time", wintypes.DWORD), ("extra", ULONG_PTR), ("padding", ctypes.c_ubyte * 8)]


class Input(ctypes.Structure):
    _fields_ = [("type", wintypes.DWORD), ("key", KeyInput)]


def windows():
    user32, kernel32 = ctypes.WinDLL("user32", use_last_error=True), ctypes.WinDLL("kernel32", use_last_error=True)
    user32.SetWindowsHookExW.restype = ctypes.c_void_p
    user32.SetWindowsHookExW.argtypes = [ctypes.c_int, ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD]
    user32.UnhookWindowsHookEx.argtypes = [ctypes.c_void_p]
    user32.CallNextHookEx.restype = ctypes.c_ssize_t
    user32.CallNextHookEx.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_size_t, ctypes.c_void_p]
    user32.GetForegroundWindow.restype = ctypes.c_void_p
    user32.GetWindowThreadProcessId.argtypes = [ctypes.c_void_p, ctypes.POINTER(wintypes.DWORD)]
    user32.GetKeyboardLayout.restype = ctypes.c_void_p
    user32.ToUnicodeEx.argtypes = [ctypes.c_uint, ctypes.c_uint, ctypes.c_char_p, ctypes.c_wchar_p,
                                   ctypes.c_int, ctypes.c_uint, ctypes.c_void_p]
    user32.SendInput.argtypes = [ctypes.c_uint, ctypes.POINTER(Input), ctypes.c_int]
    kernel32.GetModuleHandleW.restype = ctypes.c_void_p
    kernel32.GetModuleHandleW.argtypes = [ctypes.c_wchar_p]
    kernel32.OpenProcess.restype = ctypes.c_void_p
    kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel32.QueryFullProcessImageNameW.argtypes = [ctypes.c_void_p, wintypes.DWORD, ctypes.c_wchar_p,
                                                    ctypes.POINTER(wintypes.DWORD)]
    kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
    return user32, kernel32


def front(user32):
    """(thread, process) of the window in front."""
    process = wintypes.DWORD()
    thread = user32.GetWindowThreadProcessId(user32.GetForegroundWindow(), ctypes.byref(process))
    return thread, process.value


def runs_from(kernel32, process, folder):
    """Whether the program of that process is in `folder`, or in one of its folders."""
    handle = kernel32.OpenProcess(0x1000, False, process)  # only what it is, not its memory
    if not handle:
        return False
    path, size = ctypes.create_unicode_buffer(32768), wintypes.DWORD(32768)
    found = kernel32.QueryFullProcessImageNameW(handle, 0, path, ctypes.byref(size))
    kernel32.CloseHandle(handle)
    return bool(found) and is_inside(path.value, folder)


def is_inside(path, folder):
    path, folder = (os.path.normcase(os.path.realpath(p)) for p in (path, folder))
    return path.startswith(folder.rstrip(os.sep) + os.sep)


def press(user32, keys):
    inputs = (Input * len(keys))(*[Input(1, KeyInput(code, 0, 0 if down else 2, 0, 0)) for code, down in keys])
    user32.SendInput(len(keys), inputs, ctypes.sizeof(Input))


def translator(user32, layout):
    def translate(code, scan, held, caps):
        state = bytearray(256)
        for side in held:
            state[side] = state[SIDES[side]] = 0x80
        if ALTGR in held:
            state[CONTROL] = 0x80
        state[CAPS] = 1 if caps else 0
        out = ctypes.create_unicode_buffer(8)
        # A dead key gives -1, and Windows keeps it for the next key of this program.
        count = user32.ToUnicodeEx(code, scan, bytes(state), out, 8, 0, layout)
        return out.value[:count] if count > 0 else ""
    return translate


def run(most, folder, stopped):
    user32, kernel32 = windows()
    thread, game = front(user32)
    if not runs_from(kernel32, game, folder):
        print("typing on the phone: the game is not in front, so the keyboard was not taken", file=sys.stderr)
        return ""
    writer = Writer(translator(user32, user32.GetKeyboardLayout(thread)), most, bool(user32.GetKeyState(CAPS) & 1))
    held = [code for code in range(1, 256) if user32.GetAsyncKeyState(code) & 0x8000]
    taken, typed, showing = Taken(held), collections.deque(), collections.deque([READY])
    main_thread, reply = kernel32.GetCurrentThreadId(), []

    @ctypes.WINFUNCTYPE(ctypes.c_ssize_t, ctypes.c_int, ctypes.c_size_t, ctypes.POINTER(KeyEvent))
    def on_key(number, message, event):
        if number == 0 and not event.contents.flags & 0x10:  # 0x10: pressed by a program, us for one
            code, down = event.contents.code, message in (0x100, 0x104)
            if taken(code, down, front(user32)[1] == game):
                typed.append((code, event.contents.scan, down))
                return 1
        return user32.CallNextHookEx(None, number, message, ctypes.cast(event, ctypes.c_void_p))

    def show():
        clock, end = False, time.monotonic() + LONGEST
        press(user32, [(PRESENT, True)])
        try:
            while time.monotonic() < end and not stopped.is_set():
                while typed:
                    showing.extend(writer.key(*typed.popleft()))
                if not showing:
                    time.sleep(0.005)
                    continue
                byte, clock = showing.popleft(), not clock
                press(user32, signal(byte, clock))
                time.sleep(HOLD)
                if byte in (SEND, CANCEL):
                    reply.append(writer.text.strip() if byte == SEND else "")
                    return
        finally:
            press(user32, [(code, False) for code in (PRESENT, CLOCK, *DATA)])
            user32.PostThreadMessageW(main_thread, 0x12, 0, 0)  # WM_QUIT

    hook = user32.SetWindowsHookExW(13, on_key, kernel32.GetModuleHandleW(None), 0)
    if not hook:
        raise ctypes.WinError(ctypes.get_last_error())
    message = wintypes.MSG()
    user32.PeekMessageW(ctypes.byref(message), None, 0, 0, 0)  # makes the queue of this thread
    shower = threading.Thread(target=show, daemon=True)
    shower.start()
    try:
        while user32.GetMessageW(ctypes.byref(message), None, 0, 0) > 0:
            pass
    finally:
        user32.UnhookWindowsHookEx(hook)
    shower.join(1)
    return reply[0] if reply else ""


def main():
    ask, stopped = json.loads(sys.stdin.buffer.readline().decode("utf-8")), threading.Event()

    def wait_for_the_end():
        sys.stdin.buffer.read()
        stopped.set()

    threading.Thread(target=wait_for_the_end, daemon=True).start()
    text = run(ask["max"], ask["folder"], stopped) if os.name == "nt" else ""
    sys.stdout.buffer.write(json.dumps({"text": text}).encode("utf-8"))
    sys.stdout.flush()
    os._exit(0)  # the thread above still waits


if __name__ == "__main__":
    main()
