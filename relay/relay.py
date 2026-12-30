"""Relay between Diaulos and the GTA 6 phone.

An agent writes to `ext:gta` through Diaulos. The relay shows its message as a text on the
in-game phone and sends the reply back to the agent.

    python relay.py

It finds the game in the settings of Tequila Launcher and copies the mod there. With
another launcher, give the folder where VISE is installed: python relay.py "C:/.../folder".

It talks to the mod through two files in VISE's `scripts` folder: it writes
`angelia_inbox.luau`, which VISE hot-reloads, and reads `.data/angelia.json`, which VISE
saves for the mod. No port is opened.

Python 3.8 or later, standard library only.
"""
import argparse
import contextlib
import ctypes
import filecmp
import glob
import hashlib
import json
import os
import pathlib
import queue
import re
import signal
import sqlite3
import subprocess
import sys
import threading
import time
import uuid

ADDRESS = "ext:gta"
MAX_CHOICES = 7    # the phone shows 8 replies, and the last one is the open reply
MAX_LABEL = 63     # bytes, a limit of VISE
MAX_TEXT = 240     # bytes, a limit of VISE
MAX_PARTS = 6      # texts per message: a longer one is cut on the phone, not in the app
MAX_FULL = 8000    # bytes of a message in the app
MAX_INBOX = 20     # messages handed to the game at once, the others follow
MAX_WRITERS = 10  # agents remembered because they wrote
HOLD_SECONDS = 24 * 3600  # how long an answer waits for a Claude session that sleeps
HOLD_RETRY_SECONDS = 10
FOLLOW_SECONDS = 1  # between two looks at the work of the agents
OPEN_REPLY = "Something else..."
OPEN_REPLY_MAX = 200  # bytes
WRITE = "to:"      # starts the key of a text the player writes first
URGENT_RE = re.compile(r"\s*\W?urgent\W?\s*[:!]", re.IGNORECASE)  # starts a text that cannot wait
BUSY = ("The player is busy in the game. Your message is on the phone, and they will be told as soon as "
        "they are free. Go on with what does not need their answer. If something cannot wait, start "
        "your message with URGENT: and they will see it at once. This note needs no answer.")
CHOICE_RE = re.compile(r"^\s*(\d{1,2})\s*[).:]\s+(\S.*?)\s*$")
AGENTS = {"claude": "Claude", "codex": "Codex", "agy": "Antigravity", "vibe": "Vibe"}


# ---------------------------------------------------------------- text

def shorten(text, size, end="…"):
    """The text within `size` bytes, without breaking a character."""
    if len(text.encode("utf-8")) <= size:
        return text
    room = size - len(end.encode("utf-8"))
    return text.encode("utf-8")[:room].decode("utf-8", "ignore").rstrip() + end


def parse_message(body):
    """(text, choices): the choices are the lines "1) ... 2) ..." that end a question.

    A numbered list with no "?" or "choices" before it is plain text: a report must not
    turn into a question.
    """
    lines = [line.rstrip() for line in body.strip().splitlines()]
    choices, i = [], len(lines)
    while i > 0:
        found = CHOICE_RE.match(lines[i - 1])
        if found:
            choices.insert(0, (int(found.group(1)), found.group(2)))
        elif lines[i - 1].strip():
            break
        i -= 1
    text = "\n".join(lines[:i]).strip()
    in_order = [n for n, _ in choices] == list(range(1, len(choices) + 1))
    question = "?" in text or re.search(r"\b(choices|choix)\b", text, re.IGNORECASE)
    if len(choices) < 2 or not in_order or not question:
        return body.strip(), []
    return text, [label for _, label in choices]


def split_texts(text):
    """The text in parts of at most MAX_TEXT bytes, cut between words."""
    parts, current = [], ""
    for word in text.split():
        word = shorten(word, MAX_TEXT)
        longer = (current + " " + word).strip()
        if len(longer.encode("utf-8")) > MAX_TEXT:
            parts.append(current)
            current = word
        else:
            current = longer
    if current:
        parts.append(current)
    if len(parts) > MAX_PARTS:
        parts = parts[:MAX_PARTS]
        parts[-1] = shorten(parts[-1], MAX_TEXT - 4, "") + " …"
    return parts


def contact_names(senders, chosen):
    """{address: name}. "Claude" for a session alone, "Claude · folder" when there are several.

    `senders` maps the addresses to their project folder, or "" when it is unknown.
    """
    names = {}
    for address, folder in senders.items():
        kind, _, session = address.partition(":")
        if kind == "remote":  # remote:<machine>/<address>
            folder, _, inner = session.partition("/")
            kind, _, session = inner.partition(":")
        label = AGENTS.get(kind)
        same = [a for a in senders if a != address and a.partition(":")[0] == kind]
        session = session.replace("_", " ") or address
        if address in chosen:
            name = chosen[address]
        elif label is None:
            name = session
        elif not same and not address.startswith("remote:"):
            name = label
        else:
            name = f"{label} · {folder or session}"
            if name in names.values():  # two sessions in one folder
                name = f"{label} · {session}"
        names[address] = shorten(name, 48)
    return names


def agent_kind(address):
    """claude, codex, agy, vibe or ext, on this machine or another."""
    if address.startswith("remote:"):  # remote:<machine>/<address>
        address = address.partition("/")[2]
    return address.partition(":")[0]


def contact_id(address):
    return "angelia_" + hashlib.sha256(address.encode("utf-8")).hexdigest()[:12]


