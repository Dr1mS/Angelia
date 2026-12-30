--!nonstrict
-- Angelia: a question from an agent (Claude Code, Codex...) becomes a text message with
-- replies on the in-game phone. An app on its home screen lists the agents, and writes to them.
--
-- A script can neither read a file nor open a port, so it talks to the relay
-- (relay/relay.py) through what VISE already does:
--
--   relay to game: the relay writes angelia_inbox.luau next to this file. VISE hot-reloads
--                  it, and it offers its messages as "angelia.inbox".
--   game to relay: vise.storage, which VISE saves to .data/angelia.json.
--
-- The inbox holds everything unfinished. A message that leaves it is forgotten here too.
--
-- The code sticks to what Luau and Lua 5.4 share (no types, no +=, no continue): the tests
-- run it outside the game.

local PhoneComms = require("phone_comms")
local UI = require("ui_kit")

local POLL_SECONDS = 0.5 -- time between two looks at the inbox
local BANNER_SECONDS = 6 -- between two banners; the phone shows one for 4 seconds
local ICON_TRIES = 20 -- the picture store is not ready on the first ticks
local OPEN_REPLY = 0 -- reply number of "Something else..."
local OPEN_REPLY_MAX = 200 -- bytes; the phone takes 240
local LEAVING_SECONDS = 0.4 -- how long the key that closed the app is still kept from the phone
local FIELD_BYTES = 45 -- what fits in the keyboard's field
local CALM_SECONDS = 8 -- without a mission, a scene or the police, before the player is free again

-- The game's own actions, by name hash: the ones VISE's menu switches off while it is open.
local GAME_ACTIONS = {
    0x911CB09E, -- game_menu_up
    0x4403F97F, -- game_menu_down
    0xAD7FCC5B, -- game_menu_left
    0x65F9EC5B, -- game_menu_right
    0x43DBF61F, -- game_menu_accept
    0x308588E6, -- game_menu_cancel
    0xFBD7B3E6, -- game_menu_option
    0xCBD5B26E, -- game_menu_tab_left
    0x110AD1D2, -- game_menu_tab_right
    0x6319DB71, -- frontend_up
    0x05CA7C52, -- frontend_down
    0xA65EBAB4, -- frontend_left
    0xDEB34313, -- frontend_right
    0xC7B5340A, -- frontend_accept
    0x156F7119, -- frontend_cancel
    0x6DB8C62F, -- frontend_x
    0x7C0162C0, -- frontend_y
    0x4CF871D0, -- phone
    0xDD833287, -- cellphone_cancel
    0x580C4473, -- hud_special
    0xCEE12B50, -- special_ability
    0xD9D0E1C0, -- jump
    0x8FFC75D6, -- sprint
    0xCEFD9220, -- enter
    0xFEFAB9B4, -- veh_exit
    0x07CE1E61, -- attack
    0xF84FA74F, -- aim
    0x215BD5F2, -- melee_attack_light
    0x72C288E6, -- melee_attack_heavy
    0xE30CD707, -- reload
    0xAC4BD4F1, -- open_wheel_menu
    0xB73BCA77, -- context
    0xD51B784F, -- context_y
    0xDE794E3E, -- cover
    0xF4330038, -- veh_attack
    0xD7CAFCEF, -- veh_aim
    0x63A0D258, -- veh_horn
    0x65D24C98, -- veh_handbrake
    0x4D8FB4C1, -- move_lr
    0xFDA83190, -- move_ud
    0x8FD015D8, -- move_up_only
    0xD27782E3, -- move_down_only
    0x7065027D, -- move_left_only
    0xB4E465B4, -- move_right_only
    0xDB096B85, -- duck
    0x06052D11, -- dive
    0xA987235F, -- look_lr
    0xD2047988, -- look_ud
    0x9959A6F0, -- look_behind
    0x7F8D09B8, -- next_camera
    0xF1E2852C, -- veh_move_lr
    0x8A81C00C, -- veh_move_ud
    0x9DF54706, -- veh_move_left_only
    0x97A8FD98, -- veh_move_right_only
    0x5B9FD4E2, -- veh_accelerate
    0x6E1F639B, -- veh_brake
    0xF1C341BA, -- veh_attack2
    0x27AD4433, -- veh_passenger_attack
    0xEE2804D0, -- veh_passenger_aim
    0xF1301666, -- veh_headlight
    0x22E0F7E7, -- veh_next_radio
    0x9785CE13, -- veh_prev_radio
    0x080B8809, -- select_weapon
    0xDD1F39CD, -- weapon_wheel_ud
    0xD14898A0, -- weapon_wheel_lr
    0xC70843F0, -- weapon_wheel_next
    0x8601EC91, -- weapon_wheel_prev
    0xD0842EDF, -- select_next_weapon
    0xF78D7337, -- select_prev_weapon
    0x9469BE68, -- draw_weapon
    0x0283C582, -- attack2
    0xB2F377E8, -- melee_attack
    0xB5EEEFB7, -- melee_block
    0x1BFC061D, -- melee_attack_alternate
    0x972F8D1E, -- character_wheel
    0x889A626F, -- veh_select_next_weapon
    0x0C97BAC7, -- veh_select_prev_weapon
    0xF19BE385, -- context_secondary
    0xD82E0BD2, -- frontend_pause
    0x4A903C11, -- frontend_pause_alternate
    0x8CFFE0A1, -- frontend_nav_up
    0x78114AB3, -- frontend_nav_down
    0x877F1027, -- frontend_nav_left
    0x08BD758C, -- frontend_nav_right
    0xD2EE3B1E, -- cellphone_up
    0x82196002, -- cellphone_down
    0x3ABBE990, -- cellphone_left
    0xD25EFDCD, -- cellphone_right
    0xDC264018, -- cellphone_select
    0xD2C28BB4, -- cellphone_option
    0xBE354011, -- cellphone_extra_option
    0xCB4E1798, -- cellphone_scroll_forward
    0x47CD0F3B, -- cellphone_scroll_backward
}

local APP_ID = "angelia"
local APP_KIND = 1634625388 -- names this app to the phone while its screen is open
local WRITE = "to:" -- starts the key of a text the player writes first
local STATUS = { -- what the relay knows of an agent: words, and the color of its dot
    question = { "Waiting for your answer", { 217, 119, 87 } },
    busy = { "Working", { 92, 200, 120 } },
    idle = { "Ready", { 115, 158, 242 } },
    asleep = { "Asleep, a message wakes it", { 128, 120, 140 } },
}

local contacts = {} -- contact id -> { handle, name, icon, question = the message waiting, or nil }
local inbox_seen -- number of the last inbox read
local results = {} -- message id -> "ok" or "refused"
local answers = {} -- message id -> reply number, or text. "to:<contact id>:<n>" -> text
local asking = {} -- message id, or "to:<contact id>" -> number of the request, while the
-- relay's window is open
local requests = 0
local has_window = false -- whether the relay can open that window
local keys = {} -- what the player's keyboard types: key -> { plain, shifted }
local typing -- while the keyboard is open: a function that gives up
-- The player's whole keyboard: keys = { { code, plain, shifted, with AltGr }, ... }, and what its
-- dead keys give: accents = { [accent] = { [letter] = the letter with it } }
local layout = { keys = {}, accents = {} }
local writing -- while a text is typed on the phone: { text, finish, back = close the app after it }
local ui_seconds = 0 -- how long the kit still runs after its keyboard closed
local icons = {} -- picture file -> its key, or false when the game refuses it
local icon_tries = {} -- picture file -> how many times it was asked for
local agents = {} -- what the app lists: { contact = { id, name, subtitle, icon }, status }
local cleared = 0 -- how many times the relay asked to start over
local player = { busy = false, scene = false, idle = false, calm = 0 } -- busy: the banners wait
local app = { open = false, selected = 1, wait = 0, leaving = 0 } -- the app: tile, agent = the contact id shown, or nil

-- An answer the relay has not read yet survives a restart of the game.
local saved = vise.storage.get("state")
if type(saved) == "table" and type(saved.answers) == "table" then
    for id, answer in pairs(saved.answers) do
        answers[id] = answer
    end
end

if type(saved) == "table" and type(saved.cleared) == "number" then
    cleared = saved.cleared
end

-- What was announced before a reload of this file, or a restart of the game, comes back silently.
local announced = {}
if type(saved) == "table" and type(saved.results) == "table" then
    for id, result in pairs(saved.results) do
        announced[id] = result == "ok"
    end
end

-- The last texts of each conversation: VISE forgets them, and the contacts, with the game.
-- They stay on this PC. contact id -> { name, subtitle, icon, turn, texts = { "<the agent's", ">the player's" } }
local talks = {}
local saved_talks = vise.storage.get("talks")
for id, talk in pairs(type(saved_talks) == "table" and saved_talks or {}) do
    if type(id) == "string" and type(talk) == "table" and type(talk.name) == "string"
        and type(talk.turn) == "number" and type(talk.texts) == "table" then
        talks[id] = talk
    end
end
local restoring = 0 -- how many times the phone was asked to take them back, or nil once it is done

-- What the player chose in the app. The first value is the one of a new installation.
local CHOICES = {
    { key = "pets", label = "Pets on the screen", { "off", "Off" }, { "news", "For news" }, { "work", "At work" },
        { "all", "Always" } },
    { key = "place", label = "Their place", { "bottom right", "Bottom right" }, { "bottom left", "Bottom left" },
        { "top left", "Top left" }, { "top right", "Top right" }, { "own", "Your own" } },
    { key = "size", label = "Their size", { 1, "Medium" }, { 1.4, "Large" }, { 0.7, "Small" } },
    { key = "doing", label = "Show what agents do", { "app", "In the app" }, { "all", "Everywhere" }, { "off", "Off" } },
    { key = "quiet", label = "Quiet in missions", { true, "On" }, { false, "Off" } },
    { key = "typing", label = "Type your texts", { "window", "In a window" }, { "phone", "On the phone" } },
}
local settings = {}
local function chosen_value(choice) -- its place in the list
    for i, value in ipairs(choice) do
        if value[1] == settings[choice.key] then
            return i
        end
    end
    return 1
end
local kept_settings = vise.storage.get("settings")
kept_settings = type(kept_settings) == "table" and kept_settings or {}
for _, choice in ipairs(CHOICES) do
    settings[choice.key] = kept_settings[choice.key]
    settings[choice.key] = choice[chosen_value(choice)][1]
end
-- Where the player put the pets, as parts of the screen: the feet of the one nearest to the side.
for axis, usual in pairs({ x = 0.96, y = 0.97 }) do
    local kept = kept_settings[axis]
    settings[axis] = type(kept) == "number" and kept >= 0 and kept <= 1 and kept or usual
