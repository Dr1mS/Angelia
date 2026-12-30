"""Tests outside the game: python tests/test_angelia.py

The real angelia.luau runs in a Lua 5.4 library when the PC has one (the LUA54 variable, or
Wireshark's), with a fake phone instead of phone_comms and a fake keyboard instead of
ui_kit. A fake VISE reloads the relay's inbox and writes the mod's storage, in a folder of
its own. Diaulos is replaced by a list, except in the last test, which goes through the real
bridge.py with a folder of its own.
"""
import ctypes
import json
import os
import re
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "relay"))
import phone_keys  # noqa: E402
import relay  # noqa: E402

LUA = os.environ.get("LUA54", r"C:\Program Files\Wireshark\lua54.dll")
BRIDGE = os.path.expanduser("~/.agent-bridge/bridge.py")

FAKE_VISE = r"""
local provided = {}
store = store or {}
writes = 0
blocked = 0
keyboard = nil
down = {}
just = {}
home = { open = true, launched = false }
pictures = {}
hud = nil
drawn = {}
-- The phone's screen. As in the game, the number read back is always the game's own picture, never
-- the one shown, and every picture made gets the same number.
glass = { shown = 3, own = 3, live = {}, target = 0, hand = "phone" }
game = {} -- what the player is doing
queue = {} -- the phone's own presses, waiting for its screens
buffer = { create = function() return {} end, readu32 = function(b, at) return b[at] end,
    fromstring = function(text) return text end }
math.clamp = math.clamp or function(n, low, high) return math.max(low, math.min(high, n)) end
-- The phone's own copy of a conversation: past 16 texts, VISE shows them wrong.
function self_last(c) return #c.thread > 0 and c.thread[#c.thread].id or 0 end
function on_screen(c, text)
    table.insert(c.screen, text)
    assert(#c.screen <= 16, "conversation too long for the phone")
end
function by_native_id(id)
    for _, c in ipairs(phone.contacts) do
        if c.native_id == id then return c end
    end
end
natives = {
    ["UIEVENTS::EVENTS_UI_IS_PENDING"] = function() return #queue > 0 end,
    ["UIEVENTS::EVENTS_UI_PEEK_MESSAGE"] = function(channel, event) event[8] = queue[1] return true end,
    ["UIEVENTS::EVENTS_UI_POP_MESSAGE"] = function() table.remove(queue, 1) end,
    ["VISE::_SMS_CLEAR_THREAD"] = function(id)
        assert(id ~= 0, "0 clears the conversations of every mod")
        table.insert(phone.cleared, id)
        by_native_id(id).screen, by_native_id(id).labels = {}, nil
        return true
    end,
    ["VISE::_SMS_SEND"] = function(id, text, sent)
        on_screen(by_native_id(id), (sent == 1 and "me: " or "") .. string.gsub(text, "%z", ""))
    end,
    ["VISE::_SMS_SET_REPLIES"] = function(id, labels) by_native_id(id).labels = labels end,
    ["PLAYER::PLAYER_PED_ID"] = function() return "ped" end,
    ["VISE::_IS_MISSION_ACTIVE"] = function() return game.mission == true end,
    ["ANIMSCENE::_IS_CUTSCENE_PLAYING"] = function() return game.scene == true end,
    ["CAMERA::IS_CINEMATIC_IDLE_CAM_RENDERING"] = function() return game.idle == true end,
    ["PLAYER::GET_PLAYER_WANTED_LEVEL"] = function() return game.stars or 0 end,
    ["MOBILE::_GET_MOBILE_PHONE_MODEL_FOR_PED"] = function() return 99 end,
    ["ENTITY::_GET_ENTITY_ATTACHED_TO_PED_RIGHT_HAND"] = function() return glass.hand end,
    ["ENTITY::_GET_ENTITY_ATTACHED_TO_PED_LEFT_HAND"] = function() return nil end,
    ["ENTITY::GET_ENTITY_MODEL"] = function() return 99 end,
    ["GRAPHICS::_ALLOCATE_RENDER_TARGET"] = function(w, h)
        assert(not glass.live[8], "two pictures with one number")
        glass.live[8] = true
        return 8
    end,
    ["GRAPHICS::_DEALLOCATE_RENDER_TARGET"] = function(id)
        assert(glass.live[id] and glass.shown ~= id, "picture freed while shown")
        glass.live[id] = nil
    end,
    ["HUD::_GET_ENTITY_RENDER_TARGET_ID"] = function() return glass.own end,
    ["GRAPHICS::_UPDATE_RENDER_TARGET_ON_ENTITY"] = function(phone, index, id) glass.shown = id return 1 end,
    ["HUD::SET_TEXT_RENDER_ID"] = function(id) glass.target = id end,
}
picture = picture or { "0xABC" }
vise = { log = function() end,
    on_tick = function(f) tick = f end,
    on_unload = function(f) unload = f end,
    input = {
        is_down = function(key) return down[key] == true end,
        pad_is_down = function(button) return down["pad " .. button] == true end,
        just_pressed = function(key) return just[key] == true end,
        pad_just_pressed = function(button) return just["pad " .. button] == true end,
    },
    gameui = { picture_load = function(path)
        loaded = path
        pictures[path] = true
        return picture[1], picture[2]
    end, phone = {
        app_add = function(id, label, icon)
            home.tile = { id, label, icon }
            return home.closed and false or 7
        end,
        app_poll = function(id)
            local launched = home.launched
            home.launched = false
            return launched and id or 0
        end,
        app_dot = function(id, on) home.dot = on; return true end,
        is_open = function() return home.open end,
        app_remove = function(id) home.removed = id return true end,
        overlay_set = function(token, active) home.overlay = active; return true end,
    } },
    native = { handle_valid = function(handle) return handle == "ped" or handle == "phone" and home.open end,
        call = function(name, signature, group, action, related)
        if natives[name] then return natives[name](group, action, related) end
        assert(name == "PAD::DISABLE_CONTROL_ACTION" and signature == "i32,u32,b->" and related)
        blocked = blocked + 1
    end },
    storage = {
        get = function(key) return store[key] end,
        set = function(key, v) store[key] = v; writes = writes + 1; return true end,
    },
    exports = {
    has = function(name) return provided[name] ~= nil end,
    provide = function(name, f) provided[name] = f end,
    call = function(name, ...)
        if not provided[name] then error("no script provides '" .. name .. "'") end
        return provided[name](...)
    end } }
phone = { contacts = {}, banners = {}, cleared = {}, refuse = false }
UI = { ticks = 0, tick = function() UI.ticks = UI.ticks + 1 end, text = function(text) table.insert(drawn, text) end }
UI.hud = function(f) hud = f end
-- As much work as in the kit: VISE stops a script that does too much in one tick.
local function advance(code) return code end
local function work(text, passes)
    for _ = 1, 16 do advance(0) end -- the choice of a font
    local codes = {}
    for i = 1, #text do table.insert(codes, string.byte(text, i)) end
    for _ = 1, passes do
        for _, code in ipairs(codes) do advance(code) end
    end
end
UI.draw = { GAME = { max_per_frame = 360 }, state = { screen_w = 2560, screen_h = 1440 },
    set_screen = function(w, h) UI.draw.state.screen_w, UI.draw.state.screen_h = w, h end,
    width = function() return 1080 * UI.draw.state.screen_w / UI.draw.state.screen_h end,
    height = function() return 1080 end,
    image = function(...) sprites = sprites + 1 record("image", ...) end,
    rect = function(...) sprites = sprites + 1 record("rect", ...) end,
    count = function() return sprites end,
    measure = function(text, size) work(text, 1) return #text * size * 0.5 end,
    shape = function(...) sprites = sprites + 1 record("shape", ...) end,
    round_rect = function(...) sprites = sprites + 7 record("rect", ...) end,
    text = function(text, x, y, opts)
        work(text, 6)
        sprites = sprites + #string.gsub(text, "%s", "")
        table.insert(shown, text)
        record("text", text, x, y, opts)
    end }
UI.input = { held = function(action) return held == action end }
function UI.busy() return screen ~= nil end
function UI.keyboard(opts)
    keyboard = { value = "", max = opts.max, shift = false, opts = opts, rows = { {}, {}, {}, {}, {} } }
    function keyboard:open() self.opened = true; screen = self end
    function keyboard:draw(on_top)
        UI.text(#self.value .. " / " .. self.max); UI.text(self.value)
        if on_top then UI.hints({}) end
    end
    return keyboard
end
function UI.width() return UI.draw.width() end
function UI.height() return UI.draw.height() end
function UI.hints(list, right, top) hints = { #list, right or "game's place", top or "game's place" } end
function require(name)
    if name == "ui_kit" then return UI end
    assert(name == "phone_comms")
    return { contact = function(spec)
        if phone.refuse then return nil end
        if phone.contacts[spec.id] then
            phone.contacts[spec.id].spec = spec
            return phone.contacts[spec.id]
        end
        local c = { spec = spec, texts = {}, replies = {}, sent = {}, thread = {}, screen = {}, banners = 0 }
        local function log(from, text)
            local last = self_last(c)
            table.insert(c.thread, { id = last + 1, from = from, text = text })
            if #c.thread > 48 then table.remove(c.thread, 1) end
            on_screen(c, (from == "player" and "me: " or "") .. text)
        end
        function c:send_text(text, opts)
            assert(#text <= 240, "text too long")
            table.insert(self.texts, text)
            log("contact", text)
            assert(opts.silent)
            if opts.replies then
                assert(#opts.replies <= 8)
                for _, r in ipairs(opts.replies) do assert(#r.id <= 63 and #r.label <= 63) end
                self.replies = opts.replies
            end
            return true
        end
        function c:send_reply(text)
            local said = text
            for _, r in ipairs(self.replies) do
                if r.id == text then said, self.replies = r.label, {} break end
            end
            table.insert(self.sent, said)
            log("player", said)
            self.spec.on_reply(text, self, {})
            return true
        end
        c.native_id = 7000 + #phone.contacts
        function c:remove()
            phone.contacts[spec.id] = nil
            for i, other in ipairs(phone.contacts) do
                if other == self then table.remove(phone.contacts, i) break end
            end
            return true
        end
        function c:get_thread() return self.thread end
        function c:unread_count() return self.read and 0 or 1 end
        function c:notify(text, opts)
            assert(opts.style == "sms")
            self.banners = self.banners + 1
            table.insert(phone.banners, text)
            return true
        end
        phone.contacts[spec.id] = c
        table.insert(phone.contacts, c)
        return c
    end }
end
function pick(i, n)
    local c = phone.contacts[i]
    local r = c.replies[n]
    c.replies = {}
    c.spec.on_reply(r.id, c, {})
end
function record(...) table.insert(drawing, { ... }) end
function screen_texts()
    for frame = 1, 20 do -- a long message takes a few frames
        drawing, shown, sprites = {}, {}, 0
        hud(frame == 20 and 0.1 or 0)
    end
    assert(glass.target == 0 and UI.draw.state.screen_w == 2560, "the screen was not given back")
    return shown
end
function press(key)
    tick(0.3)
    just[key] = true
    tick(0.01)
    just = {}
end
function draw()
    drawn, drawing, sprites = {}, {}, 0
    keyboard:draw(true)
    return drawn
end
function json(v)
    if type(v) == "table" then
        local t = {}
        if #v > 0 or next(v) == nil then
            for _, x in ipairs(v) do t[#t + 1] = json(x) end
            return "[" .. table.concat(t, ",") .. "]"
        end
        for k, x in pairs(v) do t[#t + 1] = json(tostring(k)) .. ":" .. json(x) end
        return "{" .. table.concat(t, ",") .. "}"
    elseif type(v) == "string" then
        return '"' .. v:gsub('[%c"\\]', function(c) return string.format("\\u%04x", c:byte()) end) .. '"'
    end
    return tostring(v)
end
"""


# VISE counts the calls and the turns of the loops, and stops the script for good at 120000 in one
# tick. Lua 5.4 cannot count them: this counts the calls and the lines, which is more.
COUNT_STEPS = """
most_steps, steps_in = 0, ""
local function counted(name, f)
    return function(...)
        local steps = 0
        debug.sethook(function() steps = steps + 1 end, "cl")
        local ok, err = pcall(f, ...)
        debug.sethook()
        if steps > most_steps then most_steps, steps_in = steps, name end
        assert(ok, err)
    end
end
tick, hud = counted("tick", tick), counted("hud", hud)
"""


class Lua:
    def __init__(self):
        d = self.d = ctypes.CDLL(LUA)
        d.luaL_newstate.restype = ctypes.c_void_p
        d.lua_tolstring.restype = ctypes.c_void_p
        d.lua_tolstring.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.POINTER(ctypes.c_size_t)]
        d.luaL_openlibs.argtypes = [ctypes.c_void_p]
        d.lua_settop.argtypes = [ctypes.c_void_p, ctypes.c_int]
        d.luaL_loadbufferx.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_size_t, ctypes.c_char_p, ctypes.c_char_p]
        d.lua_pcallk.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_ssize_t, ctypes.c_void_p]
        self.L = d.luaL_newstate()
        d.luaL_openlibs(self.L)
        self.load()

    def load(self):
        """Like a start of the game: everything is forgotten, except the storage."""
        self.run(FAKE_VISE)
        with open(os.path.join(ROOT, "game", "angelia.luau"), encoding="utf-8") as f:
            self.run(f.read())

    def run(self, code):
        raw = code.encode("utf-8")
        failed = self.d.luaL_loadbufferx(self.L, raw, len(raw), b"=test", None) or \
            self.d.lua_pcallk(self.L, 0, 1, 0, 0, None)
        n = ctypes.c_size_t()
        p = self.d.lua_tolstring(self.L, -1, ctypes.byref(n))
        text = ctypes.string_at(p, n.value).decode("utf-8") if p else None
        self.d.lua_settop(self.L, 0)
        if failed:
            raise RuntimeError(text)
        return text

    def value(self, expression):
        return json.loads(self.run(f"return json({expression})"))