def for_game(msg, name="", icon=""):
    """A Diaulos message in the form angelia.luau expects, and its full choices."""
    text, choices = parse_message(msg["body"])
    if len(choices) > MAX_CHOICES:
        raise ValueError(f"The phone shows at most {MAX_CHOICES} choices, and your message has "
                         f"{len(choices)}. Ask again with fewer choices.")
    labels = [shorten(f"{i}) {c}", MAX_LABEL) for i, c in enumerate(choices, 1)]
    full = text
    if any(label.endswith("…") for label in labels):  # a cut choice is readable in the text
        full += "\n\n" + "\n".join(f"{i}) {c}" for i, c in enumerate(choices, 1))
        text += " " + " ".join(f"{i}) {c}" for i, c in enumerate(choices, 1))
    contact = {"id": contact_id(msg["from"]),
               "name": name or msg["from"], "subtitle": "Angelia", "icon": icon}
    return {"id": msg["id"], "contact": contact, "texts": split_texts(text) or ["…"],
            "full": shorten(full.strip(), MAX_FULL) or "…",
            "choices": labels, "open_reply": OPEN_REPLY, "urgent": bool(URGENT_RE.match(msg["body"]))}, choices


def to_lua(value):
    """A Python value as a Luau literal. Nothing in a message can leave its string."""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, str):
        out = []
        for byte in value.encode("utf-8"):
            plain = 32 <= byte < 127 and byte not in b'"\\'
            out.append(chr(byte) if plain else f"\\{byte:03d}")
        return '"' + "".join(out) + '"'
    if isinstance(value, (list, tuple)):
        return "{" + ",".join(to_lua(v) for v in value) + "}"
    if isinstance(value, dict):
        return "{" + ",".join(f"[{to_lua(str(k))}]={to_lua(v)}" for k, v in value.items()) + "}"
    raise TypeError(type(value).__name__)


SHIFT = 0x10


def key_reader():
    """A function that says what a key types on this PC, given its code and the ones held:
    (1, character), (-1, accent) for a dead key, or (0, "")."""
    user32 = ctypes.WinDLL("user32")
    user32.GetKeyboardLayout.restype = ctypes.c_void_p
    user32.ToUnicodeEx.argtypes = [ctypes.c_uint, ctypes.c_uint, ctypes.c_char_p, ctypes.c_wchar_p,
                                   ctypes.c_int, ctypes.c_uint, ctypes.c_void_p]
    layout = user32.GetKeyboardLayout(0)

    def read(code, held=(), flags=4):  # 4: leave the keyboard state of Windows alone
        state = bytearray(256)
        for key in held:
            state[key] = 0x80
        out = ctypes.create_unicode_buffer(8)
        count = user32.ToUnicodeEx(code, 0, bytes(state), out, 8, flags, layout)
        text = out.value[:1]
        return (count, text) if count in (1, -1) and text.isprintable() else (0, "")
    return read


def keyboard_layout():
    """What the digit and punctuation keys type on this PC: {key: [plain, shifted]}.

    The in-game keyboard only knows the US layout. Letters need nothing: Windows already
    names their keys after the layout.
    """
    if os.name != "nt":
        return {}
    codes = {str(d): 0x30 + d for d in range(10)}
    codes.update({",": 0xBC, "-": 0xBD, ".": 0xBE, "'": 0xDE})
    read = key_reader()
    return {key: [text if count == 1 else "" for count, text in (read(code), read(code, [SHIFT]))]
            for key, code in codes.items()}


# ---------------------------------------------------------------- the game

INBOX = """-- Written by the Angelia relay. Do not edit: this file gets replaced.
local inbox = %s
vise.exports.provide("angelia.inbox", function(seen)
    if seen ~= inbox.number then
        return inbox
    end
    return nil
end)
"""


class Game:
    """VISE's `scripts` folder, as the relay sees it."""

    def __init__(self, scripts, icons, keys=None, window=False):
        self.inbox = os.path.join(scripts, "angelia_inbox.luau")
        self.saved = os.path.join(scripts, ".data", "angelia.json")
        self.icons, self.keys, self.window = icons, keys or {}, window
        self.number = None
        self._stamp, self._state = None, {}

    def write(self, inbox):
        number = uuid.uuid4().hex[:12]
        # The game only loads .luau files: it never sees the temporary one.
        with open(self.inbox + ".tmp", "w", encoding="utf-8", newline="\n") as f:
            f.write(INBOX % to_lua({"number": number, "keys": self.keys, "window": self.window,
                                    "app_icon": self.icons["default"], **inbox}))
        os.replace(self.inbox + ".tmp", self.inbox)
        self.number = number

    def read(self):
        """What the mod published last, or {} when it has not written anything yet."""
        try:
            info = os.stat(self.saved)
            if (info.st_mtime_ns, info.st_size) != self._stamp:
                with open(self.saved, encoding="utf-8") as f:
                    saved = json.load(f)
                # VISE saves an empty storage as a list.
                self._state = saved.get("state") or {} if isinstance(saved, dict) else {}
                self._stamp = (info.st_mtime_ns, info.st_size)
        except (OSError, ValueError):
            pass  # VISE is replacing the file: the next round reads it
        return self._state

    def icon(self, address):
        return self.icons.get(agent_kind(address)) or self.icons["default"]


# ---------------------------------------------------------------- open reply

class ReplyWindow:
    """reply_window.py, in a program of its own."""

    def __init__(self, ask):
        self.program = subprocess.Popen(
            [sys.executable, os.path.join(os.path.dirname(os.path.abspath(__file__)), "reply_window.py")],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE)
        self.program.stdin.write(json.dumps(ask).encode("utf-8"))
        self.program.stdin.close()

    def text(self):
        """None while it is open, then what was typed: "" when the player gave up."""
        if self.program.poll() is None:
            return None
        try:
            return json.loads(self.program.stdout.read().decode("utf-8"))["text"]
        except (ValueError, KeyError):
            return ""  # it crashed, and its error is in the terminal

    def close(self):
        if self.program.poll() is None:
            self.program.terminate()