end

local function publish()
    vise.storage.set("state", { inbox = inbox_seen, results = results, answers = answers, asking = asking, app = app.open,
        cleared = cleared, player = player.busy and "busy" or "free", pets = settings.pets ~= "off" })
end

local function change_setting(choice)
    settings[choice.key] = choice[chosen_value(choice) % #choice + 1][1]
    vise.storage.set("settings", settings)
    publish()
end

---------------------------------------------------------------- icon

-- True once the picture is settled: loaded, or refused for good. The relay gives each
-- picture its own file name, because VISE never reads a file again.
local function icon_ready(file)
    if icons[file] ~= nil then
        return true
    end
    icon_tries[file] = (icon_tries[file] or 0) + 1
    local ok, key, why = pcall(vise.gameui.picture_load, file)
    if ok and type(key) == "string" then
        icons[file] = key
    elseif icon_tries[file] < ICON_TRIES then
        return false
    else
        icons[file] = false
        vise.log("angelia: no contact icon: " .. tostring(why or key))
    end
    return true
end

local function icons_ready(inbox)
    local ready = icon_ready(inbox.app_icon)
    for _, list in ipairs({ inbox.messages, inbox.agents }) do
        for _, item in ipairs(list) do
            ready = icon_ready(item.contact.icon) and ready
        end
    end
    return ready
end

---------------------------------------------------------------- the player

local failed = {} -- native name -> true, to log it once

-- Whether the call worked, and what it returned.
local function native(name, signature, ...)
    local ok, value = pcall(vise.native.call, name, signature, ...)
    if not ok and not failed[name] then
        failed[name] = true
        vise.log("angelia: " .. name .. ": " .. tostring(value))
    end
    return ok, value
end

-- What keeps the player busy, for the log: the relay only gets "busy" or "free".
local function occupation()
    local ok, on = native("ANIMSCENE::_IS_CUTSCENE_PLAYING", "->b")
    if ok and on == true then
        return "scene"
    end
    ok, on = native("VISE::_IS_MISSION_ACTIVE", "->b")
    if ok and on == true then
        return "mission"
    end
    local known, ped = native("PLAYER::PLAYER_PED_ID", "->h")
    if known and type(ped) == "string" and vise.native.handle_valid(ped) then
        local read, stars = native("PLAYER::GET_PLAYER_WANTED_LEVEL", "h->i32", ped)
        if read and type(stars) == "number" and stars > 0 then
            return "police"
        end
    end
    return nil
end

local function watch_player(seconds)
    local why = occupation()
    player.scene = why == "scene"
    -- The game hides its own display when nobody plays and its camera wanders.
    local ok, idle = native("CAMERA::IS_CINEMATIC_IDLE_CAM_RENDERING", "->b")
    player.idle = ok and idle == true
    if not settings.quiet and not player.scene then
        why = nil
    end
    player.calm = why == nil and player.calm + seconds or 0
    local busy = why ~= nil or (player.busy and player.calm < CALM_SECONDS)
    if busy ~= player.busy then
        player.busy = busy
        vise.log("angelia: player " .. (busy and "busy, " .. why or "free"))
        publish()
    end
end

---------------------------------------------------------------- open reply

-- The kit types one key at a time and knows the US layout. The relay sends what each key
-- gives on the player's own keyboard, so an AZERTY one types its accents.
local function typed(key)
    local pair = keys[key]
    if pair ~= nil and vise.input.is_down(key) then
        local char = pair[vise.input.is_down("SHIFT") and 2 or 1]
        if char ~= nil and char ~= "" then
            return char
        end
    end
    return key
end

-- True on a byte that continues a UTF-8 character.
local function continues(text, at)
    local byte = string.byte(text, at)
    return byte ~= nil and byte >= 0x80 and byte < 0xC0
end

local function without_last_char(text)
    local cut = #text
    while continues(text, cut) do
        cut = cut - 1
    end
    return string.sub(text, 1, cut - 1)
end

local function ending(text, size)
    local from = math.max(#text - size + 1, 1)
    while continues(text, from) do
        from = from + 1
    end
    return string.sub(text, from)
end

-- Lasts one frame: if this script stops, the game has its controls back at once.
local function block_game()
    for _, action in ipairs(GAME_ACTIONS) do
        pcall(vise.native.call, "PAD::DISABLE_CONTROL_ACTION", "i32,u32,b->", 0, action, true)
        pcall(vise.native.call, "PAD::DISABLE_CONTROL_ACTION", "i32,u32,b->", 2, action, true)
    end
end

-- The phone's screens get their presses from a queue that blocking the controls does not stop:
-- without this, the home behind the app takes the same "back" and closes. Takes them off the
-- queue, and returns the last one: "accept", "back" or nil. (Learned from VIPhoneApp.)
local PHONE_EVENTS = 0xC44A10D7
local PRESSES = { [0xE15DE0A1] = "accept", [0xDE4D21CB] = "back", [0x728E4B44] = "back" }
local function take_presses()
    local press = nil
    for _ = 1, 8 do
        local ok, waiting = native("UIEVENTS::EVENTS_UI_IS_PENDING", "u32->b", PHONE_EVENTS)
        if not ok or not waiting then
            break
        end
        local event = buffer.create(128)
        local read, got = native("UIEVENTS::EVENTS_UI_PEEK_MESSAGE", "u32,buf->b", PHONE_EVENTS, event)
        local this = read and got and PRESSES[buffer.readu32(event, 8)]
        if not this or not native("UIEVENTS::EVENTS_UI_POP_MESSAGE", "u32->", PHONE_EVENTS) then
            break -- a move of the focus, say: the phone needs it
        end
        press = this
        vise.log("angelia: kept a press from the phone, " .. press)
    end
    return press
end

-- The key that closed the keyboard must not reach the game either.
local function closing_key_held()
    return vise.input.is_down("ESCAPE") or UI.input.held("accept") or UI.input.held("back") or UI.input.held("extra")
end

-- Runs the kit while something of ours needs it. False when it rests.
local function run_keyboard(dt)
    if typing == nil and ui_seconds <= 0 and not app.open then
        return false
    end
    ui_seconds = math.max(ui_seconds - dt, 0)
    UI.tick(dt)
    if typing ~= nil and not UI.busy() then
        typing() -- another script took the screen
    end
    if typing ~= nil or ui_seconds > 1.2 or (ui_seconds > 0 and closing_key_held()) then
        block_game()
        if not app.open then
            take_presses() -- the conversation behind the keyboard
        end
    end
    return true
end

-- The kit writes the keyboard's buttons at the bottom right of the screen, on top of the
-- game's own ones while the phone is out. Write them in the panel instead, made a bit taller.
local function keyboard_hints(rows)
    local w, h = 10 * 88 + 9 * 10 + 80, 210 + rows * 70 -- the kit's panel
    local right, bottom = (UI.width() + w) / 2, (UI.height() + h) / 2
    UI.draw.rect(right - w, bottom, w, 40, { 32, 32, 44, 0.92 })
    UI.hints({ { "accept", "Type" }, { "alt", "Delete" }, { "extra", "Done" }, { "back", "Cancel" } },
        right - 40, bottom - 9)
end

local function open_keyboard(name, on_text, on_cancel)
    local function close(finish, text)
        typing = nil
        ui_seconds = 1.5
        finish(text)
    end
    typing = function()
        close(on_cancel)
    end
    local keyboard = UI.keyboard({
        title = "Reply to " .. name,
        max = OPEN_REPLY_MAX,
        on_done = function(value)
            local text = string.match(value, "^%s*(.-)%s*$")
            if text == "" then
                close(on_cancel)
            else
                close(on_text, text)
            end
        end,
        on_cancel = function()
            close(on_cancel)
        end,
    })
    -- The kit capitalizes every word. A sentence only needs its first letter.
    function keyboard.type(self, key)
        local char = typed(key)
        if self.shift or self.value == "" then
            char = string.upper(char)
        end
        self.shift = false
        if #self.value + #char <= self.max then
            self.value = self.value .. char
        end
    end
    function keyboard.delete(self)
        self.value = without_last_char(self.value)
    end
    -- The kit draws the whole value on one line: a long one would leave the screen. Show
    -- its end, and keep the real length in the counter.
    local draw = keyboard.draw
    function keyboard.draw(self, on_top)
        local value, write = self.value, UI.text
        self.value = ending(value, FIELD_BYTES)
        local wrong = #self.value .. " / " .. self.max
        UI.text = function(text, ...)
            return write(text == wrong and (#value .. " / " .. self.max) or text, ...)
        end
        local ok, err = pcall(draw, self, false)
        self.value, UI.text = value, write
        if ok and on_top then
            ok, err = pcall(keyboard_hints, #self.rows)
        end
        if not ok then
            error(err, 0)
        end
    end
    keyboard:open()
end

---------------------------------------------------------------- messages

-- What comes back after a restart. VISE keeps 64 KB for each script.
local KEPT_TALKS, KEPT_BYTES = 8, 40000
local TALK_TEXTS = 10 -- in each conversation, as the phone counts them
local TEXT_BYTES, TEXT_PARTS = 240, 6 -- what the phone takes: MAX_TEXT and MAX_PARTS in relay.py

-- The text within `size` bytes, without breaking a character.
local function starting(text, size)
    while size < #text and continues(text, size + 1) do
        size = size - 1
    end
    return string.sub(text, 1, size)
end

-- A whole message in the texts the phone takes, as split_texts does in relay.py.
local function texts_for_phone(text)
    if #text <= TEXT_BYTES then
        return { text }
    end
    local parts, part = {}, ""
    for word in string.gmatch(text, "[^ \t\r\n]+") do
        if #word > TEXT_BYTES then
            word = starting(word, TEXT_BYTES - 3) .. "…"
        end
        local longer = part == "" and word or part .. " " .. word
        if #longer > TEXT_BYTES then
            table.insert(parts, part)
            if #parts == TEXT_PARTS then
                parts[TEXT_PARTS] = starting(part, TEXT_BYTES - 4) .. " …"
                return parts
            end
            part = word
        else
            part = longer
        end
    end
    table.insert(parts, part)
    return parts
end

local function reply_options(message)
    local options = {}
    for i, label in ipairs(message.choices) do
        table.insert(options, { id = message.id .. ":" .. tostring(i), label = label })
    end
    table.insert(options, { id = message.id .. ":" .. tostring(OPEN_REPLY), label = message.open_reply })
    return options
end

local function answer(message, value)
    answers[message.id] = value
    publish()
    vise.log("angelia: message " .. message.id .. " answered")
end

-- The phone holds 16 texts in a conversation. Past that, VISE shows the newest one in place of
-- the others: before it is full, start the conversation again with its last texts.
local PHONE_TEXTS = 16
local KEPT_TEXTS = 6
local ANSWER_TEXTS = 2 -- "Write a reply...", then what the player wrote
local function make_room(contact, coming)
    local talk = contact.handle:get_thread()
    local id, total = contact.handle.native_id, #talk > 0 and talk[#talk].id or 0
    if contact.question ~= nil then
        coming = coming + ANSWER_TEXTS
    end
    -- Rather while the phone is away: a conversation on the screen would stop following.
    local limit = vise.gameui.phone.is_open() and PHONE_TEXTS or PHONE_TEXTS - ANSWER_TEXTS
    if type(id) ~= "number" or total - (contact.gone or 0) + coming <= limit then
        return
    end
    if not native("VISE::_SMS_CLEAR_THREAD", "u32->b", id) then
        return
    end
    local kept = math.clamp(PHONE_TEXTS - coming, 0, math.min(KEPT_TEXTS, #talk))
    for i = #talk - kept + 1, #talk do
        local sent = talk[i].from == "player" and 1 or 0
        native("VISE::_SMS_SEND", "u32,buf,i32,u32->u32", id, buffer.fromstring(talk[i].text .. "\0"), sent, 0)
    end
    if contact.question ~= nil then
        local labels = {}
        for _, option in ipairs(reply_options(contact.question)) do
            table.insert(labels, option.label)
        end
        native("VISE::_SMS_SET_REPLIES", "u32,buf->i32", id, buffer.fromstring(table.concat(labels, "\n") .. "\0"))
    end
    contact.gone = total - kept
end

-- A long message is several texts on the phone, and only one in the app. For the id of a text:
-- the message it is a part of, or false for a text the app does not show.
local function note_last(contact, whole)
    local talk, known = contact.handle:get_thread(), {}
    for _, said in ipairs(talk) do
        known[said.id] = contact.parts and contact.parts[said.id]
    end
    if #talk > 0 then
        known[talk[#talk].id] = whole
    end
    contact.parts = known
end

-- The conversation as the app shows it: { id, text, mine }, from the oldest.
local function talk_of(contact)
    local bubbles, last_whole = {}, nil
    for _, said in ipairs(contact and contact.handle:get_thread() or {}) do
        local mine, whole = said.from == "player", nil
        if contact.parts ~= nil then
            whole = contact.parts[said.id]
        end
        local hidden = whole == false or mine and said.text == contact.open_reply
        if not hidden and (whole == nil or whole ~= last_whole) then
            table.insert(bubbles, { id = said.id, text = whole and whole.text or said.text, mine = mine })
        end
        last_whole = whole or nil
    end
    return bubbles
end

-- A question still waiting is left out: it comes back with the inbox.
local function remember(contact)
    local texts, asked = {}, contact.question ~= nil and contact.asked
    for _, said in ipairs(talk_of(contact)) do
        if not asked or said.id < asked[1] or said.id > asked[2] then
            table.insert(texts, (said.mine and ">" or "<") .. said.text)
        end
    end
    if #texts == 0 then
        return
    end
    local spec, last = contact.spec, 0
    local first, room = #texts + 1, TALK_TEXTS
    while first > 1 do
        room = room - #texts_for_phone(texts[first - 1])
        if room < 0 then
            break
        end
        first = first - 1
    end
    for _, other in pairs(talks) do
        last = math.max(last, other.turn)
    end
    talks[spec.id] = { name = spec.name, subtitle = spec.subtitle, icon = spec.icon, turn = last + 1,
        texts = table.move(texts, first, #texts, 1, {}) }
    local ids, bytes = {}, 0
    for id in pairs(talks) do
        table.insert(ids, id)
    end
    table.sort(ids, function(a, b)
        return talks[a].turn > talks[b].turn
    end)
    for i, id in ipairs(ids) do -- from the newest
        for _, text in ipairs(talks[id].texts) do
            bytes = bytes + #text
        end
        if i > KEPT_TALKS or i > 1 and bytes > KEPT_BYTES then
            talks[id] = nil
        end
    end
    vise.storage.set("talks", talks)
end

local function last_id(contact)
    local talk = contact.handle:get_thread()
    return #talk > 0 and talk[#talk].id or 0
end

local function finish_open_reply(contact, message, text)
    make_room(contact, 1)
    if text == "" then
        -- The phone dropped the replies when one was picked: ask again.
        contact.handle:send_text(message.texts[#message.texts], { silent = true, replies = reply_options(message) })
        note_last(contact, false)
        contact.asked[2] = last_id(contact)
        return
    end
    contact.question = nil
    contact.handle:send_reply(text)
    remember(contact)
    answer(message, text)
end

local write_on_phone, run_writing, tell_writing -- further down

-- Ask the player for a text: `finish` gets "" when they give up.
-- A controller types on the screen. A keyboard types in the relay's window: here, its keys
-- would also reach the overlays of the game. The player can still prefer the phone.
local function write_text(key, spec, finish)
    -- With Enter down too, it is a launcher that turns the keyboard into a controller.
    local has_pad = vise.input.pad_is_down("A") and not vise.input.is_down("ENTER")
    if not has_pad and settings.typing == "phone" and write_on_phone(spec.id, finish) then
        return
    end
    if has_window and not has_pad then
        requests = requests + 1
        asking[key] = requests
        publish()
        return
    end
    open_keyboard(spec.name, finish, function()
        finish("")
    end)
end

local function on_reply(contact, reply_id)
    local message = contact.question
    -- A choice is "<message>:<number>". The text of an open reply comes here too, once sent.
    local id, number = string.match(reply_id, "^(.+):(%d+)$")
    if message == nil or id ~= message.id then
        return
    end
    number = tonumber(number)
    if number ~= OPEN_REPLY then
        contact.question = nil
        remember(contact)
        answer(message, number)
        return
    end
    write_text(message.id, contact.spec, function(text)
        finish_open_reply(contact, message, text)
    end)
end

local function contact_for(spec)
    local contact = contacts[spec.id] or {}
    if contact.handle ~= nil and contact.name == spec.name and contact.icon == spec.icon then
        return contact
    end
    -- With a known id, this updates the contact and keeps its conversation.
    local handle = PhoneComms.contact({
        id = spec.id,
        name = spec.name,
        subtitle = spec.subtitle,
        avatar = icons[spec.icon] or nil,
        color = { 217, 119, 87 },
        on_reply = function(reply_id)
            on_reply(contact, reply_id)
        end,
    })
    if handle == nil then
        return nil
    end
    contact.handle, contact.name, contact.icon, contact.spec = handle, spec.name, spec.icon, spec
    contacts[spec.id] = contact
    return contact
end

-- Give the phone its contacts and conversations back, the newest last. False while it cannot
-- take them yet: a text sent before the contact is on the phone would only show in the app.
local RESTORE_TRIES = 20
local function restore_talks()
    local ids = {}
    for id in pairs(talks) do
        table.insert(ids, id)
    end
    table.sort(ids, function(a, b)
        return talks[a].turn < talks[b].turn
    end)
    restoring = restoring + 1
    local ready = true
    for _, id in ipairs(ids) do
        ready = icon_ready(talks[id].icon) and ready
    end
    if not ready then
        return false -- the pictures have their own limit
    end
    for _, id in ipairs(ids) do
        local talk = talks[id]
        local contact = contact_for({ id = id, name = talk.name, subtitle = talk.subtitle, icon = talk.icon })
        ready = contact ~= nil and type(contact.handle.native_id) == "number" and ready
    end
    if not ready and restoring < RESTORE_TRIES then
        return false
    end
    for _, id in ipairs(ids) do
        local contact = contacts[id]
        for _, text in ipairs(contact ~= nil and talks[id].texts or {}) do
            if string.sub(text, 1, 1) == ">" then
                contact.handle:send_reply(string.sub(text, 2))
            else
                local whole = { text = string.sub(text, 2) }
                for _, part in ipairs(texts_for_phone(whole.text)) do
                    if contact.handle:send_text(part, { silent = true }) then
                        note_last(contact, whole)
                    end
                end
            end
        end
    end
    restoring = nil
    return true
end

-- One banner at a time: when several leave the screen together, the game may keep some for good.
-- While the player is busy, the text is on the phone but only an urgent one says so.
local banners = {}
local banner_wait = 0
local function banner_due()
    for i, banner in ipairs(banners) do
        if not player.busy or (banner.message.urgent and not player.scene) then
            return i
        end
        banner.waited = true
    end
    return nil
end

local function next_banner(dt)
    banner_wait = math.max(banner_wait - dt, 0)
    while banner_wait == 0 do
        local due = banner_due()
        if due == nil then
            return
        end
        local banner = table.remove(banners, due)
        local message, contact = banner.message, banner.contact
        local plain = #message.choices == 0 and not banner.waited
        if plain or (#message.choices == 0 or contact.question == message) and contact.handle:unread_count() > 0 then
            contact.handle:notify(message.texts[1], { style = "sms" })
            banner_wait = BANNER_SECONDS
        end
    end
end

-- message = { id, contact = { id, name, subtitle, icon }, texts, full, choices, open_reply, urgent }
-- `texts` are for the phone, which only takes short ones, and `full` is for the app.
-- Returns "ok", "refused" (the phone does not take it), or nil when a question is already
-- waiting in this conversation: the message then stays in the inbox.
local function show(message)
    local contact = contact_for(message.contact)
    if contact == nil then
        return "refused"
    end
    local asks = #message.choices > 0
    if asks and contact.question ~= nil then
        return nil
    end
    if not asks and announced[message.id] and talks[message.contact.id] ~= nil then
        return "ok" -- shown before a restart: it came back with the conversation
    end
    make_room(contact, #message.texts + (asks and ANSWER_TEXTS or 0))
    local whole = { text = message.full or table.concat(message.texts, " ") }
    local before = last_id(contact)
    for i, text in ipairs(message.texts) do
        local opts = { silent = true } -- the banner has its own turn
        if asks and i == #message.texts then
            opts.replies = reply_options(message)
        end
        local ok = contact.handle:send_text(text, opts)
        if not ok and i == 1 then
            return "refused"
        elseif ok then
            note_last(contact, whole)
        end
    end
    if asks then
        contact.question, contact.open_reply = message, message.open_reply
        contact.asked = { before + 1, last_id(contact) }
    end
    remember(contact)
    if not announced[message.id] then
        announced[message.id] = true
        table.insert(banners, { message = message, contact = contact })
    end
    return "ok"
end

-- A text the player writes first, from the app.
local function send_first(agent, text)
    if text == "" then
        return
    end
    local contact = contacts[agent.contact.id] or contact_for(agent.contact)
    if contact == nil then
        return
    end
    make_room(contact, 1)
    contact.handle:send_reply(text)
    remember(contact)
    local n = 1
    while answers[WRITE .. agent.contact.id .. ":" .. n] ~= nil do
        n = n + 1
    end
    answers[WRITE .. agent.contact.id .. ":" .. n] = text
    publish()
end

local function agent_of(id)
    for _, agent in ipairs(agents) do
        if agent.contact.id == id then
            return agent
        end
    end
    return nil
end

local function keep(entries, present)
    local kept = {}
    for id, value in pairs(entries) do
        if present[id] or string.sub(id, 1, #WRITE) == WRITE then
            kept[id] = value
        end
    end
    return kept
end

-- What came out of the relay's window: "" when the player gave up.
local function take_typed(key, text)
    asking[key] = nil
    if string.sub(key, 1, #WRITE) == WRITE then
        local agent = agent_of(string.sub(key, #WRITE + 1))
        if agent ~= nil then
            send_first(agent, text)
        end
        return
    end
    for _, contact in pairs(contacts) do
        if contact.question ~= nil and contact.question.id == key then
            finish_open_reply(contact, contact.question, text)
            return
        end
    end
end

-- inbox = { number, keys, typing = { keys, accents }, window, messages, agents, app_icon,
--           typed = { [key] = { request, text } }, taken = { keys of answers the relay has } }
-- Only our own conversations: the game's texts and those of other mods stay.
local function start_over()
    for _, contact in pairs(contacts) do
        if type(contact.handle.native_id) == "number" then
            native("VISE::_SMS_CLEAR_THREAD", "u32->b", contact.handle.native_id)
        end
        contact.handle:remove()
    end
    contacts, results, answers, asking, banners, talks = {}, {}, {}, {}, {}, {}
    vise.storage.set("talks", talks)
    app.agent, app.settings, app.placing, app.selected = nil, false, false, 1
    writing = nil
end

local SHOWN_AT_ONCE = 3
local function read_inbox()
    if not vise.exports.has("angelia.inbox") then
        return
    end
    -- nil when the inbox has not changed since the last look.
    local inbox = vise.exports.call("angelia.inbox", inbox_seen or "")
    if inbox == nil or not icons_ready(inbox) then
        return
    end
    if inbox.cleared ~= nil and inbox.cleared ~= cleared then
        cleared = inbox.cleared
        start_over()
    end
    if restoring ~= nil and not restore_talks() then
        return -- this inbox is looked at again
    end
    inbox_seen = inbox.number
    keys = inbox.keys
    layout = inbox.typing or layout -- an inbox left by an older relay has none
    has_window = inbox.window
    agents = inbox.agents
    app.icon = inbox.app_icon
    local present = {}
    for _, message in ipairs(inbox.messages) do
        present[message.id] = true
    end
    results = keep(results, present)
    announced = keep(announced, present)
    answers = keep(answers, present)
    asking = keep(asking, present)
    for _, key in ipairs(inbox.taken) do
        answers[key] = nil
    end
    local shown = 0
    for _, message in ipairs(inbox.messages) do
        if results[message.id] == nil and answers[message.id] == nil then
            if shown == SHOWN_AT_ONCE then
                inbox_seen = nil -- the others at the next look: too much for one tick
                break
            end
            results[message.id] = show(message)
            shown = shown + (results[message.id] and 1 or 0)
        end
    end
    for key, typed_text in pairs(inbox.typed) do
        if typed_text.request == asking[key] then
            take_typed(key, typed_text.text)
        end
    end
    publish()
end

---------------------------------------------------------------- the app

local function status_of(agent)
    local contact = contacts[agent.contact.id]
    if contact ~= nil and contact.question ~= nil then
        return STATUS.question
    end
    return STATUS[agent.status] or STATUS.idle
end

-- What the player can pick on the screen shown: { label, run }.
local function app_rows()
    local rows = {}
    if app.settings then
        for _, choice in ipairs(CHOICES) do
            table.insert(rows, { choice.label, function()
                change_setting(choice)
            end, choice[chosen_value(choice)][2] })
            if choice.key == "place" then
                table.insert(rows, { "Move them...", function()
                    app.placing = true
                end, "" })
            end
        end
        return rows
    end
    local agent = app.agent and agent_of(app.agent)
    if agent == nil then
        for _, listed in ipairs(agents) do
            table.insert(rows, { listed.contact.name, function()
                app.agent, app.selected, app.reading, app.above = listed.contact.id, 1, nil, nil
            end })
        end
        table.insert(rows, { "Settings", function()
            app.settings, app.selected = true, 1
        end })
        return rows
    end
    local contact = contacts[agent.contact.id]
    local message = contact and contact.question
    if message ~= nil then
        for _, option in ipairs(reply_options(message)) do
            table.insert(rows, { option.label, function()
                contact.handle:send_reply(option.id)
                app.selected = 1
            end })
        end
    else
        table.insert(rows, { "Write a message...", function()
            write_text(WRITE .. agent.contact.id, agent.contact, function(text)
                send_first(agent, text)
            end)
        end })
    end
    return rows
end

-- The app is drawn in a picture of its own, that the game shows on the phone in the
-- character's hand. Learned from VIPhoneApp and Snake, by grosskeks.
local GLASS_W, GLASS_H, GLASS_FORMAT = 690, 1206, 28
local GLASS_TICKS = 15 -- how long the way back is watched, before our picture is freed
local glass -- while the phone shows the app: { id, phone, before = the picture it showed }
local old_glass -- the last one, on its way out: the same, with ticks left

local function phone_in_hand()
    local ok, ped = native("PLAYER::PLAYER_PED_ID", "->h")
    local known, model = native("MOBILE::_GET_MOBILE_PHONE_MODEL_FOR_PED", "h->u32", ok and ped or nil)
    if not ok or not known then
        return nil
    end
    for _, hand in ipairs({
        "ENTITY::_GET_ENTITY_ATTACHED_TO_PED_RIGHT_HAND",
        "ENTITY::_GET_ENTITY_ATTACHED_TO_PED_LEFT_HAND",
    }) do
        local held, entity = native(hand, "h->h", ped)
        if held and type(entity) == "string" and vise.native.handle_valid(entity) then
            local read, its_model = native("ENTITY::GET_ENTITY_MODEL", "h->u32", entity)
            if read and its_model == model then
                return entity
            end
        end
    end
    return nil
end

-- The picture the game itself gave the phone. It stays the answer while ours is on the phone, so
-- it never tells whether ours is shown.
local function game_picture(phone)
    local ok, id = native("HUD::_GET_ENTITY_RENDER_TARGET_ID", "h,i32->i32", phone, 0)
    return ok and type(id) == "number" and id >= 0 and id or nil
end

local function show_on(phone, id)
    native("GRAPHICS::_UPDATE_RENDER_TARGET_ON_ENTITY", "h,i32,i32->i32", phone, 0, id) -- vise-validate: ignore
end

local function free_glass()
    if old_glass == nil then
        return
    end
    native("GRAPHICS::_DEALLOCATE_RENDER_TARGET", "i32->", old_glass.id)
    old_glass = nil
end

-- Gives the phone its own screen back. The game never does it by itself: without this, the
-- phone shows the picture of its 3D model, a lock screen with a keypad.
local function restore_glass()
    if vise.native.handle_valid(old_glass.phone) then
        old_glass.before = game_picture(old_glass.phone) or old_glass.before
        if old_glass.before ~= nil then
            show_on(old_glass.phone, old_glass.before)
        end
    end
end

-- Our picture is freed a little later: the frames being drawn still use it.
local function leave_glass()
    if glass == nil then
        return
    end
    free_glass()
    old_glass, glass = glass, nil
    old_glass.ticks = GLASS_TICKS
    restore_glass()
    vise.log("angelia: phone given back, picture " .. tostring(old_glass.before))
end

local function watch_old_glass()
    if old_glass == nil then
        return
    end
    restore_glass()
    old_glass.ticks = old_glass.ticks - 1
    if old_glass.ticks <= 0 then
        free_glass()
    end
end

-- Draws with `paint` on the phone. False when there is no phone to draw on.
local function draw_on_glass(paint)
    local phone = phone_in_hand()
    if glass ~= nil and glass.phone ~= phone then
        leave_glass()
    end
    if phone == nil then
        return false
    end
    if glass == nil and old_glass ~= nil and old_glass.phone == phone then
        glass, old_glass = old_glass, nil -- opened again at once: the same picture
    elseif glass == nil then
        local ok, id = native("GRAPHICS::_ALLOCATE_RENDER_TARGET", "i32,i32,i32,b->i32", GLASS_W, GLASS_H, GLASS_FORMAT, false)
        if not ok or type(id) ~= "number" or id < 0 then
            return false
        end
        glass = { id = id, phone = phone, before = game_picture(phone) }
        vise.log("angelia: drawing on the phone, picture " .. id .. " in place of " .. tostring(glass.before))
    end
    if not native("HUD::SET_TEXT_RENDER_ID", "i32->", glass.id) then
        return false
    end
    local w, h = UI.draw.state.screen_w, UI.draw.state.screen_h
    UI.draw.set_screen(GLASS_W, GLASS_H)
    local ok, err = pcall(paint, 0, 0, UI.draw.width(), UI.draw.height())
    UI.draw.set_screen(w, h)
    native("HUD::SET_TEXT_RENDER_ID", "i32->", 0)
    if not ok then
        leave_glass()
        error(err, 0)
    end
    -- Every frame: the game may put its own picture back when a screen of the phone opens.
    glass.before = game_picture(phone) or glass.before
    show_on(phone, glass.id)
    return true
end

local function set_app(open)
    local left = writing
    writing = nil
    if left ~= nil then
        left.finish("") -- the phone was put away
    end
    app.open, app.agent, app.settings, app.selected, app.wait = open, nil, false, 1, 0.25
    app.placing = false
    app.off_glass, app.leaving = 0, open and 0 or LEAVING_SECONDS
    if not open then
        leave_glass()
    end
    vise.log("angelia: app " .. (open and "opened" or "closed"))
    pcall(vise.gameui.phone.overlay_set, APP_KIND, open, "Angelia")
    publish()
end

local function pressed(key, button)
    if vise.input.pad_just_pressed(button) then
        app.pad = true -- the help follows what the player holds
        return true
    end
    if vise.input.just_pressed(key) then
        app.pad = false
        return true
    end
    return false
end

-- Type in the conversation itself. False when that agent has none to show.
function write_on_phone(id, finish)
    if #layout.keys == 0 or agent_of(id) == nil then
        return false
    end
    local back = not app.open -- the reply was picked in the Messages app
    if back then
        set_app(true)
    end
    app.agent, app.selected, app.reading, app.above = id, 1, nil, nil
    app.pad = false
    writing = { text = "", finish = finish, back = back, erasing = 0 }
    return true
end

do
    local SHIFT, CONTROL, ALT, ALTGR, WINDOWS = 0x10, 0x11, 0xA4, 0xA5, 0x5B
    local function char_of(key) -- a list when it is an accent, "" when that key types nothing
        local held = vise.input.is_down
        if held(ALT) or held(WINDOWS) then
            return ""
        elseif held(ALTGR) then
            return key[4]
        elseif held(CONTROL) then
            return ""
        end
        return key[held(SHIFT) and 3 or 2]
    end

    local function add_char(char)
        local accent = writing.accent
        if type(char) == "table" and accent == nil then
            writing.accent = char[1] -- waits for its letter
            return
        end
        char = type(char) == "table" and char[1] or char
        if accent ~= nil and char ~= "" then
            writing.accent = nil
            char = layout.accents[accent][char] or accent .. char
        end
        if #writing.text + #char <= OPEN_REPLY_MAX then
            writing.text = writing.text .. char
        end
    end

    local function erase()
        if writing.accent ~= nil then
            writing.accent = nil
        else
            writing.text = without_last_char(writing.text)
        end
    end

    local function stop_writing(text)
        local done = writing
        writing, app.wait, app.typed = nil, 0.25, true
        done.finish(text)
        if done.back then
            set_app(false)
        end
    end

    -- For native/angelia_keys.c: a count that rises every second while a text is typed, then false.
    local count, since = vise.storage.get("writing") and 0 or nil, 0
    function tell_writing(dt)
        since = since + dt
        if writing == nil and count ~= nil then
            count = nil
            vise.storage.set("writing", false)
        elseif writing ~= nil and (count == nil or since >= 1) then
            count, since = (count or 0) + 1, 0
            vise.storage.set("writing", count)
        end
    end

    local ENTER, BACKSPACE, ESCAPE = 0x0D, 0x08, 0x1B
    function run_writing(dt)
        if agent_of(app.agent) == nil then
            stop_writing("") -- that session has closed
            return
        end
        local before, down = writing.down, {}
        writing.down = down
        local function hit(code) -- once for each press. What was already down when it opened does not count
            down[code] = vise.input.is_down(code)
            return down[code] and before ~= nil and not before[code]
        end
        for _, key in ipairs(layout.keys) do
            if hit(key[1]) then
                add_char(char_of(key))
            end
        end
        local text = string.match(writing.text, "^%s*(.-)%s*$")
        local sends, erases = hit(ENTER), hit(BACKSPACE)
        if hit(ESCAPE) or erases and writing.text == "" and writing.accent == nil then
            stop_writing("")
        elseif sends and text ~= "" then
            stop_writing(text)
        elseif erases then
            writing.erasing = 0
            erase()
        elseif down[BACKSPACE] then -- held: goes on erasing
            writing.erasing = writing.erasing + dt
            while writing.erasing > 0.45 do
                writing.erasing = writing.erasing - 0.04
                erase()
            end
        end
    end
end

-- The arrows move the pets on the screen, as long as they are held.
local PLACES = { ["bottom right"] = { 0.96, 0.97 }, ["bottom left"] = { 0.04, 0.97 },
    ["top left"] = { 0.04, 0.12 }, ["top right"] = { 0.96, 0.12 } }
local function place_of_pets()
    local place = PLACES[settings.place] or { settings.x, settings.y }
    return place[1], place[2]
end

local function move_pets(dt, press)
    local function held(key, button)
        return (vise.input.is_down(key) or vise.input.pad_is_down(button)) and dt * 0.3 or 0
    end
    local dx = held("RIGHT", "DPAD_RIGHT") - held("LEFT", "DPAD_LEFT")
    local dy = held("DOWN", "DPAD_DOWN") - held("UP", "DPAD_UP")
    if dx ~= 0 or dy ~= 0 then
        local x, y = place_of_pets()
        settings.place = "own"
        settings.x, settings.y = math.clamp(x + dx * 0.6, 0, 1), math.clamp(y + dy, 0, 1)
    end
    if pressed("ENTER", "A") or pressed("BACKSPACE", "B") or press == "accept" or press == "back" then
        app.placing, app.wait = false, 0.2
        vise.storage.set("settings", settings)
    end
end

-- The keys while a conversation is read page by page: { id, line, up } is the line of a text at
-- the top of the page, or at its bottom with `up`. True when the press was for the page.
local function turn_page(press)
    local page = app.page -- nil until it is drawn
    if pressed("UP", "DPAD_UP") then
        app.reading = page and page.before or app.reading
    elseif pressed("DOWN", "DPAD_DOWN") then
        if page == nil then
            return true
        end
        app.reading, app.selected = page.after, 1
    elseif pressed("ENTER", "A") or press == "accept" then
        app.reading, app.selected, app.wait = nil, 1, 0.2 -- to the answers
    else
        return false
    end
    app.page = nil
    return true
end

local function run_app(dt)
    local phone = vise.gameui.phone
    watch_old_glass()
    local launched = app.tile ~= nil and phone.app_poll(app.tile) == app.tile
    if not app.open then
        if launched then
            app.pad = vise.input.pad_is_down("A")
            set_app(true)
        elseif app.leaving > 0 then -- the key that closed the app must not close the phone too
            if not (vise.input.is_down("BACKSPACE") or vise.input.pad_is_down("B")) then
                app.leaving = app.leaving - dt
            end
            block_game()
            take_presses()
        end
        return
    end
    if not phone.is_open() then
        set_app(false)
        return
    end
    local press = take_presses()
    if typing ~= nil or ui_seconds > 0 or next(asking) ~= nil then
        app.wait = 0.25 -- the keys belong to the text being written
        return
    end
    block_game()
    if writing ~= nil then
        run_writing(dt)
        return
    end
    if app.typed then -- the key that ended a text: some launchers repeat it as a button, a bit later
        local input = vise.input
        app.typed = input.is_down("ENTER") or input.is_down("BACKSPACE") or input.pad_is_down("A") or input.pad_is_down("B")
        app.wait = 0.4
    end
    app.wait = app.wait - dt
    if app.wait > 0 then -- the key that opened this screen is still down
        return
    end
    if app.agent ~= nil and agent_of(app.agent) == nil then
        app.agent, app.selected = nil, 1 -- that session has closed
    end
    if app.placing then
        move_pets(dt, press)
        return
    end
    if app.agent ~= nil and app.reading ~= nil and turn_page(press) then
        return
    end
    local rows = app_rows()
    app.selected = math.max(math.min(app.selected, #rows), 1)
    if pressed("UP", "DPAD_UP") then
        if app.agent ~= nil and app.selected == 1 and app.above ~= nil then
            app.reading = app.above
            return
        end
        app.selected = app.selected > 1 and app.selected - 1 or math.max(#rows, 1)
    elseif pressed("DOWN", "DPAD_DOWN") then
        app.selected = app.selected < #rows and app.selected + 1 or 1
    elseif pressed("ENTER", "A") or press == "accept" then
        app.wait = 0.2 -- the same press may also come from the phone
        if rows[app.selected] ~= nil then
            rows[app.selected][2]()
        end
    elseif pressed("BACKSPACE", "B") or press == "back" then
        app.wait = 0.2
        if app.agent ~= nil then
            app.agent, app.selected = nil, 1
        elseif app.settings then
            app.settings, app.selected = false, #agents + 1
        else
            set_app(false)
        end
    end
end

-- The tile on the home screen. The phone only takes it at some moments: try again.
local function keep_tile()
    if app.icon == nil or not icons[app.icon] then
        return
    end
    local phone = vise.gameui.phone
    if app.tile ~= nil and app.tile_icon ~= app.icon and not app.open then
        pcall(phone.app_remove, app.tile)
        app.tile, app.dot = nil, nil
    end
    if app.tile == nil then
        local ok, id = pcall(phone.app_add, APP_ID, "Angelia", icons[app.icon])
        if ok and type(id) == "number" and id > 0 then
            app.tile, app.tile_icon = id, app.icon
        end
        return
    end
    local waiting = false
    for _, contact in pairs(contacts) do
        waiting = waiting or contact.question ~= nil
    end
    if waiting ~= app.dot then
        local ok, done = pcall(phone.app_dot, app.tile, waiting)
        if ok and done then
            app.dot = waiting
        end
    end
end

-- The kit draws with the game's own sprites, one for each letter, and the game shows 400 a
-- frame for all mods. The kit stops at 360: what matters is drawn first.
local LAST_SPRITES = 15 -- kept for the line at the bottom
local WHITE, GREY = { 255, 255, 255 }, { 178, 168, 194 }
local BACK, ROW, PICKED, ACCENT = { 23, 19, 31 }, { 36, 30, 48 }, { 74, 46, 54 }, { 217, 119, 87 }
local THEIRS, MINE = { 51, 43, 69 }, { 184, 92, 61 }

local function put(text, x, y, size, color, opts)
    opts = opts or {}
    opts.size, opts.color = size, color
    UI.draw.text(text, x, y, opts)
end

-- VISE stops a script for good when it does too much in one tick, about 120000 calls and turns
-- of a loop: the kit measures a letter once, and the lines of a text are kept.
local LETTER = "[%z\1-\127\194-\244][\128-\191]*"
local letter_widths = {} -- size -> letter -> width
local wrapped = {}
local wrapped_count = 0
local letters_missing = false

-- The kit makes the letters its font lacks a little later, and measures a "?" until then.
local function watch_letters()
    local missing = UI.draw.text_ready ~= nil and not UI.draw.text_ready()
    if letters_missing and not missing then
        letter_widths, wrapped, wrapped_count = {}, {}, 0
    end
    letters_missing = missing
end

local function width_of(letter, widths, size)
    local width = widths[letter]
    if width == nil then
        width = UI.draw.measure(letter, size)
        widths[letter] = width
    end
    return width
end

-- Adds a word to a text being cut in lines: job = { lines, line, wide, ... }.
local function add_word(job, word)
    local widths, size, width = job.widths, job.size, job.width
    local word_wide, from, at = 0, 1, 1
    for letter in string.gmatch(word, LETTER) do
        local more = widths[letter] or width_of(letter, widths, size)
        if word_wide + more > width and at > from then -- a path or a link, wider than a line
            if job.line ~= "" then
                table.insert(job.lines, job.line)
                job.line = ""
            end
            table.insert(job.lines, string.sub(word, from, at - 1))
            word_wide, from = 0, at
        end
        word_wide, at = word_wide + more, at + #letter
    end
    word = string.sub(word, from)
    local space = width_of(" ", widths, size)
    if job.line ~= "" and job.wide + space + word_wide > width then
        table.insert(job.lines, job.line)
        job.line = ""
    end
    if job.line == "" then
        job.line, job.wide = word, word_wide
    else
        job.line, job.wide = job.line .. " " .. word, job.wide + space + word_wide
    end
end

local function end_paragraph(job)
    if job.line ~= "" or #job.lines > 0 and job.lines[#job.lines] ~= "" then
        table.insert(job.lines, job.line) -- one empty line at most between two paragraphs
    end
    job.line = ""
end

-- The text in lines of at most `width`. A message can be long: with `in_turns`, it is cut over
-- several frames, and this returns nil until it is done.
local WRAPPED_A_FRAME = 1200 -- bytes
local wrap_left = WRAPPED_A_FRAME
local function lines_of(text, size, width, in_turns)
    local key = size .. ":" .. width .. ":" .. text
    local job = wrapped[key]
    if job == nil then
        if wrapped_count > 200 then
            wrapped, wrapped_count = {}, 0
        end
        letter_widths[size] = letter_widths[size] or {}
        job = { lines = {}, line = "", wide = 0, at = 1, size = size, width = width, widths = letter_widths[size] }
        wrapped[key], wrapped_count = job, wrapped_count + 1
    end
    while not job.done do
        if in_turns and wrap_left <= 0 then
            return nil
        end
        local _, blank = string.find(text, "^[ \t\r]*", job.at) -- "%s" can take a byte of "à" for a space
        local from = blank + 1
        local _, to = string.find(text, "^[^ \t\r\n]+", from)
        if to ~= nil then
            to = math.min(to, from + 300) -- a word without an end is cut in turns too
            while to < #text and continues(text, to + 1) do
                to = to + 1
            end
            add_word(job, string.sub(text, from, to))
            wrap_left = wrap_left - (to - from + 4)
            job.at = to + 1
        else
            end_paragraph(job)
            job.at, job.done = from + 1, from > #text
        end
    end
    if #job.lines > 1 and job.lines[#job.lines] == "" then
        table.remove(job.lines)
    elseif #job.lines == 0 then
        job.lines[1] = ""
    end
    return job.lines
end

-- The pet of an agent, drawn from the blocks of Paros (https://github.com/Dr1mS/Paros). Each block
-- is one sprite. { x, y, w, h } in blocks, from the middle of the feet, y negative upward.
local PET_SIGN, PET_GOLD, PET_DARK = { 255, 93, 115 }, { 242, 194, 48 }, { 31, 30, 29 }
local PETS = { -- by kind of agent; the others keep their picture
    claude = {
        color = { 217, 119, 87 },
        body = { { -6, -10, 12, 8 } },
        legs = { { -5, -2, 1, 2 }, { -3, -2, 1, 2 }, { 2, -2, 1, 2 }, { 4, -2, 1, 2 } },
        arms = { { -8, -6 }, { 6, -6 } },
        eyes = { { -4, -8 }, { 3, -8 } }, eye = PET_DARK,
        top = -10,
    },
    codex = { -- a small terminal: its eyes are the prompt, ">" and a cursor
        color = { 62, 178, 128 },
        body = {
            { -6, -10, 12, 8 }, { -5, -9, 10, 5.5, { 16, 44, 42 } },
            { -0.35, -11.6, 0.7, 1.6 }, { -0.9, -13, 1.8, 1.6, PET_GOLD },
        },
        legs = { { -4, -2, 2, 2 }, { 2, -2, 2, 2 } },
        arms = { { -8, -6 }, { 6, -6 } },
        eyes = { { -4, -8 }, { 3, -8 } }, eye = { 140, 240, 192 }, prompt = true,
        top = -13,
    },
    agy = { -- the "A" of Paros, one cell a block. Its arms only show while they are up
        color = { 74, 126, 228 }, body = {}, legs = {},
        arms = { { -6, -6, { 124, 194, 81 } }, { 4, -6, { 156, 91, 151 } } }, hides_arms = true,
        eyes = { { -2, -7 }, { 1, -7 } }, eye = PET_DARK, narrow = true,
        top = -10,
    },
}
local AGY_ROWS = { -- the top row is 10 blocks high, and the last two are the legs
    "------ ------ ------ ------ ------ f2922e f07236 ------ ------ ------ ------ ------",
    "------ ------ ------ ------ dbb131 f6912e f37337 f0583b ------ ------ ------ ------",
    "------ ------ ------ 9ec345 b5b43e e2993d f67a34 f86a35 ef5442 ------ ------ ------",
    "------ ------ ------ 86c64e 75b45e cc954d ef7947 e16652 e14f59 ------ ------ ------",
    "------ ------ 7cc251 71c25c 5ca98f 5c91b3 8373b0 746fc3 995da8 9c5b97 ------ ------",
    "------ ------ 80c654 54b881 4097de ------ ------ 4a7ee4 706ece 8f64b4 ------ ------",
    "------ ------ 61c37d 43aeab ------ ------ ------ ------ 4a80ea 6c73d8 ------ ------",
    "------ 6dc694 62bad5 47a8dc ------ ------ ------ ------ 3d89fb 4a81f0 6579e1 ------",
    "------ 6bc7a3 64b6f6 ------ ------ ------ ------ ------ ------ 3886fb 4881f4 ------",
    "67b9f4 64b6f6 ------ ------ ------ ------ ------ ------ ------ ------ 3883f9 3d85fc",
}
for row, cells in ipairs(AGY_ROWS) do
    local column = 0
    for cell in string.gmatch(cells, "%S+") do
        local r, g, b = string.match(cell, "^(%x%x)(%x%x)(%x%x)$")
        if r then
            local part = { column - 6, row - 11, 1, 1, { tonumber(r, 16), tonumber(g, 16), tonumber(b, 16) } }
            table.insert(row <= 8 and PETS.agy.body or PETS.agy.legs, part)
        end
        column = column + 1
    end
end
local PET_SPARKS = { { -9, -14 }, { 8, -15 }, { -5, -17 }, { 5, -18 } }
local CHEER_SECONDS = 6
local pets = { clock = 0, was = {}, cheer = {} } -- by contact id: the last status, and until when it cheers

local function kind_of(agent)
    return string.match(agent.contact.icon, "^angelia_(%a+)_")
end

local function follow_pets(dt)
    pets.clock = pets.clock + dt
    for _, agent in ipairs(agents) do
        local id, status = agent.contact.id, status_of(agent)
        if pets.was[id] == STATUS.busy and status == STATUS.idle then
            pets.cheer[id] = pets.clock + CHEER_SECONDS -- it has just finished
        end
        pets.was[id] = status
    end
end

local function cheering(agent)
    return status_of(agent) == STATUS.idle and pets.clock < (pets.cheer[agent.contact.id] or 0)
end

-- What an agent at work is doing, such as "Edit · relay.py", or nil.
local function doing_of(agent)
    local doing = settings.doing ~= "off" and status_of(agent) == STATUS.busy and agent.doing or ""
    return doing ~= "" and doing or nil
end

-- A tag as in Paros: a dark box, with the color of the agent on its left.
-- Its middle is at x, its bottom at y. Returns its height.
local function draw_tag(lines, x, y, size, color, bright)
    local wide, h = 0, #lines * size * 1.3 + size * 0.5
    for _, line in ipairs(lines) do
        wide = math.max(wide, UI.draw.measure(line, size))
    end
    wide = wide + size * 1.1
    UI.draw.rect(x - wide / 2, y - h, wide, h, bright and { 255, 255, 255 } or { 23, 19, 31, 0.85 })
    UI.draw.rect(x - wide / 2, y - h, size * 0.25, h, color)
    for i, line in ipairs(lines) do
        put(line, x - wide / 2 + size * 0.7, y - h + size * 0.2 + (i - 1) * size * 1.3, size, bright and PET_DARK or WHITE)
    end
    return h
end

-- `b` is the size of a block. The feet stand at x, y. With `words` = { size, width }, the pet
-- also says what the agent is doing, above its head.
local function draw_pet(agent, x, y, b, words)
    local status, t = status_of(agent), pets.clock
    local pet = PETS[kind_of(agent)]
    local color = pet.color
    local cheers = cheering(agent)
    local asks, works, sleeps = status == STATUS.question, status == STATUS.busy, status == STATUS.asleep
    local seated = not (asks or works or cheers)
    -- hop lifts the whole pet, rise only its body: the legs stretch.
    local hop, rise, arms = 0, (math.sin(t * 2) + 1) * 0.11, { 0, 0 }
    local look_x, look_y = 0, 0
    if asks then
        hop = math.abs(math.sin(t * 8)) * 0.7
        for i = 1, 2 do -- the arms wave in turn
            arms[i] = math.sin(t * 10 + i * math.pi) > 0 and 2 or 0
        end
    elseif cheers then
        hop, arms = math.abs(math.sin(t * 10)) * 2, { 2, 2 }
    elseif works then
        look_y = -0.6
    else
        rise = (math.sin(t * 1.2) + 1) * 0.11 - 2 -- on the ground, the legs folded under it
        look_x = sleeps and 0 or (math.sin(t * 0.9) > 0 and 1 or -1)
    end
    local lift = hop + rise
    local function block(bx, by, w, h, c)
        UI.draw.rect(x + bx * b, y + by * b, w * b, h * b, c)
    end
    if not seated then
        for _, leg in ipairs(pet.legs) do
            if leg[2] == -2 then -- hangs from the body
                block(leg[1], -2 - lift, leg[3], leg[4] + rise, leg[5] or color)
            else
                block(leg[1], leg[2] - hop, leg[3], leg[4], leg[5] or color)
            end
        end
    end
    for _, part in ipairs(pet.body) do
        block(part[1], part[2] - lift, part[3], part[4], part[5] or color)
    end
    for i, arm in ipairs(pet.arms) do
        if arms[i] > 0 or not pet.hides_arms then
            block(arm[1], arm[2] - lift - arms[i], 2, 2, arm[3] or color)
        end
    end
    local closed = sleeps or t % 3.7 < 0.12
    if pet.narrow or pet.prompt then
        look_x, look_y = look_x * 0.5, look_y * 0.5
    end
    for i, eye in ipairs(pet.eyes) do
        local ex, ey = eye[1] + look_x, eye[2] - lift + look_y
        if closed then
            block(ex - 0.25, eye[2] + 1 - lift, 1.5, 0.4, pet.eye)
        elseif not pet.prompt then
            block(ex, ey, 1, 2, pet.eye)
        elseif i == 1 then
            for step, dx in ipairs({ 0, 0.8, 0 }) do -- the ">"
                block(ex + dx, ey - 1 + step * 0.8, 0.8, 0.8, pet.eye)
            end
        elseif not works or t % 0.8 < 0.5 then -- the cursor blinks while it works
            block(ex - 1, ey + 1.4, 2, 0.8, pet.eye)
        end
    end
    local above = pet.top + 10 - lift -- what floats over its head
    if asks and t % 0.6 < 0.4 then
        block(-0.5, -15.5 + above, 1, 2.5, PET_SIGN)
        block(-0.5, -12.5 + above, 1, 1, PET_SIGN)
    elseif works then
        for i = 0, math.floor(t * 2.5) % 4 - 1 do
            block(-2.4 + i * 2, -12.5 + above, 0.8, 0.8, color)
        end
    elseif sleeps then
        for i = 0, 2 do
            local phase = (t * 0.4 + i / 3) % 1
            put("z", x + (5 + phase * 2.5) * b, y - (9 + phase * 6) * b, (1.6 + phase * 1.4) * b, color)
        end
    elseif cheers then
        for i, spark in ipairs(PET_SPARKS) do
            if (t * 3 + i / 4) % 1 < 0.6 then
                block(spark[1], spark[2] + pet.top + 10, 0.9, 0.9, PET_GOLD)
            end
        end
    end
    if words ~= nil then
        local doing = doing_of(agent)
        if cheers then
            draw_tag({ "Task done!" }, x, y + (pet.top - 5) * b, words.size, color, true)
        elseif doing ~= nil then
            local lines = lines_of(doing, words.size, words.width)
            draw_tag({ lines[1], lines[2] }, x, y + (pet.top - 3.5) * b, words.size, color)
        end
    end
end

local function draw_agent(agent, x, y, u, small_pet)
    local status, left = status_of(agent), x + 52 * u
    local file = agent.contact.icon
    if small_pet and PETS[kind_of(agent)] then
        draw_pet(agent, x + 20 * u, y + 38 * u, 2.4 * u)
    elseif icons[file] then
        local name = string.gsub(file, "%.png$", "")
        UI.draw.image({ key = icons[file], name = name }, x, y, 40 * u, 40 * u)
    end
    put(agent.contact.name, left, y + 1 * u, 16 * u, WHITE, { face = "bold", max_width = 230 * u })
    UI.draw.shape("circle", left, y + 25 * u, 9 * u, 9 * u, status[2])
    local doing = small_pet and doing_of(agent)
    if doing then
        local lines = lines_of(doing, 13 * u, 215 * u)
        doing = lines[1] .. (#lines > 1 and "..." or "")
    end
    put(doing or status[1], left + 14 * u, y + 21 * u, 13 * u, GREY)
end

local function draw_row(x, y, w, h, u, selected)
    if selected then
        UI.draw.round_rect(x - 2 * u, y - 2 * u, w + 4 * u, h + 4 * u, 12 * u, ACCENT)
    end
    UI.draw.round_rect(x, y, w, h, 10 * u, selected and PICKED or ROW)
end

-- The first row to draw, so that the selected one is among the `room` shown.
local function first_row(room)
    return math.max(app.selected - room + 1, 1)
end

-- Whether the list can show the pets: with many agents it keeps their pictures.
local function pets_fit_in(first, last)
    local sprites = UI.draw.count() + 7 -- the frame of the selected row
    for i = first, last do
        local pet = PETS[kind_of(agents[i])]
        local words = doing_of(agents[i]) or status_of(agents[i])[1]
        local letters = string.gsub(agents[i].contact.name .. words, "%s", "")
        sprites = sprites + 8 + #letters + (pet and #pet.body + #pet.legs + 10 or 1)
    end
    return sprites <= UI.draw.GAME.max_per_frame - LAST_SPRITES
end

local function draw_list(x, top, w, bottom, u)
    put("Angelia", x, top, 26 * u, WHITE, { face = "bold" })
    put(#agents == 1 and "1 agent" or #agents .. " agents", x, top + 32 * u, 14 * u, GREY)
    local y, step = top + 62 * u, 66 * u
    if #agents == 0 then
        put("No agent is open.", x, y, 15 * u, GREY)
    end
    draw_row(x, bottom - 32 * u, w, 32 * u, u, app.selected > #agents)
    put("Settings", x + 12 * u, bottom - 25 * u, 14 * u, WHITE)
    local room = math.max(math.floor((bottom - 40 * u - y) / step), 1)
    local first = math.min(first_row(room), math.max(#agents - room + 1, 1))
    local last = math.min(first + room - 1, #agents)
    local pets_fit = pets_fit_in(first, last)
    for i = first, last do
        draw_row(x, y, w, 58 * u, u, i == app.selected)
        draw_agent(agents[i], x + 9 * u, y + 9 * u, u, pets_fit)
        y = y + step
    end
end

local function draw_settings(x, top, w, u)
    put("Settings", x, top, 26 * u, WHITE, { face = "bold" })
    local y = top + 50 * u
    for i, row in ipairs(app_rows()) do
        draw_row(x, y, w, 38 * u, u, i == app.selected)
        put(row[1], x + 12 * u, y + 10 * u, 14 * u, WHITE)
        put(row[3], x + w - 12 * u, y + 10 * u, 14 * u, ACCENT, { align = "right" })
        y = y + 46 * u
    end
    if app.placing then
        put("The arrows move the pets", x + w / 2, y + 14 * u, 15 * u, WHITE, { align = "center" })
        put((app.pad and "A" or "Enter") .. ": leave them there", x + w / 2, y + 36 * u, 13 * u, GREY, { align = "center" })
    end
end

local TEXT, BUBBLE, BUBBLE_GAP = 14, 14, 7 -- the size of a text, and around it in its bubble
local BUBBLE_SPRITES = 7
local HINT_SPRITES = 15 -- "Up: older texts"

local function letters_in(text)
    return #string.gsub(text, "%s", "")
end

local function sprites_left()
    return UI.draw.GAME.max_per_frame - LAST_SPRITES - UI.draw.count()
end

-- How many of the last lines of a text there is room for, in height and in sprites.
local function lines_that_fit(lines, height, sprites, u)
    local fit = 0
    sprites = sprites - BUBBLE_SPRITES
    for i = #lines, 1, -1 do
        sprites = sprites - letters_in(lines[i])
        if sprites < 0 or ((fit + 1) * 18 + BUBBLE) * u > height then
            break
        end
        fit = fit + 1
    end
    return fit
end

local function draw_bubble(lines, mine, x, y, w, size, step, u)
    local wide, h = 0, (#lines * step + BUBBLE) * u
    for _, line in ipairs(lines) do
        wide = math.max(wide, UI.draw.measure(line, size * u))
    end
    wide = wide + 22 * u
    local left = mine and x + w - wide or x
    UI.draw.round_rect(left, y, wide, h, 12 * u, mine and MINE or THEIRS)
    for n, line in ipairs(lines) do
        if line ~= "" then
            put(line, left + 11 * u, y + ((n - 1) * step + 6) * u, size * u, WHITE)
        end
    end
    return h
end

-- A conversation read page by page: the game shows few letters at once, so they are bigger, and
-- they have the whole screen.
local READ_TEXT, READ_STEP = 17, 23
local function draw_page(agent, bubbles, x, top, w, bottom, u)
    put(agent.contact.name, x, top, 16 * u, WHITE, { face = "bold", max_width = w })
    top = top + 30 * u
    -- Only the texts around the page: a whole conversation would be too much for one tick.
    local here = nil
    for b, bubble in ipairs(bubbles) do
        here = bubble.id == app.reading.id and b or here
    end
    if here == nil then
        return false -- that text has left the conversation
    end
    local from, to, around = here, here, 2 * UI.draw.GAME.max_per_frame
    local letters = 0
    while from > 1 and letters < around do
        from = from - 1
        letters = letters + #bubbles[from].text
    end
    letters = 0
    while to < #bubbles and letters < around do
        to = to + 1
        letters = letters + #bubbles[to].text
    end
    if lines_of(bubbles[here].text, READ_TEXT * u, w - 22 * u, true) == nil then
        app.page = nil
        return true -- drawn as soon as its lines are ready
    end
    local lines, at = {}, 1
    for b = from, to do
        local bubble = bubbles[b]
        local texts = lines_of(bubble.text, READ_TEXT * u, w - 22 * u, true)
        if texts == nil then
            app.page = nil
            return true
        end
        for n, text in ipairs(texts) do
            table.insert(lines, { text = text, bubble = b, line = n, id = bubble.id })
            if bubble.id == app.reading.id and n <= (app.reading.line or #texts) then
                at = #lines
            end
        end
    end
    -- From line `at`, how far the page goes: down, or up.
    local answer_word = contacts[agent.contact.id].question and "answer" or "write"
    local function reach(from, way)
        local height, sprites, last = bottom - 26 * u - top, sprites_left() - 2 * HINT_SPRITES, from
        local i = from
        while lines[i] ~= nil do
            local starts = i == from or lines[i].bubble ~= lines[i - way].bubble
            height = height - (READ_STEP + (starts and BUBBLE + BUBBLE_GAP or 0)) * u
            sprites = sprites - letters_in(lines[i].text) - (starts and BUBBLE_SPRITES or 0)
            if height < 0 or sprites < 0 then
                break
            end
            last, i = i, i + way
        end
        return last
    end
    local first = app.reading.up and reach(at, -1) or at
    local last = reach(first, 1)
    -- The next page starts with the line that ended this one, unless its text ends there too.
    local function place(i, up)
        return { id = lines[i].id, line = lines[i].line, up = up }
    end
    local after, before = nil, nil
    if last < #lines then
        after = place((lines[last + 1].line == 1 or last == first) and last + 1 or last)
    end
    if first > 1 then
        before = place((lines[first].line == 1 or last == first) and first - 1 or first, true)
    end
    app.page = { after = after, before = before }
    local y, i = top, first
    while i <= last do
        local texts, b = {}, lines[i].bubble
        while i <= last and lines[i].bubble == b do
            table.insert(texts, lines[i].text)
            i = i + 1
        end
        y = y + draw_bubble(texts, bubbles[b].mine, x, y, w, READ_TEXT, READ_STEP, u) + BUBBLE_GAP * u
    end
    put(after and "Down: read on" or "Down: " .. answer_word, x + w, bottom - 14 * u, 13 * u, ACCENT, { align = "right" })
    if before ~= nil then
        put("Up: go back", x, bottom - 14 * u, 13 * u, GREY)
    end
    return true
end

-- The most sprites the top of a conversation takes. The pet moves and its work changes: with
-- what they take in one frame, the last line of a text would come and go.
local function sprites_on_top(agent, stage)
    local pet, status = PETS[kind_of(agent)], status_of(agent)
    local works = status == STATUS.busy and settings.doing ~= "off"
    local most = 2 + letters_in(agent.contact.name) + letters_in(status[1])
        + (pet and #pet.body + #pet.legs + #pet.arms + 8 or 1)
    if stage then
        return most + 2 + (works and 60 or 9) -- "Task done!"
    end
    return works and pet and math.max(most, most - letters_in(status[1]) + 40) or most
end

-- The conversation, from its last text up, while it fits. The rest is a page away: returns how
-- to get there.
local function draw_last_texts(bubbles, x, top, w, bottom, left, u)
    local y = bottom
    for i = #bubbles, 1, -1 do
        local bubble = bubbles[i]
        local lines = lines_of(bubble.text, TEXT * u, w * 0.72, true)
        if lines == nil then
            break -- in the next frames
        end
        local fit = lines_that_fit(lines, y - top - 18 * u, left, u)
        if fit < #lines then
            if i < #bubbles then
                app.above = { id = bubble.id, up = true } -- from its end
                return "Up: older texts"
            end
            app.above = { id = bubble.id, line = 1 }
            if fit >= 2 then -- its end, at least
                lines = table.move(lines, #lines - fit + 1, #lines, 1, {})
                lines[1] = "..."
                y = y - (#lines * 18 + BUBBLE) * u
                draw_bubble(lines, bubble.mine, x, y, w, TEXT, 18, u)
            end
            return "Up: read it all"
        end
        y = y - (#lines * 18 + BUBBLE) * u
        draw_bubble(lines, bubble.mine, x, y, w, TEXT, 18, u)
        y = y - BUBBLE_GAP * u
        left = left - BUBBLE_SPRITES
        for _, line in ipairs(lines) do
            left = left - letters_in(line)
        end
    end
    return nil
end

-- What is being typed, at the bottom of the conversation. The field grows up to a few lines, then
-- shows the last ones.
local function draw_writing(agent, bubbles, x, top, w, bottom, u)
    local most = 4
    draw_agent(agent, x, top, u, true)
    local lines = lines_of(writing.text, TEXT * u, w - 28 * u)
    local first = math.max(#lines - most + 1, 1)
    local h = ((#lines - first + 1) * 18 + 14) * u
    local y = bottom - 6 * u - h
    draw_row(x, y, w, h, u, true)
    for i = first, #lines do
        put(lines[i], x + 12 * u, y + (7 + (i - first) * 18) * u, TEXT * u, WHITE)
    end
    if pets.clock % 1 < 0.55 then
        local wide = UI.draw.measure(lines[#lines] .. string.match(writing.text, " *$"), TEXT * u)
        UI.draw.rect(math.min(x + 13 * u + wide, x + w - 8 * u), y + h - 24 * u, 1.5 * u, 15 * u, ACCENT)
    end
    draw_last_texts(bubbles, x, top + 52 * u, w, y - 8 * u, sprites_left() - HINT_SPRITES, u)
end

local function draw_talk(agent, x, top, w, bottom, u)
    local contact = contacts[agent.contact.id]
    local bubbles = talk_of(contact)
    if writing ~= nil then
        draw_writing(agent, bubbles, x, top, w, bottom, u)
        return
    end
    if app.reading ~= nil then
        if draw_page(agent, bubbles, x, top, w, bottom, u) then
            return
        end
        app.reading = nil
    end
    -- Too long for this screen: a message opens on its first page, once.
    local newest = bubbles[#bubbles]
    local function open_page()
        contact.opened = newest.id
        app.reading = { id = newest.id, line = 1 }
        draw_page(agent, bubbles, x, top, w, bottom, u)
    end
    local unread = newest ~= nil and not newest.mine and contact.opened ~= newest.id
    if unread and letters_in(newest.text) > UI.draw.GAME.max_per_frame then
        open_page()
        return
    end
    -- What can be picked, from the bottom. The selected one is written in full.
    local rows, step = app_rows(), 38 * u
    local room = math.min(#rows, 5)
    local first = first_row(room)
    local picked = lines_of(rows[math.min(app.selected, #rows)][1], TEXT * u, w - 24 * u)
    local rows_top = bottom - room * step - (#picked - 1) * 18 * u
    local rows_sprites = 2 * BUBBLE_SPRITES
    for i = first, first + room - 1 do
        rows_sprites = rows_sprites + BUBBLE_SPRITES + letters_in(rows[i][1])
    end
    local talk_top, talk_bottom = top + 52 * u, rows_top - 8 * u
    -- The pet itself, in place of the small one, when the last text leaves it its room.
    local newest_lines = newest and lines_of(newest.text, TEXT * u, w * 0.72, true) or {}
    local ready = newest == nil or #newest_lines > 0
    local pet = PETS[kind_of(agent)]
    local floor = top + 164 * u
    local stage = room < 5 and pet ~= nil
    local left = sprites_left() - rows_sprites - HINT_SPRITES
    if stage and newest ~= nil then
        stage = lines_that_fit(newest_lines, talk_bottom - floor - 28 * u, left - sprites_on_top(agent, true), u) == #newest_lines
    end
    left = left - sprites_on_top(agent, stage)
    if unread and ready and not stage
        and lines_that_fit(newest_lines, talk_bottom - talk_top - 18 * u, left, u) < #newest_lines then
        open_page()
        return
    end
    draw_agent(agent, x, top, u, not stage)
    if stage then
        UI.draw.rect(x, floor, w, 2 * u, ROW)
        draw_pet(agent, x + w / 2, floor, 4.5 * u, { size = 13 * u, width = w * 0.8 })
        talk_top = floor + 10 * u
    end
    local y = rows_top
    for i = first, first + room - 1 do
        local lines = i == app.selected and picked or { rows[i][1] }
        local h = (32 + (#lines - 1) * 18) * u
        draw_row(x, y, w, h, u, i == app.selected)
        for n, line in ipairs(lines) do
            put(line, x + 12 * u, y + (7 + (n - 1) * 18) * u, TEXT * u, WHITE, { max_width = w - 24 * u })
        end
        y = y + h + 6 * u
    end
    app.above = nil
    local hint = draw_last_texts(bubbles, x, talk_top, w, talk_bottom, left, u)
    if hint ~= nil then
        put(hint, x + w / 2, talk_top, 13 * u, GREY, { align = "center" })
    end
end

local function paint_app(x, y, w, h)
    local u = w / 336 -- the app is 336 units wide
    UI.draw.rect(x, y, w, h, BACK)
    local left, inside, bottom = x + 14 * u, w - 28 * u, y + h - 30 * u
    local agent = app.agent and agent_of(app.agent)
    if app.settings then
        draw_settings(left, y + 18 * u, inside, u)
    elseif agent == nil then
        draw_list(left, y + 18 * u, inside, bottom, u)
    else
        draw_talk(agent, left, y + 18 * u, inside, bottom, u)
    end
    local hint = writing and "Enter: send, Esc: cancel" or app.pad and "B: back" or "Backspace: back"
    put(hint, x + w / 2, y + h - 24 * u, 12 * u, GREY, { align = "center" })
end

-- The pets outside of the phone, side by side. The player is told of a question by the
-- phone: during a mission, the pet does not wave either.
local PETS_ON_SCREEN = 3
local function pets_on_screen()
    local shown, moved = {}, app.open and app.placing
    if not moved and (settings.pets == "off" or app.open or player.scene or player.idle
        or vise.gameui.phone.is_open()) then
        return shown
    end
    for _, agent in ipairs(agents) do
        local status = status_of(agent)
        local wanted = status == STATUS.busy and settings.pets ~= "news" or cheering(agent) or status == STATUS.question and not player.busy
            or settings.pets == "all" and status == STATUS.idle or moved
        if wanted and #shown < PETS_ON_SCREEN and PETS[kind_of(agent)] ~= nil then
            table.insert(shown, agent)
        end
    end
    return shown
end

local function draw_pets_on_screen()
    local shown, s, words = pets_on_screen(), settings.size, settings.doing == "all"
    if #shown == 0 then
        return
    end
    local w, h, step = UI.draw.width(), UI.draw.height(), (words and 215 or 84) * s
    local x, y = place_of_pets()
    if x > 0.5 then
        step = -step -- from the side of the screen to its middle
    end
    x = math.clamp(x * w, math.abs(step) / 2, w - math.abs(step) / 2)
    y = math.clamp(y * h, 75 * s, h - 6)
    for _, agent in ipairs(shown) do
        local pet, name = PETS[kind_of(agent)], agent.contact.name
        local letters = words and #name + #(doing_of(agent) or "") or 0
        if UI.draw.count() + #pet.body + #pet.legs + 14 + letters > UI.draw.GAME.max_per_frame then
            return -- no room left in this frame
        end
        if words then
            draw_pet(agent, x, y - 26 * s, 4 * s, { size = 13 * s, width = 190 * s })
            draw_tag({ name }, x, y, 12 * s, pet.color)
        else
            draw_pet(agent, x, y, 4 * s)
        end
        x = x + step
    end
end

local function draw_app(dt)
    watch_letters()
    wrap_left = WRAPPED_A_FRAME
    follow_pets(dt)
    draw_pets_on_screen()
    if not app.open or typing ~= nil then
        return
    end
    if draw_on_glass(paint_app) then
        app.off_glass = 0
        return
    end
    -- No phone to draw on for a second: a panel on the left of the screen.
    app.off_glass = app.off_glass + dt
    if app.off_glass > 1 then
        local h = UI.draw.height() * 0.6
        local w = h * GLASS_W / GLASS_H
        paint_app(UI.draw.width() * 0.1, UI.draw.height() * 0.2, w, h)
    end
end

UI.hud(draw_app)

local since_poll = 0
vise.on_tick(function(dt)
    if not run_keyboard(dt) then
        follow_pets(0)
        if #pets_on_screen() > 0 then
            UI.tick(dt) -- the kit draws them
        end
    end
    run_app(dt)
    tell_writing(dt)
    since_poll = since_poll + dt
    if since_poll >= POLL_SECONDS then
        watch_player(since_poll)
        since_poll = 0
        read_inbox()
        keep_tile()
    end
    next_banner(dt)
end)

vise.on_unload(function()
    leave_glass()
    free_glass()
end)

vise.log("angelia: ready")