class FakeVise:
    """The scripts/ folder: reloads the inbox when it changes, writes .data/angelia.json."""

    def __init__(self, folder):
        self.scripts = os.path.join(folder, "scripts")
        os.makedirs(os.path.join(self.scripts, ".data"))
        os.makedirs(os.path.join(folder, "plugins"))
        open(os.path.join(folder, "plugins", "vise-luau.asi"), "w").close()
        self.lua, self.inbox = Lua(), None

    def restart(self):
        self.lua.load()
        self.inbox = None

    def tick(self):
        try:
            with open(os.path.join(self.scripts, "angelia_inbox.luau"), encoding="utf-8") as f:
                code = f.read()
        except OSError:
            code = None
        if code and code != self.inbox:
            self.lua.run(code)
            self.inbox = code
        self.lua.run("tick(0.6)")
        path = os.path.join(self.scripts, ".data", "angelia.json")
        with open(path + ".tmp", "w", encoding="utf-8") as f:
            f.write(self.lua.run("return json(store)"))
        os.replace(path + ".tmp", path)


class PhoneKeysTest(unittest.TestCase):
    def writer(self, most=200):
        # A French keyboard: 2 is "é", and ^ waits for its letter.
        def translate(code, scan, held, caps):
            if code == 0xDD:
                self.accent = True
                return ""
            if code == 0x45 and self.accent:
                self.accent = False
                return "ê"
            if code == 0x45 and 0xA5 in held:
                return "€"
            char = {0x32: "é", 0x09: "\t"}.get(code, chr(code).lower())
            return char.upper() if caps or 0xA0 in held else char
        self.accent = False
        return phone_keys.Writer(translate, most)

    def test_what_the_keys_type(self):
        writer = self.writer()

        def tap(*codes, held=()):
            for code in held:
                writer.key(code, 0, True)
            shown = b"".join(writer.key(code, 0, True) + writer.key(code, 0, False) for code in codes)
            for code in held:
                writer.key(code, 0, False)
            return shown.decode("utf-8")
        self.assertEqual(tap(0x0D), "")  # nothing to send
        self.assertEqual(tap(0x56, 0x32, 0xDD, 0x45, 0x09), "véê")
        self.assertEqual(tap(0x41, held=[0xA0]) + tap(0x45, held=[0xA2, 0xA5]) + tap(0x14, 0x42, 0x14, 0x42), "A€Bb")
        self.assertEqual(writer.text, "véêA€Bb")
        self.assertEqual(tap(0x08, 0x08, 0x0D), "\b\b\r")
        self.assertEqual(writer.text, "véêA€")
        self.assertEqual(tap(0x1B), "\x1b")
        self.assertEqual(self.writer().key(0x08, 0, True), b"\x1b")  # nothing to erase: given up
        writer = self.writer(3)
        self.assertEqual(tap(0x32, 0x32, 0x41, 0x41), "éa")  # full
        self.assertEqual(writer.text, "éa")

    def test_only_the_game_loses_the_keyboard(self):
        with tempfile.TemporaryDirectory() as folder:
            self.assertTrue(phone_keys.is_inside(os.path.join(folder, "native", "tequila.exe"), folder))
            self.assertTrue(phone_keys.is_inside(os.path.join(folder, "vodka.exe"), folder + os.sep))
            self.assertFalse(phone_keys.is_inside(folder + "2" + os.sep + "browser.exe", folder))
        if os.name == "nt":
            _, kernel32 = phone_keys.windows()
            home = os.path.dirname(getattr(sys, "_base_executable", sys.executable))
            self.assertTrue(phone_keys.runs_from(kernel32, os.getpid(), home))
            self.assertFalse(phone_keys.runs_from(kernel32, os.getpid(), os.path.join(home, "nowhere")))

    def test_which_keys_are_taken(self):
        taken = phone_keys.Taken({0x0D})
        self.assertFalse(taken(0x0D, True, True))  # the Enter that opened it repeats, then goes up
        self.assertFalse(taken(0x0D, False, True))
        self.assertTrue(taken(0x0D, True, True) and taken(0x0D, True, True) and taken(0x0D, False, True))
        self.assertFalse(taken(0x79, True, True))  # F10
        self.assertFalse(taken(0xA4, True, True) or taken(0x09, True, True))  # Alt+Tab
        self.assertFalse(taken(0x56, True, False))  # another window
        self.assertFalse(taken(0x56, False, True) or taken(0x09, False, True) or taken(0xA4, False, True))
        self.assertTrue(taken(0x56, True, True))
        self.assertTrue(taken(0x56, False, False))  # its release too, wherever it happens


class FakeDiaulos:
    def __init__(self):
        self.incoming, self.sent, self.closed = relay.queue.Queue(), [], False
        self.hidden = {"codex:330632d37698": ("demo", "Codex: wakes on message")}  # only listed with --all
        self.live = {"claude:code-dd": ("Mnemos", "wakes on message"), "claude:other_one": ("Paros", "wakes on message")}

    def sessions(self, writers=()):
        return {**self.live, **{a: s for a, s in self.hidden.items() if a in writers}}

    def send(self, to, body):
        if self.closed:
            return False
        self.sent.append((to, body))
        return f"id{len(self.sent)}"


class FakeWindow:
    def __init__(self, ask):
        self.ask, self.reply, self.closed = ask, None, False

    def text(self):
        return self.reply

    def close(self):
        self.closed = True


QUESTION = "The menu is done. How do I go on?\n1) The tests\n2) The docs\n3) Stop here"
AZERTY = {"2": ["é", "2"], ",": [",", "?"], "'": ["", ""]}


def msg(i, body=QUESTION, sender="claude:code-dd"):
    return {"id": i, "from": sender, "to": "ext:gta", "ts": "t", "body": body}


class Text(unittest.TestCase):
    def test_choices_at_the_end(self):
        text, choices = relay.parse_message(QUESTION)
        self.assertEqual(text, "The menu is done. How do I go on?")
        self.assertEqual(choices, ["The tests", "The docs", "Stop here"])

    def test_list_that_is_not_a_question(self):
        self.assertEqual(relay.parse_message("Done:\n1. the menu\n2. the tests")[1], [])
        self.assertEqual(relay.parse_message("All good?\n2) a\n3) b")[1], [])

    def test_short_texts_and_whole_characters(self):
        for text in ("é" * 5000, "word " * 2000, "🙂" * 300):
            parts = relay.split_texts(text)
            self.assertLessEqual(len(parts), relay.MAX_PARTS)
            self.assertTrue(all(len(p.encode()) <= 240 for p in parts))

    def test_contact_names(self):
        a, b, c = "claude:Find_a_GTA_mod", "claude:Fix_it", "codex:abc"
        self.assertEqual(relay.contact_names({a: "Code", c: "Code"}, {}), {a: "Claude", c: "Codex"})
        self.assertEqual(relay.contact_names({a: "Code", b: "Paros"}, {}), {a: "Claude · Code", b: "Claude · Paros"})
        self.assertEqual(relay.contact_names({a: "Code", b: "Code"}, {}), {a: "Claude · Code", b: "Claude · Fix it"})
        self.assertEqual(relay.contact_names({a: "Code", b: ""}, {a: "Boss"}), {a: "Boss", b: "Claude · Fix it"})
        self.assertEqual(relay.contact_names({"ext:Night_build": "x"}, {}), {"ext:Night_build": "Night build"})
        self.assertEqual(relay.contact_names({"remote:laptop/claude:x": ""}, {}),
                         {"remote:laptop/claude:x": "Claude · laptop"})

    def test_kind_of_agent(self):
        for address, kind in {"claude:a": "claude", "codex:abc": "codex", "remote:pc/vibe:abc": "vibe"}.items():
            self.assertEqual(relay.agent_kind(address), kind)

    def test_folders_listed_by_diaulos(self):
        out = ('claude:a_b  C:\\Users\\me\\Code\\Paros  Claude Code inbox: wakes on message\n'
               'codex:9da5ac22b4e6  "Fix the login"  /home/me/web/  Codex: wakes on message\n')
        with mock.patch.object(relay.subprocess, "run", return_value=mock.Mock(stdout=out)):
            self.assertEqual(relay.Diaulos("bridge.py").sessions(), {
                "claude:a_b": ("Paros", "Claude Code inbox: wakes on message"),
                "codex:9da5ac22b4e6": ("web", "Codex: wakes on message")})

    def test_writers_diaulos_leaves_out(self):
        answers = {("list",): "claude:a_b  C:\\Code\\Paros  wakes on message\n",
                   ("list", "--all"): "codex:1  /home/me/web  Codex: wakes on message\ncodex:2  /old  Codex: wakes on message\n"}
        run = lambda command, **_: mock.Mock(stdout=answers[tuple(command[2:])])
        with mock.patch.object(relay.subprocess, "run", side_effect=run):
            d = relay.Diaulos("bridge.py")
            self.assertEqual(list(d.sessions()), ["claude:a_b"])
            self.assertEqual(list(d.sessions(["codex:1", "claude:closed"])), ["claude:a_b", "codex:1"])

    def test_chosen_name(self):
        self.assertEqual(relay.chosen_name("claude:a=b=Boss"), ("claude:a=b", "Boss"))
        with self.assertRaises(relay.argparse.ArgumentTypeError):
            relay.chosen_name("Boss")

    def test_long_choice_readable_in_full(self):
        long = "Rewrite the whole save module before touching anything else in the game"
        text, choices = relay.for_game(msg("a", f"What now?\n1) {long}\n2) Nothing"))
        self.assertLessEqual(len(text["choices"][0].encode()), 63)
        self.assertIn(long, " ".join(text["texts"]))
        self.assertEqual(choices[0], long)