class PhoneKeys(ReplyWindow):
    """phone_keys.py, in a program of its own: the text shows on the phone."""

    def __init__(self, ask):
        self.program = subprocess.Popen(
            [sys.executable, os.path.join(os.path.dirname(os.path.abspath(__file__)), "phone_keys.py")],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE)
        self.program.stdin.write(json.dumps(ask).encode("utf-8") + b"\n")
        self.program.stdin.flush()

    def close(self):
        """Let it end by itself: it still has keys to release."""
        self.program.stdin.close()
        try:
            self.program.wait(2)
        except subprocess.TimeoutExpired:
            self.program.terminate()


def open_reply(ask):
    return PhoneKeys({"max": ask["max"], "folder": ask["folder"]}) if ask["phone"] else ReplyWindow(ask)


def can_open_windows():
    try:
        import tkinter  # noqa: F401
    except ImportError:
        return False
    return os.name == "nt"


# ---------------------------------------------------------------- Diaulos

class Diaulos:
    def __init__(self, bridge):
        self.bridge = bridge
        self.incoming = queue.Queue()
        self.watcher = None

    def listen(self):
        self.watcher = subprocess.Popen(
            [sys.executable, "-u", self.bridge, "watch", ADDRESS, "--json"],
            stdout=subprocess.PIPE, stdin=subprocess.DEVNULL, encoding="utf-8")
        threading.Thread(target=self._read, daemon=True).start()

    def _read(self):
        for line in self.watcher.stdout:
            try:
                self.incoming.put(json.loads(line))
            except ValueError:
                print("skipped a line from Diaulos that is not JSON", flush=True)

    def alive(self):
        return self.watcher is not None and self.watcher.poll() is None

    def send(self, to, body):
        """The id Diaulos gave the message, or "" when it did not take it."""
        done = subprocess.run([sys.executable, self.bridge, "send", to, "-", "--from", ADDRESS],
                              input=body, encoding="utf-8", capture_output=True, timeout=60)
        if done.returncode:
            print(f"reply to {to} not delivered: {done.stderr.strip()}", flush=True)
            return ""
        given = re.search(r"\bsent ([0-9a-f]{8,})\b", done.stdout)
        return given[1] if given else "unknown"

    def sessions(self, writers=()):
        """{address: (project folder, how it wakes)} of the sessions Diaulos can reach.

        Its list leaves some out, such as `codex exec` runs: the `writers` are looked up too.
        """
        found = self._list()
        if any(address not in found for address in writers):
            everything = self._list("--all")
            found.update({a: everything[a] for a in writers if a in everything})
        return found

    def _list(self, *options):
        done = subprocess.run([sys.executable, self.bridge, "list", *options], encoding="utf-8",
                              capture_output=True, timeout=60)
        # address  "title, for some"  folder  how it wakes
        rows = [line.split("  ") for line in done.stdout.splitlines()]
        return {row[0]: (re.split(r"[\\/]", row[-2].rstrip("\\/"))[-1], row[-1]) for row in rows if len(row) > 2}

    def stop(self):
        if self.alive():
            self.watcher.terminate()


def command_of(pid):
    """The command line of a process: "" when there is none to read, None when it cannot be known."""
    if os.name != "nt":
        try:
            with open(f"/proc/{pid}/cmdline", encoding="utf-8", errors="replace") as f:
                return f.read().replace("\0", " ")
        except FileNotFoundError:
            return "" if os.path.isdir("/proc/self") else None
        except OSError:
            return None
    try:
        done = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command",
             f"(Get-CimInstance Win32_Process -Filter 'ProcessId={pid}' -ErrorAction Stop).CommandLine"],
            stdin=subprocess.DEVNULL, capture_output=True, encoding="utf-8", errors="replace", timeout=30)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return None if done.returncode else done.stdout.strip()


def free_address(ask=input):
    """Take the address back from a relay that did not end well.

    A relay whose window is closed has no time to tell Diaulos, which keeps the number of its
    process. Windows gives that number to another program later, and Diaulos takes that program
    for the old relay. Only a process that watches this very address is ever closed, and only
    if the player agrees.
    """
    home = os.environ.get("AGENT_BRIDGE_HOME") or os.path.expanduser("~/.agent-bridge")
    path = os.path.join(home, "peers", ADDRESS.replace(":", "-") + ".json")
    try:
        with open(path, encoding="utf-8") as f:
            peer = json.load(f)
        pid = peer["pid"]
    except (OSError, ValueError, KeyError, TypeError):
        return
    if not isinstance(pid, int) or pid <= 0:
        return
    command = command_of(pid)
    if command is None:
        return
    if ADDRESS in command and "watch" in command:
        if not sys.stdin or not sys.stdin.isatty():
            return  # Diaulos says that it is taken
        print("Another relay is already running, maybe in another window.", flush=True)
        try:
            ask("Press Enter to close it and go on here, or close this window to keep it. ")
        except EOFError:
            return
        if command_of(pid) != command:
            return free_address(ask)  # it changed in the meantime
        os.kill(pid, signal.SIGTERM)  # its relay stops by itself
        print("other relay closed", flush=True)
    peer.update(pid=None, gone=True)
    with open(path + ".angelia.tmp", "w", encoding="utf-8") as f:
        json.dump(peer, f)
    os.replace(path + ".angelia.tmp", path)


WORK_SECONDS = 600  # a turn with nothing new for that long is over: its program was closed
MAX_DOING = 60  # letters of what an agent is doing, above its pet
PLAIN_TOOLS = {  # what the tools of Codex and Antigravity are called above a pet
    "run_command": "Run", "exec_command": "Run", "shell": "Run", "shell_command": "Run", "view_file": "Read",
    "replace_file_content": "Edit", "multi_replace_file_content": "Edit", "apply_patch": "Edit",
    "write_to_file": "Write", "list_dir": "List", "grep_search": "Search", "find_by_name": "Find",
}
FILE_ARGS = ("file_path", "notebook_path", "AbsolutePath", "TargetFile", "DirectoryPath", "SearchPath", "SearchDirectory")


def claude_folder():
    return glob.escape(os.path.expanduser(os.environ.get("CLAUDE_CONFIG_DIR", "~/.claude")))


def claude_sessions():
    """{name: what Claude Code keeps on it} of the sessions on this PC."""
    found = {}
    for path in glob.glob(os.path.join(claude_folder(), "sessions", "*.json")):
        try:
            with open(path, encoding="utf-8") as f:
                session = json.load(f)
            found[plain_name(session["name"])] = session
        except (OSError, ValueError, KeyError, TypeError):
            pass  # it has just closed, or has no name
    return found


def claude_numbers():
    """{name: session id} of the Claude Code sessions on this PC."""
    return {name: session.get("sessionId") for name, session in claude_sessions().items()}


def has_journal(number):
    """Whether something was ever said in that Claude Code session."""
    return bool(glob.glob(os.path.join(claude_folder(), "projects", "*", glob.escape(str(number)) + ".jsonl")))


def claude_status():
    """{name: "busy" or "idle"} of the Claude Code sessions on this PC."""
    return {name: "busy" if session.get("status") == "busy" else "idle" for name, session in claude_sessions().items()}


class ArchivedSessions:
    """The Claude Code sessions archived in VS Code. Archiving one only hides it there: its
    process goes on, so Diaulos still lists it."""

    def __init__(self, path=None):
        self.path = path or os.path.join(os.environ.get("APPDATA", ""), "Code", "User", "globalStorage", "state.vscdb")
        self.ids = {}  # name -> session id, also of the sessions that have closed since
        self._stamp, self._archived = None, []

    def __call__(self):
        """Their names, as claude_sessions() writes them."""
        self.ids.update({name: session.get("sessionId") for name, session in claude_sessions().items()})
        archived = self._read()
        return {name for name, number in self.ids.items() if number in archived}

    def _read(self):
        # Not a documented place: if it changes, no session is hidden.
        try:
            info = os.stat(self.path)
            if (info.st_mtime_ns, info.st_size) != self._stamp:
                uri = pathlib.Path(self.path).as_uri() + "?mode=ro"
                with contextlib.closing(sqlite3.connect(uri, uri=True, timeout=0)) as base:
                    row = base.execute("SELECT value FROM ItemTable WHERE key = 'Anthropic.claude-code'").fetchone()
                kept = json.loads(row[0]) if row else None
                archived = kept.get("hiddenSessionIds") if isinstance(kept, dict) else None
                self._archived = archived if isinstance(archived, list) else []
                self._stamp = (info.st_mtime_ns, info.st_size)
        except (OSError, ValueError, sqlite3.Error):
            pass  # no VS Code, or it is writing the file: keep what was read last
        return self._archived


def last_lines(path):
    """The last lines of a journal of JSON lines, the newest first."""
    with open(path, "rb") as f:
        f.seek(max(os.path.getsize(path) - 300_000, 0))
        for line in reversed(f.read().splitlines()):
            try:
                step = json.loads(line)
            except ValueError:
                continue  # cut, or being written
            if isinstance(step, dict):
                yield step


def codex_works(path):
    """Codex writes when each turn starts and ends."""
    for line in last_lines(path):
        event = line.get("payload")
        event = event.get("type") if line.get("type") == "event_msg" and isinstance(event, dict) else None
        if event in ("task_complete", "turn_aborted"):
            return False
        if event == "task_started":
            return True
    return True  # a long turn


def agy_works(path):
    """An answer that calls no tool ends the turn."""
    for step in last_lines(path):
        return step.get("type") != "PLANNER_RESPONSE" or bool(step.get("tool_calls"))
    return False


def journals():
    """{address: its journal} of the Codex and Antigravity conversations with a recent step."""
    codex = os.path.expanduser(os.environ.get("CODEX_HOME") or "~/.codex")
    found = {}
    for kind, path in (
            ("codex", os.path.join(glob.escape(codex), "sessions", "*", "*", "*", "rollout-*.jsonl")),
            ("agy", os.path.join(glob.escape(os.path.expanduser("~/.gemini")), "antigravity*", "brain", "*",
                                 ".system_generated", "logs", "transcript.jsonl"))):
        for journal in glob.glob(path):
            try:
                if time.time() - os.path.getmtime(journal) < WORK_SECONDS:
                    name = journal[:-len(".jsonl")][-12:] if kind == "codex" else journal.split(os.sep)[-4]
                    found[f"{kind}:{name}"] = journal
            except OSError:
                pass  # it has just gone
    return found


def journals_status():
    """{address: "busy" or "idle"} of the Codex and Antigravity conversations with a recent step."""
    found = {}
    for address, journal in journals().items():
        try:
            works = codex_works if address.startswith("codex:") else agy_works
            found[address] = "busy" if works(journal) else "idle"
        except OSError:
            pass
    return found


def agents_status():
    return {**claude_status(), **journals_status()}


def was_read(address, number):
    """Whether an agent of this PC has read the message with that id: it is in its journal then.
    Claude Code also writes there what still waits for the end of a step."""
    kind, _, name = address.partition(":")
    if kind == "claude":
        session = glob.escape(str(claude_sessions().get(plain_name(name), {}).get("sessionId")))
        paths = glob.glob(os.path.join(claude_folder(), "projects", "*", session + ".jsonl"))
    else:
        paths = [path for key, path in journals().items() if key == address]
    for path in paths:
        with open(path, "rb") as f:
            f.seek(max(os.path.getsize(path) - 4_000_000, 0))
            if any(number.encode() in line and b'"type":"queue-operation"' not in line for line in f):
                return True
    return False