class Setup(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.d = folder.name

    def file(self, *path, text=""):
        path = os.path.join(self.d, *path)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)
        return path

    def game(self, name):
        """A folder with VISE in it."""
        return os.path.dirname(os.path.dirname(self.file(name, "plugins", "vise-luau.asi")))

    def find(self, chosen=None, typed=None):
        """find_game with its memory in the test's folder. `typed`: what the player answers."""
        console = mock.Mock(**{"isatty.return_value": typed is not None})
        with mock.patch.dict(os.environ, APPDATA=self.d), mock.patch.object(sys, "stdin", console), \
                mock.patch("builtins.input", side_effect=[typed]), mock.patch("builtins.print"):
            return relay.find_game(chosen, os.path.join(self.d, "memory.txt"))

    def test_game_found_through_the_launcher(self):
        game = self.game("game")
        self.file("app.tequila.launcher", "launcher-config.json",
                  text=json.dumps({"paths": {"larpExe": os.path.join(game, "tequila.exe")}}))
        self.assertEqual(self.find(), game)
        self.assertFalse(os.path.exists(os.path.join(self.d, "memory.txt")))

    def test_game_or_vise_missing(self):
        with self.assertRaisesRegex(SystemExit, "Game not found"):
            self.find()
        with self.assertRaisesRegex(SystemExit, "VISE is not installed"):
            self.find(self.d)
        with self.assertRaisesRegex(SystemExit, "VISE is not installed"):
            self.find(typed="")
        self.assertFalse(os.path.exists(os.path.join(self.d, "memory.txt")))

    def test_game_folder_given_once(self):
        first, second = self.game("Mon jeu é"), self.game("other")
        self.assertEqual(self.find(first), first)
        self.assertEqual(self.find(), first)
        self.assertEqual(self.find(second), second)
        self.assertEqual(self.find(), second)
        # Gone since: ask again. A folder dropped on a console comes between quotes.
        os.remove(os.path.join(second, "plugins", "vise-luau.asi"))
        self.assertEqual(self.find(typed=f'"{first}" '), first)
        self.assertEqual(self.find(), first)

    def test_address_left_by_an_old_relay(self):
        def peer(pid):
            return self.file("bridge", "peers", "ext-gta.json", text=json.dumps({"address": "ext:gta", "pid": pid}))

        def left(path):
            with open(path, encoding="utf-8") as f:
                return json.load(f)["pid"]
        sleep = [sys.executable, "-c", "import time; time.sleep(60)"]
        other = subprocess.Popen(sleep)
        old = subprocess.Popen(sleep + ["watch", "ext:gta"])
        self.addCleanup(lambda: [(p.kill(), p.wait()) for p in (other, old)])
        asked = []
        with mock.patch.dict(os.environ, {"AGENT_BRIDGE_HOME": os.path.join(self.d, "bridge")}), \
                mock.patch("builtins.print"), mock.patch.object(relay.sys, "stdin") as stdin:
            relay.free_address(asked.append)  # Diaulos never used
            # Its number went to another program, which is not touched.
            path = peer(other.pid)
            relay.free_address(asked.append)
            self.assertEqual((left(path), other.poll(), asked), (None, None, []))
            # What cannot be known is left alone, and so is a relay when nobody can answer.
            peer(other.pid)
            with mock.patch.object(relay, "command_of", return_value=None):
                relay.free_address(asked.append)
            self.assertEqual(left(path), other.pid)
            peer(old.pid)
            stdin.isatty.return_value = False
            relay.free_address(asked.append)
            self.assertEqual((left(path), old.poll(), asked), (old.pid, None, []))
            # A real one is closed once the player agrees.
            stdin.isatty.return_value = True
            relay.free_address(asked.append)
            self.assertEqual((left(path), len(asked)), (None, 1))
            old.wait(10)
            # Nothing has that number any more.
            peer(old.pid)
            relay.free_address(asked.append)
            self.assertEqual((left(path), len(asked)), (None, 1))

    def test_diaulos_installed_or_as_a_plugin(self):
        env = {"AGENT_BRIDGE_HOME": os.path.join(self.d, "bridge"), "CLAUDE_CONFIG_DIR": os.path.join(self.d, "claude")}
        with mock.patch.dict(os.environ, env):
            with self.assertRaisesRegex(SystemExit, "Diaulos not found"):
                relay.find_diaulos(None)
            plugin = self.file("claude", "plugins", "cache", "x", "diaulos", "0.6.0", "bridge", "bridge.py")
            self.assertEqual(relay.find_diaulos(None), plugin)
            installed = self.file("bridge", "bridge.py")
            self.assertEqual(relay.find_diaulos(None), installed)

    def test_mod_copied_and_icon_named_after_its_content(self):
        scripts = os.path.join(self.d, "scripts")
        mod = os.path.dirname(self.file("game", "angelia.luau", text="a"))
        self.file("game", "icons", "claude.png", text="icon")
        self.file("game", "icons", "default.png", text="other")
        first = relay.install_mod(mod, scripts)
        self.assertEqual(relay.install_mod(mod, scripts), first)
        self.file("game", "icons", "claude.png", text="new icon")
        second = relay.install_mod(mod, scripts)
        self.assertNotEqual(first["claude"], second["claude"])
        self.assertEqual(first["default"], second["default"])
        self.assertEqual(sorted(os.listdir(scripts)), sorted(["angelia.luau", *second.values()]))
        self.file("game", "angelia.luau", text="b")
        relay.install_mod(mod, scripts)
        with open(os.path.join(scripts, "angelia.luau"), encoding="utf-8") as f:
            self.assertEqual(f.read(), "b")

    def test_mod_not_changed_while_its_app_is_open(self):
        scripts = os.path.join(self.d, "scripts")
        mod = os.path.dirname(self.file("game", "angelia.luau", text="a"))
        relay.install_mod(mod, scripts)
        self.file("scripts", ".data", "angelia.json", text='{"state": {"app": true}}')
        self.file("game", "angelia.luau", text="b")

        def closes(_):
            with open(os.path.join(scripts, "angelia.luau"), encoding="utf-8") as f:
                self.assertEqual(f.read(), "a")
            self.file("scripts", ".data", "angelia.json", text='{"state": {"app": false}}')
        with mock.patch.object(relay.time, "sleep", side_effect=closes) as sleep:
            relay.install_mod(mod, scripts)
        self.assertEqual(sleep.call_count, 1)
        with open(os.path.join(scripts, "angelia.luau"), encoding="utf-8") as f:
            self.assertEqual(f.read(), "b")