def describe(tool, args):
    """A tool as it shows above a pet: "Edit · relay.py", "Bash · Run the tests".

    This goes on a screen that may be filmed: a file without its folder, or the description
    the agent gave. Never the command, the text searched or the address, which can hold a secret.
    """
    args = args if isinstance(args, dict) else {}
    name = PLAIN_TOOLS.get(tool) or tool.split("__")[-1]
    if "_" in name:
        name = name.replace("_", " ").strip().capitalize()
    path = next((str(args[key]) for key in FILE_ARGS if args.get(key)), "").strip(" \"'/\\")
    detail = re.split(r"[/\\]", path)[-1] or str(args.get("description") or args.get("toolSummary") or "").strip(" \"")
    return shorten(" ".join(f"{name} · {detail}".split()) if detail else name, MAX_DOING)


def claude_doing(session):
    """The last tool of this turn, or ""."""
    name = glob.escape(str(session.get("sessionId")))
    for path in glob.glob(os.path.join(claude_folder(), "projects", "*", name + ".jsonl")):
        for step in last_lines(path):
            message = step.get("message")
            if step.get("isSidechain") or step.get("isMeta") or not isinstance(message, dict):
                continue
            content = message.get("content")
            blocks = [b for b in content if isinstance(b, dict)] if isinstance(content, list) else []
            tools = [b for b in blocks if b.get("type") == "tool_use"]
            if step.get("type") == "assistant" and tools:
                return describe(str(tools[-1].get("name")), tools[-1].get("input"))
            if step.get("type") == "user" and not any(b.get("type") == "tool_result" for b in blocks):
                return ""  # what the turn answers
    return ""


def codex_doing(path):
    for line in last_lines(path):
        event = line.get("payload") if isinstance(line.get("payload"), dict) else {}
        if event.get("type") == "task_started":
            return ""
        if event.get("type") in ("function_call", "custom_tool_call"):
            tool, given = str(event.get("name")), str(event.get("arguments") or event.get("input") or "")
            inside = re.search(r"\btools\.(\w+)", given)  # "exec" runs a script that calls the tools
            patched = re.search(r"\*\*\* (?:Update|Add|Delete) File: (.+?)(?:\\n|\n|\"|$)", given)
            if patched:
                return describe("apply_patch", {"file_path": patched[1]})
            return describe(inside[1] if inside else tool, {})
    return ""


def agy_doing(path):
    for step in last_lines(path):
        calls = step.get("tool_calls")
        if isinstance(calls, list) and calls and isinstance(calls[-1], dict):
            return describe(str(calls[-1].get("name")), calls[-1].get("args"))
        if step.get("type") == "USER_INPUT":
            return ""
    return ""


def agents_doing(busy):
    """{name or address: what it is doing} of the agents at work named in `busy`."""
    found = {}
    sources = [(name, claude_doing, session) for name, session in claude_sessions().items()]
    sources += [(address, codex_doing if address.startswith("codex:") else agy_doing, journal)
                for address, journal in journals().items()]
    for key, doing, source in sources:
        if key in busy:
            try:
                found[key] = doing(source)
            except OSError:
                pass  # it has just gone
    return found


def plain_name(name):
    """A session's name as its Diaulos address may write it."""
    return re.sub(r"\W+", "_", name).strip("_").lower()


def in_background(work):
    threading.Thread(target=work, daemon=True).start()


# ---------------------------------------------------------------- relay

class Relay:
    """Keeps unfinished work on disk: Diaulos hands a message over only once."""

    def __init__(self, diaulos, game, path, names=None):
        self.diaulos, self.game, self.path = diaulos, game, path
        self.chosen, self.senders = names or {}, {}
        self.open_window = open_reply
        self.window = None  # (message id, request, its window)
        self.typed = {}  # message id, or "to:<contact id>" -> {request, text}, until the game has it
        self.sessions = {}  # what Diaulos listed last
        self.listed_sessions = self.sessions  # the one self.agents comes from
        self.agents = []  # what the app lists
        self.listed = None  # when the last list was asked for
        self.background, self.status, self.doing = in_background, agents_status, agents_doing
        self.archived = ArchivedSessions()
        self.followed = None  # when the work of the agents was last looked at
        self.told = set()  # the agents that know the player is busy
        self.numbers, self.has_journal, self.was_read = claude_numbers, has_journal, was_read
        self.seen = {}  # {address: (session id, project folder)} of the Claude sessions since the relay started
        self.retried = None  # when the held answers were last tried
        # "taken": the texts written from the app that are sent, until the game forgets them.
        # "writers": the last agents that wrote to the player.
        # "held": the answers kept for a Claude session that sleeps, with "since".
        # "receipts": {address: {"key", "id", "mark"}} of the last text sent to each agent.
        # "cleared": how many times the player started over, so that the game does too.
        self.state = {"messages": [], "replies": [], "held": [], "taken": [], "writers": [], "receipts": {},
                      "cleared": 0}
        if os.path.exists(path):
            with open(path, encoding="utf-8") as f:
                self.state.update(json.load(f))
        self.changed = True

    def clear(self):
        """Start over: no conversation left, here or in the game, and nothing waiting."""
        self.state = {"messages": [], "replies": [], "held": [], "taken": [], "writers": [], "receipts": {},
                      "cleared": self.state["cleared"] + 1}
        self.save()

    def save(self):
        self.state["writers"] = self.writers()
        with open(self.path + ".tmp", "w", encoding="utf-8") as f:
            json.dump(self.state, f, ensure_ascii=False, indent=1)
        os.replace(self.path + ".tmp", self.path)
        self.changed = True

    def inbox(self):
        messages = self.state["messages"][:MAX_INBOX]
        waiting = [m["from"] for m in messages]
        if any(address not in self.senders for address in waiting):
            # Forget the closed sessions: one that was renamed must not count twice.
            folders = {a: folder for a, (folder, _) in self.diaulos.sessions(waiting).items()}
            known = {a: f for a, f in self.senders.items() if a in folders or a in waiting}
            self.senders = {**known, **{a: folders.get(a, "") for a in waiting}}
        names = contact_names(self.senders, self.chosen)
        return {"messages": [for_game(m, names[m["from"]], self.game.icon(m["from"]))[0] for m in messages],
                "agents": [{k: agent[k] for k in ("contact", "status", "doing", "receipt")} for agent in self.agents],
                "typed": self.typed, "taken": self.state["taken"], "cleared": self.state["cleared"]}

    def look(self):
        """Keep the list of agents: often while the app is open, less for the pets on the screen."""
        state = self.game.read()
        is_open, pets = state.get("app") is True, state.get("pets") is True
        every = 5 if is_open else 20 if pets else 60
        if self.listed is None or time.monotonic() - self.listed > every:
            self.listed = time.monotonic()
            self.background(self.list_sessions)
        follows = is_open or pets
        if self.sessions is self.listed_sessions:
            if not follows or self.followed is not None and time.monotonic() - self.followed < FOLLOW_SECONDS:
                return
        self.followed = time.monotonic()
        self.listed_sessions = self.sessions
        # Our own address is no agent, and a paired machine is only reached through a session.
        reached = {a: s for a, s in self.sessions.items()
                   if a != ADDRESS and (not a.startswith("remote:") or "/" in a)}
        # The Claude app stops a session that has nothing to do, and Diaulos no longer lists it.
        # It comes back with the same address: the player can still write to it.
        reached.update(self.asleep(reached))
        archived = self.archived()
        reached = {a: s for a, s in reached.items()
                   if not (a.startswith("claude:") and plain_name(a.partition(":")[2]) in archived)}
        names = contact_names({a: folder for a, (folder, _) in reached.items()}, self.chosen)
        status = self.status() if reached else {}
        doing = self.doing([key for key, how in status.items() if how == "busy"]) if follows else {}
        self.look_for_reads()
        agents = []
        for address, (_, how) in reached.items():
            kind, _, session = address.partition(":")
            key = plain_name(session) if kind == "claude" else address
            known = status.get(key)
            agents.append({"address": address, "status": known or ("asleep" if "no process" in how else "idle"),
                           "doing": doing.get(key) or "", "receipt": self.receipt(address),
                           "contact": {"id": contact_id(address), "name": names[address], "subtitle": "Angelia",
                                       "icon": self.game.icon(address)}})
        # Each change makes VISE load the inbox again: follow the work of the agents only
        # when the player is looking.
        if agents != self.agents and (follows or self.who(agents) != self.who(self.agents)):
            self.agents = agents
            self.changed = True

    def look_for_reads(self):
        for address, receipt in self.state["receipts"].items():
            if receipt["mark"] == "Delivered":
                try:
                    if self.was_read(address, receipt["id"]):
                        receipt["mark"] = "Read"
                        self.save()
                except OSError:
                    pass  # the next look

    def receipt(self, address):
        """What the app shows under the last text of the player: {"key": its answer, "mark"}."""
        receipt = self.state["receipts"].get(address, {})
        return {"key": receipt.get("key", ""), "mark": receipt.get("mark", "")}

    def delivered(self, reply, number):
        self.state["receipts"].pop(reply["to"], None)
        self.state["receipts"][reply["to"]] = {"key": reply.get("key", ""), "id": number, "mark": "Delivered"}
        for old in list(self.state["receipts"])[:-MAX_WRITERS]:
            del self.state["receipts"][old]
        self.followed = None  # the player may be looking

    def asleep(self, reached):
        """The Claude sessions that have closed. VS Code opens some that are never used, and a
        session gets its name after its first message: neither is one that sleeps."""
        numbers = self.numbers()
        for address, (folder, _) in reached.items():
            number = numbers.get(plain_name(address.partition(":")[2])) if address.startswith("claude:") else None
            if number:
                self.seen.pop(address, None)  # the last name of a session comes last
                self.seen[address] = (number, folder)
        last = {number: address for address, (number, _) in self.seen.items()}
        return {address: (self.seen[address][1], "no process") for number, address in last.items()
                if address not in reached and self.has_journal(number)}

    @staticmethod
    def who(agents):
        return [agent["contact"] for agent in agents]

    def list_sessions(self):
        self.sessions = self.diaulos.sessions(self.writers())

    def writers(self):
        return list(dict.fromkeys(self.state["writers"] + [m["from"] for m in self.state["messages"]]))[-MAX_WRITERS:]

    def agent(self, key):
        """The agent a "to:<contact id>" key names, or None."""
        wanted = key.split(":")[1]
        return next((a for a in self.agents if a["contact"]["id"] == wanted), None)

    def ask(self):
        """Open the window of an open reply, and hand its text to the game."""
        # VISE saves an empty table as a list.
        asking = self.game.read().get("asking") or {}
        if self.window:
            number, request, window = self.window
            text = window.text()
            wanted = asking.get(number) == request
            if text is None and wanted:
                return
            window.close()
            self.window = None
            if wanted:
                self.typed[number] = {"request": request, "text": text}
                self.changed = True
            return
        for number in list(self.typed):
            if asking.get(number) != self.typed[number]["request"]:
                del self.typed[number]
                self.changed = True
        for number, request in asking.items():
            about = None if number in self.typed else self.about(number)
            if about:
                name, address, question = about
                icon = os.path.join(os.path.dirname(self.game.inbox), self.game.icon(address))
                scripts = os.path.dirname(os.path.abspath(self.game.inbox))
                self.window = number, int(request), self.open_window({
                    "folder": os.path.dirname(scripts),
                    "name": name, "question": question, "icon": icon, "max": OPEN_REPLY_MAX,
                    "phone": self.game.read().get("on_phone") == number})
                return

    def about(self, key):
        """(name, address, question) of what the player answers, or None."""
        if key.startswith(WRITE):
            agent = self.agent(key)
            return agent and (agent["contact"]["name"], agent["address"], "Write a message")
        for msg in self.state["messages"]:
            if msg["id"] == key:
                name = contact_names({msg["from"]: "", **self.senders}, self.chosen)[msg["from"]]
                return name, msg["from"], for_game(msg)[0]["texts"][-1]
        return None

    def receive(self):
        if self.game.read().get("player") != "busy":
            self.told.clear()
        while True:
            try:
                msg = self.diaulos.incoming.get_nowait()
            except queue.Empty:
                return
            try:
                for_game(msg)
            except ValueError as e:
                self.diaulos.send(msg["from"], str(e))
                continue
            print(f"message from {msg['from']}", flush=True)
            self.state["messages"].append({k: msg[k] for k in ("id", "from", "body")})
            if msg["from"] not in self.sessions:
                self.listed = None  # look at once: the app must show who writes
            self.save()
            self.tell_busy(msg)

    def tell_busy(self, msg):
        """Tell an agent, once, that the player will look later. Never what they are doing."""
        busy = self.game.read().get("player") == "busy"
        if busy and msg["from"] not in self.told and not URGENT_RE.match(msg["body"]):
            self.told.add(msg["from"])
            self.diaulos.send(msg["from"], BUSY)

    def collect(self):
        """Take out what the game is done with: a text shown, a question answered."""
        state = self.game.read()
        # VISE saves an empty table as a list.
        results, answers = state.get("results") or {}, state.get("answers") or {}
        for msg in list(self.state["messages"]):
            choices = for_game(msg)[1]
            answer = answers.get(msg["id"])
            head = f"Reply from the GTA 6 phone to your message {msg['id']}: "
            if isinstance(answer, str):
                body = head + answer
            elif answer is not None:
                body = head + f"{int(answer)}) {choices[int(answer) - 1]}"
            elif results.get(msg["id"]) == "refused":
                body = "The in-game phone refused your message."
            elif results.get(msg["id"]) == "ok" and not choices:
                body = None
            else:
                continue
            self.state["messages"].remove(msg)
            if body:
                self.state["replies"].append({"to": msg["from"], "message": msg["id"], "key": msg["id"], "body": body})
            self.save()

        self.collect_first(answers)

    def collect_first(self, answers):
        """Take the texts the player wrote first, from the app."""
        written = {key: text for key, text in answers.items() if key.startswith(WRITE)}
        taken = [key for key in self.state["taken"] if key in written]
        for key, text in written.items():
            agent = self.agent(key)
            if key not in taken and agent:
                taken.append(key)
                self.state["replies"].append({"to": agent["address"], "message": uuid.uuid4().hex[:12], "key": key,
                                              "body": f"Message from the GTA 6 phone: {text}"})
        if taken != self.state["taken"]:
            self.state["taken"] = taken
            self.save()

    def deliver(self):
        while self.state["replies"]:
            reply = self.state["replies"][0]
            sent = self.diaulos.send(reply["to"], reply["body"])
            self.state["replies"].pop(0)
            if sent:
                print(f"reply delivered to {reply['to']}", flush=True)
                self.delivered(reply, sent)
            elif reply["to"].startswith("claude:"):
                if all(held["to"] != reply["to"] for held in self.state["held"]):
                    self.say(reply, "I am asleep. Your message is kept, and I get it when I wake up.")
                self.state["held"].append({**reply, "since": time.time()})
            else:
                self.say(reply, "Your reply was not delivered: this session is closed.")
            self.save()
        self.deliver_held()

    def say(self, reply, text):
        """A text in the conversation of the agent that did not get `reply`."""
        self.state["messages"].append({"id": reply["message"] + "-failed", "from": reply["to"], "body": text})

    def deliver_held(self):
        """Try the kept answers again, in their order, until their session wakes up."""
        if not self.state["held"] or self.retried is not None and \
                time.monotonic() - self.retried < HOLD_RETRY_SECONDS:
            return
        self.retried = time.monotonic()
        asleep = set()
        for reply in list(self.state["held"]):
            if reply["to"] in asleep:
                continue
            sent = self.diaulos.send(reply["to"], reply["body"])
            if sent:
                print(f"kept reply delivered to {reply['to']}", flush=True)
                self.delivered(reply, sent)
            elif time.time() - reply["since"] < HOLD_SECONDS:
                asleep.add(reply["to"])
                continue
            else:
                self.say(reply, "Your message was not delivered: this session did not come back.")
            self.state["held"].remove(reply)
            self.save()

    def step(self):
        """One round. True when the game has read the latest inbox."""
        self.receive()
        self.look()
        self.collect()
        self.deliver()
        self.ask()
        if self.changed:
            self.game.write(self.inbox())
            self.changed = False
        return self.game.read().get("inbox") == self.game.number