@unittest.skipUnless(os.path.isfile(LUA), "no Lua 5.4 library")
class Journals(unittest.TestCase):
    """What Codex and Antigravity write of their turns."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.home = folder.name
        old = dict(os.environ)
        self.addCleanup(lambda: (os.environ.clear(), os.environ.update(old)))
        os.environ.update(HOME=self.home, USERPROFILE=self.home)
        os.environ.pop("CODEX_HOME", None)

    def journal(self, *path, lines=(), end="\n", age=0):
        path = os.path.join(self.home, *path)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            f.write("\n".join(json.dumps(line) for line in lines) + end)
        os.utime(path, (time.time() - age,) * 2)

    def codex(self, *events, **options):
        self.journal(".codex", "sessions", "2026", "12", "27", "rollout-2026-12-27T17-46-50-01a2-4a0e-330632d37698.jsonl",
                     lines=[{"type": "event_msg", "payload": {"type": event}} for event in events]
                     + [{"type": "world_state"}], **options)
        return relay.journals_status().get("codex:330632d37698")

    def agy(self, *steps, **options):
        self.journal(".gemini", "antigravity-cli", "brain", "6a402a15-b865", ".system_generated", "logs", "transcript.jsonl",
                     lines=[{"type": kind, "tool_calls": calls} for kind, calls in steps], **options)
        return relay.journals_status().get("agy:6a402a15-b865")

    def test_codex(self):
        self.assertEqual(relay.journals_status(), {})
        self.assertEqual(self.codex("task_complete", "task_started", "token_count"), "busy")
        self.assertEqual(self.codex("task_started", "task_complete"), "idle")
        self.assertEqual(self.codex("task_started", "turn_aborted"), "idle")
        self.assertEqual(self.codex("task_started", end='\n{"type": "event_m'), "busy")  # a line being written
        self.assertIsNone(self.codex("task_started", age=3600))  # closed in the middle of a turn

    def test_antigravity(self):
        answer, call = ("PLANNER_RESPONSE", []), ("PLANNER_RESPONSE", [{"name": "run_command"}])
        self.assertEqual(self.agy(answer, ("USER_INPUT", [])), "busy")
        self.assertEqual(self.agy(("USER_INPUT", []), call), "busy")
        self.assertEqual(self.agy(call, ("GENERIC", [])), "busy")
        self.assertEqual(self.agy(call, ("GENERIC", []), answer), "idle")
        self.assertIsNone(self.agy(call, age=3600))

    def test_what_a_tool_shows(self):
        for tool, args, shown in (
                ("Edit", {"file_path": r"C:\Users\me\secret-client\relay.py"}, "Edit · relay.py"),
                ("Bash", {"command": "curl -H 'token: abc'", "description": "Run the tests"}, "Bash · Run the tests"),
                ("Bash", {"command": "curl -H 'token: abc'"}, "Bash"),
                ("Grep", {"pattern": "password"}, "Grep"),
                ("mcp__docs__read_page", {"url": "https://example.com/?key=1"}, "Read page"),
                ("run_command", {"CommandLine": "x --key abc", "toolSummary": '"Build the game"'}, "Run · Build the game"),
                ("view_file", {"AbsolutePath": '"/home/me/pet.gd"', "toolSummary": "x"}, "Read · pet.gd"),
                ("Read", None, "Read")):
            self.assertEqual(relay.describe(tool, args), shown)
        self.assertLessEqual(len(relay.describe("Bash", {"description": "é" * 90}).encode()), relay.MAX_DOING)

    def test_what_claude_does(self):
        os.environ["CLAUDE_CONFIG_DIR"] = os.path.join(self.home, ".claude")
        edit = {"type": "assistant", "message": {"content": [{"type": "tool_use", "name": "Edit", "input": {"file_path": "/a/b.py"}}]}}
        result = {"type": "user", "message": {"content": [{"type": "tool_result", "content": "ok"}]}}
        prompt = {"type": "user", "message": {"content": "Go on"}}
        helper = {**edit, "isSidechain": True}
        self.journal(".claude", "sessions", "1.json", lines=[{"name": "My session", "sessionId": "s1", "status": "busy"}])

        def doing(*lines):
            self.journal(".claude", "projects", "p", "s1.jsonl", lines=lines)
            return relay.agents_doing(["my_session"])["my_session"]
        self.assertEqual(relay.claude_status(), {"my_session": "busy"})
        self.assertEqual(doing(prompt, edit, result, {"type": "mode"}), "Edit · b.py")
        self.assertEqual(doing(prompt, edit, result, prompt), "")
        self.assertEqual(doing(prompt, helper), "")
        self.assertEqual(relay.agents_doing([]), {})

    def test_archived_in_vscode(self):
        os.environ["CLAUDE_CONFIG_DIR"] = os.path.join(self.home, ".claude")
        os.environ["APPDATA"] = self.home
        archived = relay.ArchivedSessions()
        for number, name in (("s1", "My session"), ("s2", "Other")):
            self.journal(".claude", "sessions", number + ".json", lines=[{"name": name, "sessionId": number}])
        self.assertEqual(archived(), set())  # no VS Code on this PC
        path = os.path.join(self.home, "Code", "User", "globalStorage", "state.vscdb")
        os.makedirs(os.path.dirname(path))
        ages = iter(range(100, 0, -1))

        def archive(value):
            base = sqlite3.connect(path)
            with base:
                base.execute("CREATE TABLE IF NOT EXISTS ItemTable (key TEXT UNIQUE ON CONFLICT REPLACE, value BLOB)")
                base.execute("INSERT INTO ItemTable VALUES ('Anthropic.claude-code', ?)", (value,))
            base.close()
            os.utime(path, (time.time() - next(ages),) * 2)
            return archived()
        self.assertEqual(archive(json.dumps({"hiddenSessionIds": ["s1", "s9"]})), {"my_session"})
        os.remove(os.path.join(self.home, ".claude", "sessions", "s1.json"))
        self.assertEqual(archived(), {"my_session"})  # closed, and still archived
        self.assertEqual(archive(json.dumps({"hiddenSessionIds": ["s2"]})), {"other"})
        for unknown in ("{}", "[]", '{"hiddenSessionIds": 3}'):
            self.assertEqual(archive(unknown), set())
        archive(json.dumps({"hiddenSessionIds": ["s2"]}))
        self.assertEqual(archive("cut"), {"other"})  # being written: what was read last

    def test_sessions_with_something_said(self):
        os.environ["CLAUDE_CONFIG_DIR"] = os.path.join(self.home, ".claude")
        self.journal(".claude", "sessions", "1.json", lines=[{"name": "My session", "sessionId": "s1"}])
        self.assertEqual(relay.claude_numbers(), {"my_session": "s1"})
        self.assertFalse(relay.has_journal("s1"))
        self.journal(".claude", "projects", "C--demo", "s1.jsonl", lines=[{"type": "user"}])
        self.assertTrue(relay.has_journal("s1"))

    def test_was_read(self):
        os.environ["CLAUDE_CONFIG_DIR"] = os.path.join(self.home, ".claude")
        self.journal(".claude", "sessions", "1.json", lines=[{"name": "My session", "sessionId": "s1"}])
        path = (".claude", "projects", "C--demo", "s1.jsonl")
        self.assertFalse(relay.was_read("claude:My_session", "abc123"))
        waits = '{"type":"queue-operation","content":"abc123"}'
        os.makedirs(os.path.join(self.home, *path[:-1]))
        with open(os.path.join(self.home, *path), "w", encoding="utf-8") as f:
            f.write(waits + "\n")
        self.assertFalse(relay.was_read("claude:My_session", "abc123"))  # it still waits
        with open(os.path.join(self.home, *path), "a", encoding="utf-8") as f:
            f.write('{"type":"user","message":"abc123"}\n')
        self.assertTrue(relay.was_read("claude:My_session", "abc123"))
        self.assertFalse(relay.was_read("claude:other", "abc123"))
        self.assertFalse(relay.was_read("remote:pc/claude:My_session", "abc123"))

    def test_what_codex_and_antigravity_do(self):
        def codex(name, given):
            self.journal(".codex", "sessions", "2026", "12", "27", "rollout-x-330632d37698.jsonl", lines=[
                {"type": "event_msg", "payload": {"type": "task_started"}},
                {"type": "response_item", "payload": {"type": "custom_tool_call", "name": name, "input": given}}])
            return relay.agents_doing(["codex:330632d37698"])["codex:330632d37698"]
        self.assertEqual(codex("exec", "const r = await tools.exec_command({cmd: 'secret'})"), "Run")
        self.assertEqual(codex("apply_patch", "*** Begin Patch\n*** Update File: src/app.py\n@@"), "Edit · app.py")
        self.agy(("USER_INPUT", []), ("PLANNER_RESPONSE", [{"name": "view_file", "args": {"AbsolutePath": "/a/pet.gd"}}]))
        self.assertEqual(relay.agents_doing(["agy:6a402a15-b865"]), {"agy:6a402a15-b865": "Read · pet.gd"})


class RoundTrip(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = folder.name
        self.vise = FakeVise(self.folder)
        self.lua = self.vise.lua
        self.doing, self.archived, self.read = {}, set(), set()
        self.numbers, self.unused = {"code_dd": "s1", "other_one": "s2"}, set()
        self.addCleanup(setattr, relay, "FOLLOW_SECONDS", relay.FOLLOW_SECONDS)
        relay.FOLLOW_SECONDS = 0
        self.d, self.icons = FakeDiaulos(), {"claude": "claude_1.png", "default": "default_1.png"}
        self.r = self.relay()

    def relay(self):
        r = relay.Relay(self.d, relay.Game(self.vise.scripts, self.icons, AZERTY), os.path.join(self.folder, "state.json"))
        r.background, r.status = (lambda work: work()), lambda: {"code_dd": "busy"}
        r.doing, r.archived = lambda busy: self.doing, lambda: self.archived
        r.numbers, r.has_journal = lambda: self.numbers, lambda number: number not in self.unused
        r.was_read = lambda address, number: number in self.read
        return r

    def rounds(self, n=3):
        for _ in range(n):
            self.r.step()
            self.vise.tick()
        return self.r.step()

    def texts(self, i=1):
        return self.lua.value(f"phone.contacts[{i}].texts")

    def press(self, key, shift=False):
        """A key of a real keyboard, the way the kit hands it over."""
        self.lua.run(f'down = {{ [{relay.to_lua(key)}] = true, SHIFT = {relay.to_lua(shift)} }}\n'
                     f'keyboard.shift = {relay.to_lua(shift)}\n'
                     f'keyboard:type({relay.to_lua(key.lower())})\ndown = {{}}')

    def test_banners_take_turns(self):
        for i, sender in enumerate(("claude:code-dd", "codex:abc", "agy:abc")):
            self.d.incoming.put(msg(f"m{i}", f"Hello {i}?\n1) Yes\n2) No", sender=sender))
        self.rounds()
        self.assertEqual(self.lua.value("#phone.contacts"), 3)
        self.assertEqual(self.lua.value("phone.banners"), ["Hello 0?"])
        self.lua.run("pick(2, 1)")  # answered before its turn
        self.rounds(20)
        self.assertEqual(self.lua.value("phone.banners"), ["Hello 0?", "Hello 2?"])
        for i in (3, 4):  # no question: they leave the inbox at once
            self.d.incoming.put(msg(f"m{i}", f"Bye {i}", sender="codex:abc"))
        self.rounds(30)
        self.assertEqual(self.lua.value("phone.banners")[2:], ["Bye 3", "Bye 4"])

    def test_banners_wait_for_the_end_of_a_mission(self):
        for busy in ("mission = true", "stars = 2", "scene = true"):
            with self.subTest(busy):
                self.setUp()
                self.lua.run(f"game = {{ {busy} }}")
                self.rounds()
                self.d.incoming.put(msg("m1"))
                self.d.incoming.put(msg("m2", "And then?\n1) Yes\n2) No"))
                self.rounds(20)
                self.assertEqual(len(self.texts()), 1)  # it is on the phone
                self.assertEqual(self.lua.value("phone.banners"), [])
                self.assertEqual(self.d.sent, [("claude:code-dd", relay.BUSY)])  # once
                self.lua.run("game = {}")
                self.rounds(10)
                self.assertEqual(self.lua.value("phone.banners"), [])  # not between two scenes
                self.rounds(10)
                self.assertEqual(self.lua.value("phone.banners"), ["The menu is done. How do I go on?"])

    def setting(self, number, times=1):
        """Change a setting in the app, then leave the app."""
        self.open_app()
        self.lua.run('press("UP") press("ENTER")' + ' press("DOWN")' * (number - 1) + ' press("ENTER")' * times)
        texts = self.lua.value("screen_texts()")
        self.lua.run('press("BACKSPACE") press("BACKSPACE")')
        self.assertFalse(self.lua.value("home.overlay"))
        self.rounds()
        return texts

    def test_settings_are_kept(self):
        texts = self.setting(6)
        self.assertEqual(texts[:3], ["Settings", "Pets on the screen", "Off"])
        self.assertEqual(texts[11:13], ["Quiet in missions", "Off"])
        self.assertEqual(self.lua.value("store.settings.quiet"), False)
        self.lua.run("game = { mission = true }")
        self.rounds()
        self.assertEqual(self.lua.value("store.state.player"), "free")
        self.lua.run("game = { scene = true }")
        self.rounds()
        self.assertEqual(self.lua.value("store.state.player"), "busy")

    def draws(self):
        """Whether the kit runs: outside of the app, nothing shows without it."""
        before = self.lua.value("UI.ticks")
        self.vise.tick()
        return self.lua.value("UI.ticks") > before

    def test_pets_on_the_screen(self):
        state = {"code_dd": "busy"}
        self.icons["claude"] = "angelia_claude_1.png"
        self.r.status = lambda: state
        self.doing["code_dd"] = "Edit · relay.py"
        self.rounds()
        self.lua.run("home.open = false")
        self.assertEqual(self.lua.value("screen_texts()"), [])  # off until it is chosen
        self.lua.run("home.open = true")
        self.assertIn("At work", self.setting(1, times=2))
        self.assertTrue(self.lua.value("store.state.pets"))
        self.assertEqual(self.lua.value("screen_texts()"), [])  # not over the phone
        self.assertFalse(self.draws())
        self.lua.run("home.open = false")
        self.assertTrue(self.draws())
        self.assertEqual(self.lua.value("screen_texts()"), [])  # the pet alone
        self.assertGreaterEqual(self.lua.value("sprites"), 9)  # body, legs, arms and eyes
        self.lua.run("home.open = true")
        self.assertIn("Everywhere", self.setting(5))
        self.lua.run("home.open = false")
        self.assertEqual(self.lua.value("screen_texts()"), ["Edit · relay.py", "Claude · Mnemos"])
        self.doing["code_dd"] = "Bash · Run the tests"  # followed with the app closed
        self.rounds()
        self.assertEqual(self.lua.value("screen_texts()")[0], "Bash · Run the tests")
        self.lua.run("game = { idle = true }")
        self.rounds()
        self.assertFalse(self.draws())
        self.lua.run("game = { scene = true }")
        self.rounds()
        self.assertEqual(self.lua.value("screen_texts()"), [])
        self.lua.run("game = {}")
        state["code_dd"] = "idle"
        self.rounds()
        self.assertTrue(self.draws())
        self.assertEqual(self.lua.value("screen_texts()"), ["Task done!", "Claude · Mnemos"])
        self.lua.run("for _ = 1, 70 do screen_texts() end")
        self.assertEqual(self.lua.value("screen_texts()"), [])
        self.assertFalse(self.draws())

    def test_pets_only_come_for_news(self):
        state = {"code_dd": "busy"}
        self.icons["claude"] = "angelia_claude_1.png"
        self.r.status = lambda: state
        self.doing["code_dd"] = "Edit · relay.py"
        self.rounds()
        self.lua.run("home.open = false")
        self.assertEqual(self.lua.value("screen_texts()"), [])  # off until it is chosen
        self.lua.run("home.open = true")
        self.assertIn("For news", self.setting(1))
        self.lua.run("home.open = false")
        state["code_dd"] = "busy"
        self.rounds()
        self.assertFalse(self.draws())
        state["code_dd"] = "idle"
        self.rounds()
        self.assertTrue(self.draws())  # the turn has just ended

    def test_pets_are_moved_with_the_arrows(self):
        self.icons["claude"] = "angelia_claude_1.png"

        def feet():
            self.lua.run("screen_texts()")  # the pet is drawn first, on the screen and not on the phone
            return self.lua.value("{ drawing[1][2], drawing[1][3] }")
        self.setting(1, times=2)
        self.lua.run("home.open = false")
        x, y = feet()
        self.assertTrue(x > 1700 and y > 900)
        self.lua.run("home.open = true")
        self.open_app()
        self.lua.run('press("UP") press("ENTER") press("DOWN") press("DOWN") press("ENTER") tick(0.3)')
        self.assertIn("The arrows move the pets", self.lua.value("screen_texts()"))
        self.lua.run("down = { LEFT = true, UP = true } for _ = 1, 10 do tick(0.1) end down = {}")
        moved = feet()
        self.assertTrue(moved[0] < x - 200 and moved[1] < y - 200, moved)
        self.lua.run('press("ENTER")')
        self.assertIn("Your own", self.lua.value("screen_texts()"))
        self.lua.run('press("BACKSPACE") press("BACKSPACE") home.open = false')
        self.assertAlmostEqual(feet()[0], moved[0], delta=5)
        self.assertAlmostEqual(self.lua.value("store.settings.x"), 0.78, delta=0.02)
        self.lua.run("home.open = true down = { LEFT = true } tick(1) down = {}")  # only while it is asked for
        self.assertAlmostEqual(self.lua.value("store.settings.x"), 0.78, delta=0.02)

    def test_work_is_not_followed_without_app_nor_pets(self):
        self.rounds()
        self.doing["code_dd"] = "Edit · relay.py"
        self.rounds()
        self.assertEqual({a["doing"] for a in self.r.agents}, {""})

    def test_app_says_what_an_agent_does(self):
        self.icons["claude"] = "angelia_claude_1.png"
        self.doing["code_dd"] = "Edit · relay.py"
        self.open_app()
        self.assertIn("Edit · relay.py", self.lua.value("screen_texts()"))
        self.lua.run('press("ENTER")')
        self.assertIn("Edit · relay.py", self.lua.value("screen_texts()"))
        self.lua.run('press("BACKSPACE") press("BACKSPACE")')
        self.setting(5, times=2)
        self.open_app()
        self.assertNotIn("Edit · relay.py", self.lua.value("screen_texts()"))

    def test_no_banner_after_a_mission_for_a_text_read_during_it(self):
        self.lua.run("game = { mission = true }")
        self.rounds()
        self.d.incoming.put(msg("m1", "Read on the way"))
        self.d.incoming.put(msg("m2", "Not read", sender="codex:abc"))
        self.rounds()
        self.lua.run("phone.contacts[1].read = true game = {}")
        self.rounds(30)
        self.assertEqual(self.lua.value("phone.banners"), ["Not read"])

    def test_long_conversation_starts_again_before_the_phone_is_full(self):
        self.lua.run("home.open = false")
        for i in range(60):
            self.d.incoming.put(msg(f"m{i}", f"Text {i}"))
            self.rounds(3)
        screen = self.lua.value("phone.contacts[1].screen")
        self.assertEqual(screen, [f"Text {i}" for i in range(60 - len(screen), 60)])
        self.assertGreaterEqual(len(screen), 7)
        self.assertLess(self.lua.value("#phone.cleared"), 8)

    def test_question_stays_when_a_conversation_starts_again(self):
        self.d.incoming.put(msg("q", "Ready?\n1) Yes\n2) No"))
        for i in range(20):
            self.d.incoming.put(msg(f"m{i}", f"Text {i}"))
            self.rounds(3)
        self.assertGreater(self.lua.value("#phone.cleared"), 0)
        self.assertTrue(self.lua.value("phone.contacts[1].labels").startswith("1) Yes\n2) No\n"))
        self.lua.run("pick(1, 1)")
        self.rounds()
        self.assertEqual(len(self.d.sent), 1)

    def test_urgent_text_during_a_mission(self):
        self.lua.run("game = { mission = true, scene = true }")
        self.rounds()
        self.d.incoming.put(msg("m1", "Hello", sender="codex:abc"))
        self.d.incoming.put(msg("m2", "URGENT: the disk is full. Delete the cache?\n1) Yes\n2) No"))
        self.rounds(20)
        self.assertEqual(self.lua.value("phone.banners"), [])  # not over a scene
        self.lua.run("game.scene = false")
        self.rounds(20)
        self.assertEqual(self.lua.value("phone.banners"), ["URGENT: the disk is full. Delete the cache?"])
        self.assertEqual(self.d.sent, [("codex:abc", relay.BUSY)])

    def test_the_relay_only_knows_busy_or_free(self):
        self.lua.run("game = { stars = 5, mission = true }")
        self.rounds()
        self.assertEqual(self.lua.value("store.state.player"), "busy")
        self.assertNotRegex(self.lua.run("return json(store)"), "mission|police|stars")
        self.lua.run("game = {}")
        self.rounds(20)
        self.assertEqual(self.lua.value("store.state.player"), "free")

    def test_player_free_when_vise_cannot_tell(self):
        self.lua.run("""for _, name in ipairs({ "VISE::_IS_MISSION_ACTIVE", "ANIMSCENE::_IS_CUTSCENE_PLAYING",
            "PLAYER::GET_PLAYER_WANTED_LEVEL" }) do natives[name] = function() error("unavailable") end end""")
        self.d.incoming.put(msg("m1"))
        self.rounds()
        self.assertEqual(self.lua.value("#phone.banners"), 1)

    def test_no_banner_for_a_text_already_read(self):
        self.d.incoming.put(msg("m1"))
        self.d.incoming.put(msg("m2", sender="codex:abc"))
        self.rounds()
        self.lua.run("phone.contacts[2].read = true")
        self.rounds(20)
        self.assertEqual(self.lua.value("#phone.banners"), 1)

    def test_no_second_banner_after_a_reload(self):
        self.d.incoming.put(msg("m1"))
        self.rounds()
        self.vise.restart()
        self.d.incoming.put(msg("m2", "New", sender="codex:abc"))
        self.rounds(20)
        self.assertEqual(self.texts(), ["The menu is done. How do I go on?"])
        self.assertEqual(self.lua.value("phone.banners"), ["New"])

    def test_question_then_choice(self):
        self.d.incoming.put(msg("m1"))
        self.assertTrue(self.rounds())
        self.assertEqual(self.texts(), ["The menu is done. How do I go on?"])
        self.assertEqual(self.lua.value("phone.contacts[1].banners"), 1)
        self.lua.run("pick(1, 2)")
        self.rounds()
        self.assertEqual(len(self.d.sent), 1)
        to, body = self.d.sent[0]
        self.assertEqual(to, "claude:code-dd")
        self.assertIn("m1", body)
        self.assertTrue(body.endswith("2) The docs"))
        self.assertEqual(self.r.state, {"messages": [], "replies": [], "held": [], "taken": [],
                                        "receipts": {"claude:code-dd": {"key": "m1", "id": "id1", "mark": "Delivered"}},
                                        "writers": ["claude:code-dd"], "cleared": 0})

    def test_open_reply(self):
        self.d.incoming.put(msg("m1"))
        self.rounds()
        self.assertEqual(self.lua.value("phone.contacts[1].replies[4].label"), relay.OPEN_REPLY)
        self.lua.run("pick(1, 4)")
        self.assertTrue(self.lua.value("keyboard.opened"))
        self.rounds()
        self.assertEqual(self.d.sent, [])
        self.lua.run('keyboard:type("a") keyboard:type("d") keyboard:type("d") keyboard:type(" ")')
        self.press("2")
        self.press("2", shift=True)
        self.press(",", shift=True)
        self.assertEqual(self.lua.value("keyboard.value"), "Add é2?")
        self.lua.run("keyboard.opts.on_done(keyboard.value)")
        self.assertEqual(self.lua.value("phone.contacts[1].sent"), ["Add é2?"])
        self.rounds()
        self.assertEqual(len(self.d.sent), 1)
        self.assertTrue(self.d.sent[0][1].endswith(": Add é2?"))
        ticks = self.lua.value("UI.ticks")
        self.rounds()
        self.assertEqual(self.lua.value("UI.ticks"), ticks)  # the kit rests once closed

    def test_open_reply_that_looks_like_a_choice(self):
        self.d.incoming.put(msg("m1"))
        self.rounds()
        self.lua.run('pick(1, 4) keyboard.opts.on_done("m1:2")')
        self.rounds()
        self.assertEqual([b.split(": ", 1)[1] for _, b in self.d.sent], ["m1:2"])

    def test_keyboard_buttons_stay_off_the_game_ones(self):
        self.d.incoming.put(msg("m1"))
        self.rounds()
        self.lua.run("pick(1, 4) draw()")
        # In the panel: 1920 x 1080 units, where the game writes its own from x 1755, y 920.
        self.assertEqual(self.lua.value("hints"), [4, 1445, 811])

    def test_open_reply_given_up(self):
        for close in ("keyboard.opts.on_cancel()", 'keyboard.opts.on_done("  ")'):
            with self.subTest(close):
                self.d.incoming.put(msg("m" + str(len(close))))
                self.rounds()
                self.lua.run("pick(1, 4) " + close)
                self.assertEqual(self.lua.value("#phone.contacts[1].replies"), 4)
                self.lua.run("pick(1, 1)")
                self.rounds()
                self.assertTrue(self.d.sent.pop()[1].endswith("1) The tests"))

    def test_keyboard_edits_whole_characters(self):
        self.d.incoming.put(msg("m1"))
        self.rounds()
        self.lua.run("pick(1, 4)")
        self.press("2")
        self.lua.run("keyboard:delete()")
        self.assertEqual(self.lua.value("keyboard.value"), "")
        self.lua.run("keyboard:delete()")
        for _ in range(150):
            self.press("2")
        self.assertEqual(self.lua.value("keyboard.value"), "é" * 100)
        counter, shown = self.lua.value("draw()")
        self.assertEqual(counter, "200 / 200")
        self.assertEqual(shown, "é" * 22)
        self.assertEqual(self.lua.value("keyboard.value"), "é" * 100)

    def test_contact_icon(self):
        self.d.incoming.put(msg("m1", "Hello"))
        self.rounds()
        self.assertIn("claude_1.png", self.lua.value("pictures"))
        self.assertEqual(self.lua.value("phone.contacts[1].spec.avatar"), "0xABC")
        self.icons["claude"] = "claude_2.png"
        self.lua.run('picture = { "0xDEF" }')
        self.r = self.relay()
        self.d.incoming.put(msg("m2", "Hello again"))
        self.rounds()
        self.assertEqual(self.lua.value("phone.contacts[1].spec.avatar"), "0xDEF")
        self.assertEqual(len(self.texts()), 2)  # same conversation
        self.d.incoming.put(msg("m3", "Hello", sender="codex:abc"))
        self.rounds()
        self.assertIn("default_1.png", self.lua.value("pictures"))

    def test_contact_renamed_when_a_second_session_writes(self):
        self.d.incoming.put(msg("m1"))
        self.rounds()
        self.assertEqual(self.lua.value("phone.contacts[1].spec.name"), "Claude")
        self.d.incoming.put(msg("m2", "Hello", sender="claude:other_one"))
        self.rounds()
        self.assertEqual(self.lua.value("phone.contacts[2].spec.name"), "Claude · Paros")
        self.lua.run("pick(1, 1)")
        self.d.incoming.put(msg("m3", "Done"))
        self.rounds()
        self.assertEqual(self.lua.value("phone.contacts[1].spec.name"), "Claude · Mnemos")
        self.assertEqual(self.lua.value("#phone.contacts"), 2)
        self.assertEqual(len(self.d.sent), 1)
        del self.d.live["claude:other_one"]
        self.d.incoming.put(msg("m4", "Hi", sender="codex:abc"))
        self.d.incoming.put(msg("m5", "Alone again"))
        self.rounds()
        self.assertEqual(self.lua.value("phone.contacts[1].spec.name"), "Claude")

    def test_texts_arrive_without_an_icon(self):
        self.lua.run('picture = { false, "unavailable" }')
        self.d.incoming.put(msg("m1"))
        self.rounds()
        self.assertEqual(self.lua.value("#phone.contacts"), 0)
        self.rounds(20)
        self.assertEqual(len(self.texts()), 1)

    def blocks(self, dt=0.1):
        """Whether the game's controls are off on the next frame."""
        self.lua.run(f"blocked = 0 tick({dt})")
        return self.lua.value("blocked") > 100

    def test_game_controls_off_only_while_typing(self):
        self.d.incoming.put(msg("m1"))
        self.rounds()
        self.assertFalse(self.blocks())
        for close in ("keyboard.opts.on_cancel()", 'keyboard.opts.on_done("Hi")'):
            with self.subTest(close):
                self.lua.run("pick(1, 4)")
                self.assertTrue(all(self.blocks() for _ in range(50)))
                self.lua.run(f'{close} screen = nil held = "accept"')
                self.assertTrue(all(self.blocks() for _ in range(8)))  # Enter is still down
                self.lua.run("held = nil")
                self.assertFalse(self.blocks())

    def test_game_controls_back_even_with_a_stuck_key(self):
        self.d.incoming.put(msg("m1"))
        self.rounds()
        self.lua.run('pick(1, 4) keyboard.opts.on_cancel() screen = nil held = "accept"')
        self.assertTrue(self.blocks(1))
        self.assertFalse(self.blocks(1) and self.blocks(1))

    def test_another_script_closes_the_keyboard(self):
        self.d.incoming.put(msg("m1"))
        self.rounds()
        self.lua.run("pick(1, 4) screen = nil")
        self.blocks()
        self.assertEqual(self.lua.value("#phone.contacts[1].replies"), 4)
        self.assertFalse(self.blocks(2) and self.blocks())

    def with_window(self):
        self.windows = []
        self.r.game.window = True
        self.r.open_window = lambda ask: self.windows.append(FakeWindow(ask)) or self.windows[-1]

    def test_keyboard_types_in_the_window(self):
        self.with_window()
        self.d.incoming.put(msg("m1"))
        self.rounds()
        self.lua.run("pick(1, 4)")
        self.assertTrue(self.lua.value("keyboard == nil"))
        self.rounds()
        self.assertEqual(len(self.windows), 1)
        self.assertEqual(self.windows[0].ask["name"], "Claude")
        self.assertEqual(self.windows[0].ask["question"], "The menu is done. How do I go on?")
        self.windows[0].reply = ""  # given up
        self.r.step()
        self.vise.tick()
        self.assertEqual(self.lua.value("#phone.contacts[1].replies"), 4)
        self.lua.run("pick(1, 4)")  # at once, before the relay has forgotten the first one
        self.rounds()
        self.assertEqual(len(self.windows), 2)
        self.windows[1].reply = "Fais-le à ma façon : ça ira ?"
        self.rounds(4)
        self.assertEqual(self.lua.value("phone.contacts[1].sent"), ["Fais-le à ma façon : ça ira ?"])
        self.assertEqual(len(self.d.sent), 1)
        self.assertTrue(self.d.sent[0][1].endswith(": Fais-le à ma façon : ça ira ?"))
        self.assertEqual((self.r.state["messages"], self.r.typed, self.r.window), ([], {}, None))

    def test_window_closes_when_the_game_restarts(self):
        self.with_window()
        self.d.incoming.put(msg("m1"))
        self.rounds()
        self.lua.run("pick(1, 4)")
        self.rounds()
        self.vise.restart()
        self.rounds()
        self.assertTrue(self.windows[0].closed)
        self.assertEqual(self.lua.value("#phone.contacts[1].replies"), 4)

    def on_the_phone(self):
        self.with_window()
        self.lua.run('store.settings = { typing = "phone" }')
        self.vise.restart()
        self.clock = False

    def show(self, typed):
        """What phone_keys.py does: press the keys of its signal, a few frames for each byte."""
        for byte in typed.encode("utf-8"):
            self.clock = not self.clock
            keys = [(phone_keys.PRESENT, True), *phone_keys.signal(byte, self.clock)]
            self.lua.run(" ".join(f"down[{key}] = {relay.to_lua(down)}" for key, down in keys) + " tick(0.02) tick(0.02)")

    def ends(self, text):
        """The program stops, and the relay gives its text to the game."""
        self.lua.run("down = {} tick(0.02)")
        self.windows[-1].reply = text
        self.rounds()
        self.clock = False

    def test_types_in_the_conversation(self):
        self.on_the_phone()
        self.open_app()
        # The Enter that opens it, which some launchers also give as the A of a controller.
        self.lua.run('press("ENTER") tick(0.3) down = { ENTER = true, ["pad A"] = true } '
                     'just["pad A"] = true tick(0.02) just = {} tick(0.3) down = {} tick(0.02)')
        self.assertIn("One moment...", self.lua.value("screen_texts()"))
        self.rounds()
        self.assertTrue(self.windows[0].ask["phone"])
        self.assertTrue(os.path.samefile(self.windows[0].ask["folder"], os.path.dirname(os.path.dirname(self.r.game.inbox))))
        self.show("\x02")
        self.assertIn("Enter: send, Esc: cancel", self.lua.value("screen_texts()"))
        self.show("v^ê €@\N{GRINNING FACE}")
        self.assertIn("v^ê €@\N{GRINNING FACE}", self.lua.value("screen_texts()"))
        self.show("\b\b\b\bé")
        self.assertIn("v^êé", self.lua.value("screen_texts()"))
        self.assertTrue(self.lua.value("home.open and store.state.app"))
        self.show("\r")
        self.assertIn("Sending...", self.lua.value("screen_texts()"))
        self.assertEqual(self.d.sent, [])
        self.ends("v^êé")
        # Some launchers repeat the Enter as a button, a bit later: it is not another choice.
        self.lua.run('just["pad A"] = true tick(0.02) just = {} tick(0.02)')
        self.assertTrue(self.lua.value("keyboard == nil"))
        self.assertEqual(self.d.sent[0][0], "claude:code-dd")
        self.assertTrue(self.d.sent[0][1].endswith("v^êé"))
        self.assertEqual(len(self.windows), 1)

    def test_open_reply_typed_in_the_conversation(self):
        self.on_the_phone()
        self.d.incoming.put(msg("m1"))
        self.rounds()
        self.lua.run("pick(1, 4) tick(0.02)")  # in the Messages app: the conversation opens in ours
        self.assertIn("The menu is done. How do I go on?", " ".join(self.lua.value("screen_texts()")))
        self.rounds()
        self.show("\x02a\x1b")  # given up
        self.lua.run("tick(0.02)")
        self.assertFalse(self.lua.value("store.state.app"))
        self.assertEqual(self.lua.value("#phone.contacts[1].replies"), 4)
        self.ends("")
        self.assertTrue(self.windows[0].closed)
        self.assertEqual(self.d.sent, [])
        self.lua.run("pick(1, 4) tick(0.02)")
        self.rounds()
        self.show("\x02a\r")
        self.ends("a")
        self.assertTrue(self.d.sent[0][1].endswith(": a"))
        self.assertFalse(self.lua.value("store.state.app"))

    def test_long_text_in_the_conversation(self):
        self.on_the_phone()
        self.d.incoming.put(msg("m1", "word " * 200))
        self.open_app()
        self.lua.run('press("ENTER") press("ENTER") press("ENTER") tick(0.02)')
        self.rounds()
        self.show("\x02" + "é " * 90)
        self.lua.run("screen_texts()")
        self.assertLessEqual(self.lua.value("sprites"), 360)
        self.assertEqual(self.lua.value("blocked > 0"), True)
        self.lua.run("home.open = false tick(0.02)")  # the phone is put away
        self.rounds()
        self.assertTrue(self.windows[0].closed)
        self.assertFalse(self.lua.value("store.state.app"))
        self.assertEqual(self.d.sent, [])

    def test_escape_before_the_keyboard_is_taken(self):
        self.on_the_phone()
        self.open_app()
        self.lua.run('press("ENTER") press("ENTER") tick(0.02) down[0x1B] = true tick(0.02) down = {} tick(0.02)')
        self.assertIn("Backspace: back", self.lua.value("screen_texts()"))
        self.rounds()
        self.assertEqual(self.d.sent, [])

    def test_writing_stops_with_its_agent(self):
        self.on_the_phone()
        self.open_app()
        self.lua.run('press("ENTER") press("ENTER") tick(0.02)')
        self.rounds()
        self.show("\x02a")
        self.d.live.clear()
        self.r.seen.clear()
        self.r.listed = None
        self.rounds()
        self.assertIn("No agent is open.", self.lua.value("screen_texts()"))
        self.assertTrue(self.windows[0].closed)
        self.assertEqual(self.d.sent, [])

    def test_controller_types_on_the_screen(self):
        self.with_window()
        self.d.incoming.put(msg("m1"))
        self.rounds()
        self.lua.run('down["pad A"] = true pick(1, 4)')
        self.rounds()
        self.assertTrue(self.lua.value("keyboard.opened"))
        self.assertEqual(self.windows, [])

    def open_app(self):
        self.rounds()
        self.lua.run("home.launched = true")
        self.rounds()

    def test_app_lists_the_agents(self):
        self.d.live["ext:gta"] = ("me", "program pid 1: reads with watch")
        self.d.live["remote:laptop"] = ("paired machine", "gateway running")
        self.d.live["agy:notes"] = ("Notes", "agy CLI, no process: wakes with agy -p")
        self.rounds()
        self.assertEqual(self.lua.value("home.tile"), ["angelia", "Angelia", "0xABC"])
        self.assertEqual(self.lua.value("screen_texts()"), [])
        self.open_app()
        self.assertTrue(self.lua.value("home.overlay"))
        texts = self.lua.value("screen_texts()")
        self.assertEqual(texts[:-1], ["Angelia", "3 agents", "Settings", "Claude · Mnemos", "Working", "Claude · Paros", "Ready",
                                      "Antigravity", "Asleep, a message wakes it"])
        self.lua.run('press("BACKSPACE")')
        self.assertFalse(self.lua.value("home.overlay"))
        self.assertEqual(self.lua.value("screen_texts()"), [])

    def test_start_over_with_empty_conversations(self):
        self.d.incoming.put(msg("m1"))
        self.d.incoming.put(msg("m2", sender="codex:330632d37698"))
        self.rounds()
        self.assertEqual(self.lua.value("#phone.contacts"), 2)
        self.r = self.relay()
        self.r.clear()
        self.rounds()
        self.assertEqual(self.lua.value("{ #phone.contacts, #phone.cleared }"), [0, 2])
        self.assertEqual((self.r.state["messages"], self.r.writers()), ([], []))
        self.d.incoming.put(msg("m3"))
        self.rounds()
        self.assertEqual(self.lua.value("#phone.contacts[1].thread"), 1)
        self.r = self.relay()  # started again without clearing: nothing more is lost
        self.rounds()
        self.assertEqual(self.lua.value("{ #phone.contacts, #phone.cleared }"), [1, 2])

    def test_app_closes_with_the_phone(self):
        self.open_app()
        self.lua.run("home.open = false")
        self.rounds()
        self.lua.run("home.open = true")
        self.assertEqual(self.lua.value("screen_texts()"), [])

    def test_app_keeps_an_agent_that_wrote(self):
        self.d.incoming.put(msg("m1", sender="codex:330632d37698"))
        self.open_app()
        self.assertIn("Codex", self.lua.value("screen_texts()"))
        self.lua.run("pick(1, 1)")
        self.rounds(6)
        self.assertEqual(self.r.state["messages"], [])
        self.r = self.relay()
        self.rounds(6)
        self.assertIn("Codex", self.lua.value("screen_texts()"))

    def test_app_leaves_out_the_archived_sessions(self):
        self.open_app()
        self.assertIn("2 agents", self.lua.value("screen_texts()"))
        self.archived.add("code_dd")
        self.rounds()
        texts = self.lua.value("screen_texts()")
        self.assertIn("1 agent", texts)
        self.assertNotIn("Working", texts)
        self.d.incoming.put(msg("m1"))  # it can still write to the player
        self.rounds()
        self.assertEqual(len(self.texts()), 1)
        self.assertIn("1 agent", self.lua.value("screen_texts()"))
        del self.d.live["claude:code-dd"]  # nor does it come back as one that sleeps
        self.r.listed = None
        self.rounds()
        self.assertIn("1 agent", self.lua.value("screen_texts()"))
        self.archived.clear()
        self.rounds()
        self.assertIn("2 agents", self.lua.value("screen_texts()"))

    def test_app_keeps_its_presses_from_the_phone(self):
        back, accept, focus = 0xDE4D21CB, 0xE15DE0A1, 0x1234
        def press(*events):
            self.lua.run("queue = { %s }" % ", ".join(map(str, events)))
            self.vise.tick()
            return self.lua.value("queue")
        self.d.incoming.put(msg("m1"))
        self.rounds()
        self.assertEqual(press(back), [back])  # not ours: the app is closed
        self.lua.run("queue = {}")
        self.open_app()
        self.assertEqual(press(accept), [])
        self.assertIn("2) The docs", self.lua.value("screen_texts()"))
        self.assertEqual(press(back), [])
        self.assertIn("2 agents", self.lua.value("screen_texts()"))
        self.assertEqual(press(focus), [focus])
        self.assertEqual(press(back), [])
        self.assertFalse(self.lua.value("home.overlay"))
        self.assertEqual(press(back), [])  # the same press, seen a little later by the phone
        self.assertEqual(press(back), [back])

    def test_app_is_on_the_phone(self):
        self.open_app()
        self.assertIn("Angelia", self.lua.value("screen_texts()"))
        self.assertEqual(self.lua.value("glass.shown"), 8)
        self.lua.value("screen_texts()")
        self.lua.run("glass.own, glass.shown = 4, 4")  # the game shows another screen of its own
        self.lua.value("screen_texts()")
        self.assertEqual(self.lua.value("glass.shown"), 8)
        self.lua.run('press("BACKSPACE")')
        self.assertEqual((self.lua.value("glass.shown"), self.lua.value("glass.live[8]")), (4, True))
        self.lua.run("glass.shown = 8 tick(0.01)")  # the change was lost: made again
        self.assertEqual(self.lua.value("glass.shown"), 4)
        self.lua.run("for _ = 1, 20 do tick(0.01) end")
        self.assertEqual((self.lua.value("glass.shown"), self.lua.value("glass.live[8] == nil")), (4, True))
        self.open_app()
        self.lua.value("screen_texts()")
        self.lua.run("unload()")
        self.assertEqual((self.lua.value("glass.shown"), self.lua.value("glass.live[8] == nil")), (4, True))

    def test_key_that_closes_the_app_stops_there(self):
        self.open_app()
        self.lua.run('down.BACKSPACE = true press("BACKSPACE") blocked = 0 tick(0.01)')
        self.assertGreater(self.lua.value("blocked"), 0)
        self.lua.run('down = {} tick(0.5) blocked = 0 tick(0.01)')
        self.assertEqual(self.lua.value("blocked"), 0)

    def test_app_help_follows_the_controller(self):
        self.open_app()
        self.assertIn("Backspace: back", self.lua.value("screen_texts()"))
        self.lua.run('press("pad DPAD_DOWN")')
        self.assertIn("B: back", self.lua.value("screen_texts()"))
        self.lua.run('press("UP")')
        self.assertIn("Backspace: back", self.lua.value("screen_texts()"))

    def test_app_opened_again_at_once(self):
        self.open_app()
        self.lua.value("screen_texts()")
        self.lua.run('press("BACKSPACE") glass.shown = 8 home.launched = true tick(0.01)')
        self.lua.value("screen_texts()")
        self.lua.run('press("BACKSPACE") for _ = 1, 20 do tick(0.01) end')
        self.assertEqual((self.lua.value("glass.shown"), self.lua.value("next(glass.live) == nil")), (3, True))

    def test_app_gives_back_the_picture_the_game_had(self):
        self.lua.run("glass.own, glass.shown = -1, -1")  # the phone comes out: no picture yet
        self.open_app()
        self.lua.value("screen_texts()")
        self.lua.run("glass.own = 35")
        self.lua.value("screen_texts()")
        self.assertEqual(self.lua.value("glass.shown"), 8)
        self.lua.run('press("BACKSPACE") glass.own = -1 for _ = 1, 20 do tick(0.01) end')
        self.assertEqual((self.lua.value("glass.shown"), self.lua.value("next(glass.live) == nil")), (35, True))

    def test_app_without_a_phone_in_hand(self):
        self.open_app()
        self.lua.run('glass.hand = nil')
        self.assertEqual(self.lua.value("screen_texts()"), [])
        self.lua.run("hud(1)")
        self.assertIn("Angelia", self.lua.value("screen_texts()"))
        self.assertEqual(self.lua.value("glass.shown"), 3)

    def test_tile_takes_the_new_icon(self):
        self.rounds()
        self.assertTrue(self.lua.value("home.removed == nil"))
        self.icons["default"] = "default_2.png"
        self.r = self.relay()
        self.rounds()
        self.assertEqual(self.lua.value("home.removed"), 7)

    def test_app_answers_a_question(self):
        self.d.incoming.put(msg("m1"))
        self.open_app()
        self.assertTrue(self.lua.value("home.dot"))
        self.assertIn("Waiting for your answer", self.lua.value("screen_texts()"))
        self.lua.run('press("ENTER") press("DOWN")')
        self.assertIn("2) The docs", self.lua.value("screen_texts()"))
        self.lua.run('press("ENTER")')
        self.rounds()
        self.assertEqual(self.d.sent, [("claude:code-dd", "Reply from the GTA 6 phone to your message m1: 2) The docs")])
        self.assertFalse(self.lua.value("home.dot"))
        self.assertIn("Write a message...", self.lua.value("screen_texts()"))

    def test_app_stays_within_the_sprites(self):
        for i in range(6):
            self.d.incoming.put(msg(f"m{i}", f"{i} " + "words " * 35))
        self.d.incoming.put(msg("last", "Which one?\n" + "\n".join(f"{i}) A rather long choice, number {i}" for i in range(1, 6))))
        self.open_app()
        self.lua.run('press("ENTER")')
        self.assertIn("Which one?", self.lua.value("screen_texts()"))
        self.assertLessEqual(self.lua.value("sprites"), 360)

    def test_pet_shows_the_work_of_its_agent(self):
        self.icons["claude"] = "angelia_claude_1.png"
        self.d.live = {"claude:code-dd": ("Mnemos", "wakes on message")}
        state = ["busy"]
        self.r.status = lambda: {"code_dd": state[0]}

        def seen():
            """How high the arms of the pet go, and the colors drawn, over two seconds."""
            top, colors = 0, set()
            for _ in range(20):
                self.lua.run("screen_texts()")
                rects = [d for d in self.lua.value("drawing") if d[0] == "rect" and len(d) == 6]
                colors |= {tuple(d[5]) for d in rects}
                pet = [d for d in rects if d[5] == [217, 119, 87]]
                body = max(pet, key=lambda d: d[3] * d[4])
                arms = [d for d in pet if abs(d[3] - d[4]) < 0.01 and d[3] > body[3] / 10]
                top = max(top, max((body[2] + body[4] / 2 - a[2]) / body[4] for a in arms))
            return top, colors

        self.open_app()
        self.lua.run('press("ENTER")')
        self.assertLess(seen()[0], 0.2)
        state[0], self.r.listed = "idle", None
        self.rounds()
        arms, colors = seen()  # it has just finished
        self.assertGreater(arms, 0.2)
        self.assertIn((242, 194, 48), colors)
        self.d.incoming.put(msg("m1"))
        self.rounds()
        arms, colors = seen()
        self.assertGreater(arms, 0.2)
        self.assertIn((255, 93, 115), colors)  # the "!"
        self.assertLessEqual(self.lua.value("sprites"), 360)

    def test_other_agents_and_long_lists_keep_their_pictures(self):
        self.icons["claude"] = "angelia_claude_1.png"
        self.d.live["vibe:abc"] = ("Mnemos", "wakes on message")
        self.open_app()
        self.lua.run("screen_texts()")
        self.assertEqual([d[0] for d in self.lua.value("drawing")].count("image"), 1)
        self.icons["agy"] = "angelia_agy_1.png"
        self.d.live.update({f"agy:s{i}": ("Paros", "wakes on message") for i in range(5)})
        self.r.listed = None
        self.rounds()
        self.lua.run("screen_texts()")
        self.assertGreater([d[0] for d in self.lua.value("drawing")].count("image"), 4)
        self.assertLessEqual(self.lua.value("sprites"), 360)

    def test_each_kind_of_agent_has_its_pet(self):
        for kind, color in (("claude", [217, 119, 87]), ("codex", [62, 178, 128]), ("agy", [242, 146, 46])):
            for status in ("busy", "idle", "asleep", "question"):
                with self.subTest(kind=kind, status=status):
                    self.setUp()
                    self.icons[kind] = f"angelia_{kind}_1.png"
                    address = f"{kind}:abc"
                    self.d.live = {address: ("Mnemos", "no process" if status == "asleep" else "wakes on message")}
                    self.r.status = lambda: {} if status == "asleep" else {"abc": status, address: status}
                    if status == "question":
                        self.d.incoming.put(msg("m1", sender=address))
                    self.open_app()
                    for _ in range(2):  # the list, then its page
                        for _ in range(15):
                            self.lua.run("screen_texts()")
                            drawing = self.lua.value("drawing")
                            self.assertIn(color, [d[5] for d in drawing if d[0] == "rect" and len(d) == 6])
                            self.assertLessEqual(self.lua.value("sprites"), 360)
                        self.lua.run('press("ENTER")')

    def read_pages(self, key="DOWN", most=40):
        """The pages of a conversation, until the answers are back (or the first page, with "UP")."""
        pages = []
        for _ in range(most):
            texts = self.lua.value("screen_texts()")
            self.assertLessEqual(self.lua.value("sprites"), 360)
            if not any(t.startswith("Down: ") for t in texts) or key == "UP" and "Up: go back" not in texts:
                return pages + [texts] if key == "UP" else pages
            pages.append(texts)
            self.lua.run(f'press("{key}")')
        self.fail("the pages never end")

    def words_of(self, pages):
        """The numbered words read on the pages, each one once."""
        return list(dict.fromkeys(re.findall(r"w\d+", " ".join(" ".join(page) for page in pages))))

    def test_app_reads_a_long_message_from_its_start(self):
        self.icons["claude"] = "angelia_claude_1.png"
        words = [f"w{i}" for i in range(500)]  # more than the phone keeps in its texts
        self.d.incoming.put(msg("m1", " ".join(words[:250]) + "\n\n" + " ".join(words[250:]) + " Shall I?\n1) Yes\n2) No"))
        self.open_app()
        self.lua.run('press("ENTER")')
        pages = self.read_pages()
        self.assertGreater(len(pages), 3)
        self.assertEqual(self.words_of(pages), words)
        self.assertIn("Down: answer", pages[-1])
        texts = self.lua.value("screen_texts()")  # the answers, with the end of the question
        self.assertIn("1) Yes", texts)
        self.assertIn("Shall I?", " ".join(texts))
        self.assertIn("Up: read it all", texts)
        self.lua.run('press("BACKSPACE") press("ENTER")')  # the second time, the answers at once
        self.assertIn("1) Yes", self.lua.value("screen_texts()"))
        self.lua.run('press("UP")')
        self.assertIn("w0", " ".join(self.lua.value("screen_texts()")))
        self.lua.run('press("ENTER")')  # to the answers, without picking one
        self.assertIn("1) Yes", self.lua.value("screen_texts()"))
        self.rounds()
        self.assertEqual(self.d.sent, [])
        self.lua.run('press("ENTER")')
        self.rounds()
        self.assertEqual(len(self.d.sent), 1)

    def test_app_shows_a_message_of_two_texts_as_one(self):
        self.d.incoming.put(msg("m1", "Hello there.\n" + "ab " * 70 + "and the end."))
        self.open_app()
        self.assertEqual(len(self.lua.value("phone.contacts[1].texts")), 1)
        self.d.incoming.put(msg("m2", "First words, " + "ab " * 90 + "last words."))
        self.rounds()
        self.assertEqual(len(self.lua.value("phone.contacts[1].texts")), 3)
        self.lua.run('press("ENTER")')
        page = self.lua.value("screen_texts()")
        self.assertIn("First words, ab", " ".join(page))
        self.assertIn("last words.", " ".join(page))
        bubbles = [d for d in self.lua.value("drawing") if d[0] == "rect" and d[-1] == [51, 43, 69]]
        self.assertEqual(len(bubbles), 1)
        self.assertNotIn("Hello", " ".join(page))
        self.lua.run('press("UP")')
        self.assertIn("Hello there.", self.lua.value("screen_texts()"))

    def test_app_goes_back_to_older_texts(self):
        words = [f"w{i}" for i in range(400)]
        for i in range(10):
            self.d.incoming.put(msg(f"m{i}", " ".join(words[i * 40:i * 40 + 40])))
        self.open_app()
        self.lua.run('press("ENTER")')
        self.read_pages()
        self.assertIn("Up: older texts", self.lua.value("screen_texts()"))
        self.lua.run('press("UP")')
        back = self.read_pages("UP")
        self.assertIn("w0", self.words_of(back))
        down = self.read_pages()
        self.assertEqual(self.words_of(down), words)

    def test_app_breaks_what_is_wider_than_a_line(self):
        path = "C:/" + "/".join(f"folder{i}" for i in range(12))
        self.d.incoming.put(msg("m1", "See " + path + " for it"))
        self.open_app()
        self.lua.run('press("ENTER")')
        self.lua.run("screen_texts()")
        texts = [d for d in self.lua.value("drawing") if d[0] == "text"]
        self.assertIn(path, "".join(d[1] for d in texts))
        width = self.lua.value("1080 * 690 / 1206")
        for d in texts:
            self.assertLess(len(d[1]) * d[4]["size"] * 0.5, width)

    def test_app_writes_the_picked_choice_in_full(self):
        self.d.incoming.put(msg("m1", "Which?\n1) Short\n2) " + "abcd " * 11 + "end"))
        self.open_app()
        self.lua.run('press("ENTER") press("DOWN")')
        self.assertIn("end", " ".join(t for t in self.lua.value("screen_texts()") if "2) " not in t))

    def test_app_does_not_repeat_a_question_asked_again(self):
        self.d.incoming.put(msg("m1", "Start " + "ab " * 180 + "end?\n1) Yes\n2) No"))
        self.open_app()
        self.lua.run('press("ENTER")')
        before = self.read_pages()
        self.lua.run("pick(1, 3) keyboard.opts.on_cancel() screen = nil tick(2) press('UP')")
        self.assertEqual(self.read_pages(), before)

    def test_reading_stays_in_place_when_a_text_arrives(self):
        self.d.incoming.put(msg("m1", " ".join(f"w{i}" for i in range(200))))
        self.open_app()
        self.lua.run('press("ENTER") screen_texts() press("DOWN")')
        page = self.lua.value("screen_texts()")
        self.d.incoming.put(msg("m2", "Something new"))
        self.rounds()
        self.assertEqual(self.words_of([self.lua.value("screen_texts()")]), self.words_of([page]))

    def test_app_can_be_left_while_a_page_gets_ready(self):
        self.d.incoming.put(msg("m1", "some words " * 700))
        self.open_app()
        self.lua.run('screen_texts() press("ENTER") hud(0) press("DOWN") press("BACKSPACE")')
        self.assertIn("Settings", self.lua.value("screen_texts()"))

    def test_the_texts_do_not_blink_with_the_pet(self):
        """The pet blinks and waves: the lines above the answers must not come and go with it."""
        self.icons["claude"] = "angelia_claude_1.png"
        state, doing = ["busy"], ["Edit"]
        self.r.status = lambda: {"code_dd": state[0]}
        self.r.doing = lambda keys: {key: doing[0] for key in keys}
        self.open_app()
        self.lua.run('press("ENTER")')
        for letters in range(150, 330, 9):
            question = letters % 2 == 0
            self.d.incoming.put(msg(f"m{letters}", "ab " * (letters // 2) + ("Yes?\n1) Yes\n2) No" if question else "")))
            self.rounds()
            self.lua.run('screen_texts() press("ENTER")' if self.read_pages() else "")
            for how in ("busy", "idle"):
                state[0], seen = how, set()
                for work in ("Edit", "Bash · a rather long description of the work"):
                    doing[0], self.r.listed, self.r.followed = work, None, None
                    self.rounds()
                    for _ in range(12):
                        texts = self.lua.value("screen_texts()")
                        self.assertLessEqual(self.lua.value("sprites"), 360)
                        seen.add(tuple(t for t in texts if t.startswith("ab") or t == "..."))
                self.assertEqual(len(seen), 1, (letters, how, seen))
            if question:
                self.lua.run('press("ENTER")')

    def test_choices_leave_room_for_the_question(self):
        self.icons["claude"] = "angelia_claude_1.png"
        choices = "\n".join(f"{i}) A choice of a decent length, number {i}" for i in range(1, 8))
        self.d.incoming.put(msg("m1", "word " * 45 + "the end?\n" + choices))
        self.open_app()
        self.lua.run('press("ENTER")')
        self.assertIn("the end?", " ".join(self.read_pages()[-1]))
        for _ in range(8):
            texts = self.lua.value("screen_texts()")
            self.assertIn("Up: read it all", texts)
            self.assertLessEqual(self.lua.value("sprites"), 360)
            self.lua.run('press("DOWN")')

    def test_app_writes_first(self):
        self.with_window()
        self.open_app()
        self.lua.run('press("DOWN") press("ENTER") press("ENTER")')
        self.rounds()
        self.assertEqual(self.windows[0].ask["question"], "Write a message")
        self.lua.run('press("BACKSPACE")')  # typed in the window: not for the app
        self.windows[0].reply = "Push it, s'il te plaît"
        self.rounds(5)
        sent = [("claude:other_one", "Message from the GTA 6 phone: Push it, s'il te plaît")]
        self.assertEqual(self.d.sent, sent)
        self.assertEqual(self.lua.value("phone.contacts[1].sent"), ["Push it, s'il te plaît"])
        self.assertIn("Push it, s'il te plaît", self.lua.value("screen_texts()"))
        self.assertEqual((self.r.state["taken"], self.lua.value("store.state.answers")), ([], []))
        self.r = self.relay()
        self.vise.restart()
        self.rounds()
        self.assertEqual(self.d.sent, sent)  # once

    def test_app_with_a_controller(self):
        self.with_window()
        self.open_app()
        self.lua.run('press("pad A") down["pad A"] = true press("pad A") down = {}')
        self.assertTrue(self.lua.value("keyboard.opened"))
        self.lua.run('screen = nil keyboard.opts.on_done("Go on")')
        self.rounds(4)
        self.assertEqual(self.d.sent, [("claude:code-dd", "Message from the GTA 6 phone: Go on")])

    def test_nothing_new_nothing_written(self):
        self.rounds()
        before = self.lua.value("writes")
        self.rounds()
        self.assertEqual(self.lua.value("writes"), before)

    def test_hostile_text(self):
        hostile = '"]] .. error("out") --[[ \\ \n\r\0 " é 🙂 %s ?'
        self.d.incoming.put(msg("m1", hostile))
        self.rounds()
        self.assertEqual(self.texts(), [" ".join(hostile.split())])

    def test_two_questions_from_one_agent(self):
        self.d.incoming.put(msg("m1"))
        self.d.incoming.put(msg("m2", "And then?\n1) Yes\n2) No"))
        self.d.incoming.put(msg("m3", "Hello", sender="codex:abc"))
        self.rounds()
        self.assertEqual(len(self.texts(1)), 1)
        self.assertEqual(self.texts(2), ["Hello"])
        self.lua.run("pick(1, 1)")
        self.rounds()
        self.assertEqual(self.texts(1)[-1], "And then?")
        self.lua.run("pick(1, 2)")
        self.rounds()
        self.assertEqual([b.split(": ")[-1] for _, b in self.d.sent], ["1) The tests", "2) No"])

    def test_game_closed_then_open(self):
        self.d.incoming.put(msg("m1"))
        self.assertFalse(self.r.step())
        self.r = self.relay()  # the relay restarts too
        self.assertTrue(self.rounds())
        self.assertEqual(len(self.texts()), 1)

    def test_question_comes_back_after_a_restart(self):
        self.d.incoming.put(msg("m1"))
        self.rounds()
        self.vise.restart()
        self.rounds()
        self.assertEqual(len(self.texts()), 1)
        self.lua.run("pick(1, 3)")
        self.rounds()
        self.assertEqual(len(self.d.sent), 1)

    def test_answer_then_restart_before_the_relay_reads(self):
        self.d.incoming.put(msg("m1"))
        self.rounds()
        self.lua.run("pick(1, 3)")
        self.vise.restart()
        self.vise.tick()
        self.assertEqual(self.lua.value("phone.contacts[1].replies"), [])  # it is not asked again
        self.rounds()
        self.assertTrue(self.d.sent[0][1].endswith("3) Stop here"))

    def talk(self, i=1):
        return self.lua.value(f"(function() local t = {{}} for _, m in ipairs(phone.contacts[{i}].thread) do "
                              "t[#t + 1] = (m.from == 'player' and '>' or '<') .. m.text end return t end)()")

    def test_conversations_come_back_after_a_restart(self):
        self.d.incoming.put(msg("m1", "Hello"))
        self.d.incoming.put(msg("m2", "Which one?\n1) A\n2) B"))
        self.d.incoming.put(msg("m3", "Hi", sender="codex:abc"))
        self.rounds()
        self.lua.run("local c = phone.contacts[1] c:send_reply(c.replies[2].id)")
        self.rounds()
        self.d.incoming.put(msg("m4", "And then?\n1) Yes\n2) No"))
        self.rounds()
        sent, before = list(self.d.sent), self.talk()
        self.assertEqual(before, ["<Hello", "<Which one?", ">2) B", "<And then?"])
        self.vise.restart()
        self.rounds()
        self.assertEqual(self.lua.value("#phone.contacts"), 2)
        self.assertEqual(self.talk(1), ["<Hi"])  # the newest conversation goes last, on top
        self.assertEqual(self.talk(2), before)  # the question is there once
        self.assertEqual(self.lua.value("phone.contacts[2].spec.name"), "Claude")
        self.assertEqual(self.d.sent, sent)
        self.assertEqual(self.lua.value("phone.banners"), [])
        self.lua.run("local c = phone.contacts[2] c:send_reply(c.replies[1].id)")
        self.vise.restart()
        self.rounds()
        self.assertEqual(self.talk(2), before + [">1) Yes"])
        self.assertTrue(self.d.sent[-1][1].endswith("1) Yes"))

    def test_open_reply_comes_back_without_its_choice(self):
        self.d.incoming.put(msg("m1", "Which one?\n1) A\n2) B"))
        self.rounds()
        self.lua.run("local c = phone.contacts[1] c:send_reply(c.replies[3].id) keyboard.opts.on_cancel()")
        self.rounds()
        self.lua.run("local c = phone.contacts[1] c:send_reply(c.replies[3].id) keyboard.opts.on_done('Both')")
        self.rounds()
        self.vise.restart()
        self.rounds()
        self.assertEqual(self.talk(), ["<Which one?", ">Both"])

    def test_only_the_last_texts_are_kept(self):
        for i in range(12):
            self.d.incoming.put(msg(f"m{i}", f"Text {i}"))
            self.rounds(1)
        for i in range(9):
            self.d.incoming.put(msg(f"n{i}", "Hi", sender=f"ext:{i}"))
            self.rounds(1)
        self.rounds()
        self.assertEqual(self.lua.value("(function() local n = 0 for _ in pairs(store.talks) do n = n + 1 end return n end)()"), 8)
        self.d.incoming.put(msg("m12", "Text 12"))
        self.rounds()
        self.vise.restart()
        self.rounds()
        self.assertEqual(self.lua.value("#phone.contacts"), 8)
        self.assertEqual(self.talk(8), [f"<Text {i}" for i in range(3, 13)])

    def test_long_messages_come_back_whole(self):
        words = [f"w{i}é" for i in range(420)]  # more than the 6 texts of the phone
        self.d.incoming.put(msg("m0", "é" * 200 + " and " + "à" * 130 + " end", sender="ext:other"))
        self.d.incoming.put(msg("m1", " ".join(words[:200]) + "\n\n" + " ".join(words[200:])))
        self.d.incoming.put(msg("m2", "ab " * 120 + "\nWhich one?\n1) A\n2) B"))
        self.rounds()
        long_word, before = self.talk(1), self.talk(2)
        for _ in range(2):
            self.vise.restart()
            self.rounds()
        self.assertEqual((self.talk(1), self.talk(2)), (long_word, before))
        self.assertEqual(len(self.lua.value("store.talks")[relay.contact_id("claude:code-dd")]["texts"]), 1)
        self.open_app()
        self.lua.run('press("ENTER")')
        self.read_pages()
        self.lua.run('press("UP") screen_texts() press("UP")')
        self.assertIn("w0é", self.words_with_accents(self.read_pages("UP")))
        pages = self.read_pages()
        self.assertEqual(self.words_with_accents(pages), words)
        self.assertIn("Which one?", " ".join(pages[-1]))

    def words_with_accents(self, pages):
        return list(dict.fromkeys(re.findall(r"w\d+é", " ".join(" ".join(page) for page in pages))))

    def test_conversations_fit_in_the_storage(self):
        for i in range(8):
            for n in range(3):
                self.d.incoming.put(msg(f"m{i}-{n}", f"{i} " + "é" * 100 + " word" * 1500, sender=f"ext:{i}"))
                self.rounds(1)
        self.rounds()
        talks = self.lua.value("store.talks")
        self.assertIn(relay.contact_id("ext:7"), talks)
        self.assertLess(len(json.dumps(talks, ensure_ascii=False).encode("utf-8")), 50000)
        self.vise.restart()
        self.rounds()
        self.assertEqual(self.lua.value("#phone.contacts"), len(talks))

    def test_no_tick_does_too_much(self):
        """The long message that stopped the mod in the game, after a full conversation."""
        self.d.live["codex:abc"] = ("Mnemos", "wakes on message")
        self.icons["claude"] = "angelia_claude_1.png"
        self.lua.run(COUNT_STEPS)

        def light(what):
            self.assertLess(self.lua.value("most_steps"), 40000, what + ", " + self.lua.value("steps_in"))
            self.lua.run("most_steps = 0")
        for i in range(12):
            self.d.incoming.put(msg(f"m{i}", f"{i} " + "some words " * 20))
        self.rounds()
        light("short texts")
        self.d.incoming.put(msg("long", "Start. " + "With C:/a/path/" + "that/is/long/" * 9 + " and " + "some more words " * 85
                                + "\nIs it all?\n1) Yes\n2) No"))
        self.rounds()
        light("a long message arrives")
        self.open_app()
        self.lua.run('press("ENTER")')
        self.read_pages()
        light("reading it")
        self.lua.run('press("UP") screen_texts() press("UP")')
        self.read_pages("UP")
        light("going back up")
        self.lua.run('press("ENTER") screen_texts() press("ENTER")')  # the question is answered
        self.rounds()
        self.assertEqual(len(self.d.sent), 1)
        for i in range(10):
            self.d.incoming.put(msg(f"huge{i}", f"{i} " + "é à " * 2600,
                                sender=("claude:code-dd", "claude:other_one", "codex:abc")[i % 3]))
        self.rounds()
        light("huge messages arrive")
        read = 0
        self.lua.run('press("BACKSPACE") screen_texts()')
        for down in range(1, len(self.r.agents) + 1):
            self.lua.run('press("ENTER")')
            for key in ("DOWN", "DOWN", "ENTER", "UP", "UP", "UP"):
                read += "é à é à" in " ".join(self.lua.value("screen_texts()"))
                self.lua.run(f'press("{key}")')
            self.assertIn("Backspace: back", self.lua.value("screen_texts()"))
            light("reading huge messages")
            self.lua.run('press("BACKSPACE") screen_texts() ' + 'press("DOWN") ' * down + "screen_texts()")
        self.assertGreater(read, 10)
        self.vise.restart()
        self.lua.run(COUNT_STEPS)
        self.rounds()
        light("after a restart")

    def test_conversations_wait_for_the_phone(self):
        self.d.incoming.put(msg("m1", "Hello"))
        self.rounds()
        for tries, late in ((3, True), (25, False)):
            with self.subTest(late=late):
                self.vise.restart()
                self.lua.run("""local make = require
                    function require(name)
                        local lib = make(name)
                        if name ~= "phone_comms" then return lib end
                        local contact = lib.contact
                        lib.contact = function(spec) local c = contact(spec) c.native_id = ready and 7000 or nil return c end
                        return lib
                    end
                    ready = false""")
                with open(os.path.join(ROOT, "game", "angelia.luau"), encoding="utf-8") as f:
                    self.lua.run(f.read())
                self.vise.tick()
                self.vise.tick()
                self.assertEqual(self.talk(), [])
                if late:
                    self.lua.run("phone.contacts[1].native_id = 7000")
                self.rounds(tries)
                self.assertEqual(self.talk(), ["<Hello"])

    def test_start_over_forgets_the_conversations(self):
        self.d.incoming.put(msg("m1", "Hello"))
        self.rounds()
        self.r = self.relay()
        self.r.clear()
        self.rounds()
        self.assertEqual(self.lua.value("store.talks"), [])
        self.vise.restart()
        self.rounds()
        self.assertEqual(self.lua.value("#phone.contacts"), 0)

    def test_closed_session(self):
        self.d.incoming.put(msg("m1"))
        self.rounds()
        self.d.closed = True
        self.lua.run("pick(1, 1)")
        self.rounds()
        self.assertIn("asleep", self.texts()[-1])
        # The answer is kept, also when the relay restarts, and leaves once.
        self.r = self.relay()
        self.rounds()
        self.assertEqual((self.d.sent, len(self.r.state["held"])), ([], 1))
        self.assertEqual(sum("asleep" in text for text in self.texts()), 1)
        self.d.closed, self.r.retried = False, None
        self.rounds()
        self.assertTrue(self.d.sent[0][1].endswith("1) The tests"))
        self.assertEqual((len(self.d.sent), self.r.state["held"]), (1, []))

    def test_session_that_never_comes_back(self):
        self.d.incoming.put(msg("m1"))
        self.rounds()
        self.d.closed = True
        self.lua.run("pick(1, 1)")
        self.rounds()
        self.r.state["held"][0]["since"] -= relay.HOLD_SECONDS
        self.r.retried = None
        self.rounds()
        self.assertIn("did not come back", self.texts()[-1])
        self.assertEqual(self.r.state["held"], [])

    def test_closed_session_of_another_kind(self):
        self.d.incoming.put(msg("m1", sender="codex:abc"))
        self.rounds()
        self.d.closed = True
        self.lua.run("pick(1, 1)")
        self.rounds()
        self.assertIn("not delivered", self.texts()[-1])

    def test_sleeping_session_stays_in_the_app(self):
        self.rounds()
        self.open_app()
        self.rounds()
        self.assertIn("claude:other_one", [a["address"] for a in self.r.agents])
        del self.d.live["claude:other_one"]
        self.r.listed = None
        self.rounds()
        self.assertEqual({a["address"]: a["status"] for a in self.r.agents}["claude:other_one"], "asleep")

    def test_delivered_then_read(self):
        def shown():
            texts = self.lua.value("screen_texts()")
            return [mark for mark in ("Delivered", "Read") if mark in texts]
        self.with_window()
        self.open_app()
        self.lua.run('press("ENTER") press("ENTER") tick(0.02)')
        self.rounds()
        self.assertEqual(shown(), [])
        self.windows[0].reply = "hello"
        self.rounds(6)
        self.assertEqual(shown(), ["Delivered"])
        self.read.add("id1")
        self.rounds()
        self.assertEqual(shown(), ["Read"])
        self.r = self.relay()  # it is kept
        self.rounds()
        self.assertEqual(shown(), ["Read"])
        self.d.incoming.put(msg("m1"))  # the answer says it all
        self.rounds()
        self.assertEqual(shown(), [])
        self.lua.run('press("ENTER") tick(0.02)')
        self.rounds(6)
        self.assertEqual(len(self.d.sent), 2)
        self.assertEqual(shown(), ["Delivered"])

    def test_names_a_session_no_longer_has(self):
        """What VS Code does: a session is "project-df" until its first message names it, and
        another one opens ahead of time and is never used."""
        def listed():
            self.r.listed = None
            self.rounds()
            return {a["address"]: a["status"] for a in self.r.agents if "code-dd" not in a["address"]}
        self.d.live = {"claude:code-dd": ("Mnemos", "wakes on message"), "claude:project-df": ("project", "wakes on message"),
                       "claude:project-13": ("project", "wakes on message")}
        self.numbers, self.unused = {"code_dd": "s1", "project_df": "s3", "project_13": "s4"}, {"s4"}
        self.open_app()
        self.assertEqual(listed(), {"claude:project-df": "idle", "claude:project-13": "idle"})
        del self.d.live["claude:project-df"], self.d.live["claude:project-13"]
        self.d.live["claude:My_session"] = ("project", "wakes on message")
        self.numbers = {"code_dd": "s1", "my_session": "s3"}
        self.assertEqual(listed(), {"claude:My_session": "idle"})
        self.archived.add("my_session")
        self.assertEqual(listed(), {})
        self.archived.clear()
        del self.d.live["claude:My_session"]  # closed: it sleeps, under its last name
        self.numbers = {"code_dd": "s1"}
        self.assertEqual(listed(), {"claude:My_session": "asleep"})

    def test_phone_refuses(self):
        self.lua.run("phone.refuse = true")
        self.d.incoming.put(msg("m1"))
        self.rounds()
        self.assertIn("refused", self.d.sent[0][1])

    def test_too_many_choices(self):
        self.d.incoming.put(msg("m1", "Which one?\n" + "\n".join(f"{i}) x" for i in range(1, 9))))
        self.r.step()
        self.assertIn("at most 7 choices", self.d.sent[0][1])

    @unittest.skipUnless(os.path.isfile(BRIDGE), "no Diaulos")
    def test_with_the_real_diaulos(self):
        env = dict(os.environ, AGENT_BRIDGE_HOME=os.path.join(self.folder, "bridge"))
        log = open(os.path.join(self.folder, "log.txt"), "w+", encoding="utf-8")
        self.addCleanup(log.close)
        p = subprocess.Popen([sys.executable, "-u", os.path.join(ROOT, "relay", "relay.py"),
                              self.folder, "--diaulos", BRIDGE,
                              "--state", os.path.join(self.folder, "s.json")],
                             env=env, stdout=log, stderr=log)
        try:
            # A second program listens on ext:test: `send` only writes to a known address.
            agent = subprocess.Popen([sys.executable, "-u", BRIDGE, "watch", "ext:test", "--json"],
                                     env=env, stdout=subprocess.PIPE, encoding="utf-8")
            try:
                for _ in range(40):
                    time.sleep(0.5)
                    sent = subprocess.run([sys.executable, BRIDGE, "send", "ext:gta", "-", "--from", "ext:test"],
                                          input=QUESTION, env=env, encoding="utf-8", capture_output=True)
                    if sent.returncode == 0:
                        break
                self.assertEqual(sent.returncode, 0, sent.stderr)
                for _ in range(40):
                    time.sleep(0.5)
                    self.vise.tick()
                    if self.lua.value("#phone.contacts"):
                        break
                self.lua.run("pick(1, 1)")
                self.vise.tick()
                received = json.loads(agent.stdout.readline())
                self.assertEqual(received["from"], "ext:gta")
                self.assertTrue(received["body"].endswith("1) The tests"))
            finally:
                agent.kill()
                agent.wait()
                agent.stdout.close()
        finally:
            # On Windows, stopping the relay does not tell its child: stop both.
            if os.name == "nt":
                subprocess.run(["taskkill", "/PID", str(p.pid), "/T", "/F"], capture_output=True)
            else:
                p.terminate()
            p.wait()


if __name__ == "__main__":
    unittest.main()