# ---------------------------------------------------------------- setup

def find_diaulos(chosen):
    """The bridge.py of Diaulos's installer, or else of its Claude Code plugin."""
    installed = os.path.join(os.path.expanduser(os.environ.get("AGENT_BRIDGE_HOME", "~/.agent-bridge")), "bridge.py")
    if chosen or os.path.isfile(installed):
        found = [chosen or installed]
    else:
        claude = os.path.expanduser(os.environ.get("CLAUDE_CONFIG_DIR", "~/.claude"))
        found = glob.glob(os.path.join(claude, "plugins", "cache", "*", "diaulos", "*", "bridge", "bridge.py"))
    if not found or not os.path.isfile(found[0]):
        sys.exit("Diaulos not found. Install it (https://github.com/Dr1mS/Diaulos), "
                 "or give the path of its bridge.py with --diaulos.")
    return max(found, key=os.path.getmtime)


def has_vise(folder):
    return os.path.isfile(os.path.join(folder, "plugins", "vise-luau.asi"))


def find_game(chosen, memory):
    """The folder where VISE is installed: the one given, the last one given, or Tequila Launcher's.

    A folder the player gives is kept in the file `memory`, for the next starts.
    """
    given = chosen
    folder = chosen
    if not folder:
        try:
            with open(memory, encoding="utf-8-sig") as f:
                folder = f.read().strip()
        except OSError:
            pass
        if folder and not has_vise(folder):
            folder = None  # moved or removed since
    if not folder:
        settings = os.path.join(os.environ.get("APPDATA", ""), "app.tequila.launcher", "launcher-config.json")
        try:
            with open(settings, encoding="utf-8-sig") as f:
                folder = os.path.dirname(json.load(f)["paths"]["larpExe"])
        except (OSError, ValueError, KeyError, TypeError):
            if not sys.stdin or not sys.stdin.isatty():
                sys.exit("Game not found. Give the folder where VISE is installed: python relay.py \"C:/.../folder\"")
            print("Game not found. Drag the folder where VISE is installed into this window, then press Enter:",
                  flush=True)
            folder = given = input("> ").strip().strip('"')
    if not has_vise(folder):
        sys.exit(f"VISE is not installed in {folder}. Install it with the game closed: "
                 "https://github.com/letilav0/VISE#install-30-seconds")
    if given:
        folder = os.path.abspath(folder)
        with open(memory, "w", encoding="utf-8") as f:
            f.write(folder)
    return folder


def install_file(source, target):
    """Copy a file when it is missing or has changed. True if copied."""
    with open(source, "rb") as f:
        wanted = f.read()
    if os.path.isfile(target):
        with open(target, "rb") as f:
            if f.read() == wanted:
                return False
    with open(target + ".tmp", "wb") as f:
        f.write(wanted)
    os.replace(target + ".tmp", target)
    return True


def wait_for_app_closed(scripts, seconds=30):
    """The Angelia app may no longer open when the mod changes under it.

    Not for long: a game closed with the app open still says that it is open.
    """
    game, end = Game(scripts, {}), time.monotonic() + seconds
    if game.read().get("app") is True:
        print("new version of the mod: close the Angelia app on the phone", flush=True)
    while game.read().get("app") is True and time.monotonic() < end:
        time.sleep(0.25)


def install_mod(source, scripts):
    """Copy the mod into the game. Returns {kind of agent: icon file there}.

    VISE never reads a picture again: the name changes with the picture.
    """
    os.makedirs(scripts, exist_ok=True)
    icons = {}
    for picture in glob.glob(os.path.join(glob.escape(source), "icons", "*.png")):
        kind = os.path.splitext(os.path.basename(picture))[0]
        with open(picture, "rb") as f:
            icons[kind] = f"angelia_{kind}_{hashlib.sha256(f.read()).hexdigest()[:8]}.png"
        install_file(picture, os.path.join(scripts, icons[kind]))
    for old in glob.glob(os.path.join(glob.escape(scripts), "angelia*.png")):
        if os.path.basename(old) not in icons.values():
            os.remove(old)
    mod, installed = os.path.join(source, "angelia.luau"), os.path.join(scripts, "angelia.luau")
    if os.path.isfile(installed) and not filecmp.cmp(mod, installed, shallow=False):
        wait_for_app_closed(scripts)
    if install_file(mod, installed):
        print(f"mod copied to {scripts}", flush=True)
    return icons


def chosen_name(text):
    address, equals, name = text.rpartition("=")
    if not equals or not address or not name.strip():
        raise argparse.ArgumentTypeError("expected ADDRESS=NAME, such as claude:my_session=Boss")
    return address, name.strip()


def main():
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="replace")
    here = os.path.dirname(os.path.abspath(__file__))
    options = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    options.add_argument("folder", nargs="?",
                         help="where VISE is installed, kept for the next starts (default: Tequila Launcher's)")
    options.add_argument("--diaulos", help="the bridge.py of Diaulos (found by default)")
    options.add_argument("--state", default=os.path.join(here, "state.json"), help="where to keep unfinished work")
    options.add_argument("--name", action="append", default=[], type=chosen_name, metavar="ADDRESS=NAME",
                         help="the contact name of a session (can be repeated)")
    options.add_argument("--clear", action="store_true",
                         help="start with no conversation: forgets the texts of the agents, not the game's own")
    args = options.parse_args()

    memory = os.path.join(os.path.dirname(os.path.abspath(args.state)), "game-folder.txt")
    scripts = os.path.join(find_game(args.folder, memory), "scripts")
    diaulos = Diaulos(find_diaulos(args.diaulos))
    icons = install_mod(os.path.join(here, "..", "game"), scripts)
    relay = Relay(diaulos, Game(scripts, icons, keyboard_layout(), can_open_windows()), args.state, dict(args.name))
    if args.clear:
        relay.clear()
        print("conversations cleared", flush=True)
    free_address()
    diaulos.listen()
    print(f"Relay ready. Agents write to {ADDRESS}.", flush=True)
    linked, last = None, time.monotonic()
    try:
        while diaulos.alive():
            try:
                read = relay.step()
            except PermissionError:
                read = False  # VISE is reading the inbox: the next round writes it again
            if read:
                last = time.monotonic()
                if not linked:
                    print("game linked", flush=True)
                linked = True
            elif linked is not False and time.monotonic() - last > 10:
                print("waiting for the game: load a save", flush=True)
                linked = False
            time.sleep(0.25)
        sys.exit(f"Diaulos stopped. Another relay may already be watching {ADDRESS}.")
    except KeyboardInterrupt:
        pass
    finally:
        if relay.window:
            relay.window[2].close()
        diaulos.stop()


if __name__ == "__main__":
    main()
