# Angelia: Claude in your GTA 6 phone

You play GTA 6 while your coding agent works: Claude Code, Codex, Antigravity, or any agent
[Diaulos](https://github.com/Dr1mS/Diaulos) connects. When it has a question, your character's
phone gets a text with the possible answers. Pick one, or type your own, and the agent goes
back to work. An Angelia app on the phone's home screen lists your agents, shows what each one
is doing with a small animated pet, and lets you write to them first.

[![Claude asks what to do next on the in-game phone, and the player answers from the beach](docs/demo.webp)](https://cdn.jsdelivr.net/gh/Dr1mS/Angelia@main/docs/demo.mp4)

[Watch the whole demo](https://cdn.jsdelivr.net/gh/Dr1mS/Angelia@main/docs/demo.mp4) (52 seconds). Claude, Codex and Antigravity were really
there; the work they talk about was made up for the video. It was filmed with a VISE 1.1.0
patched on our side for the two Messages problems listed in [Limits](#limits). The mod does
not need that patch: with the official VISE, you get those two limits.

| The answers in Messages | The Angelia app | A conversation in the app |
| --- | --- | --- |
| ![Three answers to pick from](docs/screenshots/02-claude-choices.jpg) | ![The three agents and what they are doing](docs/screenshots/05-angelia-app.jpg) | ![The texts and the replies](docs/screenshots/06-claude-thread.jpg) |

```
your agent ── Diaulos ── relay.py ── VISE ── the in-game Messages app
```

In ancient Greek, *angelia* (ἀγγελία) is the message, the news someone brings.
[Diaulos](https://github.com/Dr1mS/Diaulos), which carries it, is named after a race there
and back.

Status: the first round trip worked in the game on December 27, 2026, on a single PC
(Windows 11, GTA 6 1.0.2.1). It now runs there with Tequila 0.8.0 in native mode and a VISE
1.2.0 patched for the first two [Limits](#limits). It has not been tried anywhere else.
Texts, replies, the reply window, banners and the app drawn on the phone all work in the game,
with Claude Code, Codex and Antigravity.

This is an unofficial fan project, not affiliated with or endorsed by Anthropic, Rockstar
Games or Take-Two. The Claude contact picture is fan art of Claude Code's mascot. The
pictures of the other agents are characters drawn for this mod, not their logos.

## Install

You need Windows, GTA 6 offline with a launcher VISE knows, and at least one agent: Claude
Code (2.1.234 or later), the Codex CLI (0.149.0 or later), or Antigravity. Claude Code is not
required. Diaulos also connects Mistral Vibe, not tried on Windows yet, and
[your own scripts](https://github.com/Dr1mS/Diaulos#addresses-and-commands).

<a name="let-claude-code-do-it"></a>

### Let your agent do it

Close the game, then paste this into Claude Code, Codex, Antigravity or another agent that can
run commands on your PC. It looks at what you already have, shows you its plan, and waits for
your OK before it changes anything.

```text
Install Angelia for me: the mod that lets you text me on the in-game phone of GTA 6.
Its page is https://github.com/Dr1mS/Angelia. Read its README first.

Rules:
- Start by looking only. Then tell me what is missing, what you will download and from
  which page, and which files you will add or replace. Wait for my OK.
- Download only from the GitHub pages named here, and Python from python.org.
- The game and its launcher must be closed. Check it, and ask me to close them: never
  close them yourself.
- Before you replace or change a file, copy it to a backup folder and tell me where it is.
- Leave the game's own files, my saves and my antivirus alone, and do not use
  administrator rights.
- If a step fails, or does not match what you see, stop and tell me.

Steps:
1. Check that Python 3.8 or later is installed.
2. Find the folder of the program that runs the game (tequila.exe, vodka.exe, larp.exe...).
   The table in the README of https://github.com/letilav0/VISE says where it is for each
   launcher. Show me the folder and let me confirm it, even if you find only one. If my
   launcher is Coroq or Kelvaroq, stop there: Angelia has not been tried with them.
3. VISE: if that folder has plugins\vise-luau.asi, keep it as it is, without updating it.
   If not, take VISE-Runner-Bundle-1.1.0-windows-x64.zip from
   https://github.com/letilav0/VISE/releases/tag/v1.1.0, check it against SHA256SUMS.txt
   there, extract it to a new folder and run from it:
   .\Install-VISE.cmd /install "<the folder of step 2>" --no-trainer
   Then check that vise.ini says enable_luau_watch = true.
4. Diaulos connects my agents. Ask me which ones I want to use, and keep what is already
   connected: diaulos in "claude plugin list" or agent-bridge in "claude mcp list" for
   Claude Code, diaulos in "codex mcp list" for Codex, agent-bridge in
   %USERPROFILE%\.gemini\config\hooks.json for Antigravity.
   If only Claude Code is missing, run:
   claude plugin marketplace add Dr1mS/Diaulos
   claude plugin install diaulos@diaulos
   If another one is missing, extract the source code (zip) of
   https://github.com/Dr1mS/Diaulos to a new folder and run from it:
   powershell -ExecutionPolicy Bypass -File .\install.ps1
   It adds itself to the settings of the agents, and keeps a copy of each settings file
   next to it, ending in .bak-agent-bridge.
5. Angelia: if I already have a copy, compare its files with the latest release, and keep
   it if it is the same or newer. If not, ask me where to put it, then extract there, in a
   new folder, the source code (zip) of https://github.com/Dr1mS/Angelia/releases/latest
   Only one relay can run at a time: if relay.py is already running from another copy, ask
   me to close its window before I start the new one.
6. If I do not use Tequila Launcher, write the folder of step 2 in relay\game-folder.txt,
   next to relay.py, on one line.
7. Tell me what you did and where the backups are. Then tell me how to play with it: the
   "Use" part of Angelia's README, starting with a new session of my agent.
```

### By hand

1. **Python** 3.8 or later, from [python.org](https://www.python.org/downloads/).
2. **Diaulos** links your agent to other programs. In Claude Code 2.1.275 or later:
   `/plugin install diaulos --marketplace Dr1mS/Diaulos`. For Codex, Antigravity or several
   agents, run [its installer](https://github.com/Dr1mS/Diaulos#with-the-installer), then
   restart their sessions.
3. **VISE** loads the mods. With the game closed, follow
   [its install steps](https://github.com/letilav0/VISE#install-30-seconds).
4. **Angelia**: extract the source code (zip) of the
   [latest release](https://github.com/Dr1mS/Angelia/releases/latest) where you like.

## Use

1. Double-click **`Start Angelia.cmd`** and leave its window open. It finds the game in the
   settings of Tequila Launcher and copies the mod there. With another launcher, it asks once
   for the folder where VISE is installed. In a terminal: `python relay/relay.py`.
2. Start the game and load a save. The window says "game linked".
3. Tell your agent: "Ask me your questions through Diaulos at `ext:gta`: the
   question with its question mark, then the choices numbered 1) 2) 3), one per line."
4. When the text arrives, press Up while the notification is on screen: it opens the
   conversation. The contact has the name of the agent, such as "Claude" or "Codex", or
   "Claude · folder" when several sessions write to you. To choose the name yourself, start
   the relay with `--name "claude:my_session=Boss"`.
5. Pick a reply. **Something else...** opens a small window over the game, where you type:
   Enter sends, Esc cancels. The window takes the keyboard, so the game and its overlays
   should not react to what you type. With a controller, an on-screen keyboard opens instead:
   D-pad and A type, X deletes, Y sends, B cancels. To type in the conversation itself, open
   **Settings** in the app and set **Type your texts** to "On the phone": it knows the layout
   and the accents of your keyboard. See [Limits](#limits) first.
6. Open **Angelia** on the phone's home screen to see every session Diaulos can reach, and
   whether it is working, ready or waiting for your answer. Up and Down move, Enter opens,
   Backspace goes back (D-pad, A and B on a controller). **Write a message...** starts a
   conversation from the game.
7. In the app, a message too long for the screen opens on its first page: Down reads on, up to
   the answers, and Up goes back, to the older texts too. Enter goes straight to the answers.

A message without numbered choices arrives as a plain text, handy for "I'm done".

### The pets

Claude Code, Codex and Antigravity each have a pet, from
[Paros](https://github.com/Dr1mS/Paros). It looks up while the agent works, with the tool in
use above its head ("Edit · relay.py", "Bash · Run the tests"), waves when it has a question
for you, jumps when the turn is over, and sleeps when the session is closed.

![The app with three agents at work, two conversations with their pet, and the settings](docs/pets-app.png)

![Each pet at work, when it has just finished, at rest, asleep, and with a question](docs/pets-moods.png)

These two pictures were drawn from the mod's own drawing code, outside of the game: in the
game, the letters are those of GTA 6.

They live in the app. To keep an eye on them while you play, open **Settings** at the bottom
of the app and set **Pets on the screen** to "At work", "Always", or "For news": they then only
come when they have a question or have just finished. Up to three show at once.
They leave while the phone is out, during cutscenes and when the idle camera takes over.
**Their place** picks a corner, and **Move them...** lets you put them anywhere with the
arrows (D-pad on a controller).

On the screen, a pet comes without a text. For its name and what it is doing, set **Show what
agents do** to "Everywhere", or to "Off" to hide it in the app too. It only shows the name of
the tool, with the name of the file or the short description the agent gave: never the
command, the text it searches or the address it opens.

### During a mission

While you are in a mission, in a cutscene or wanted by the police, texts still arrive, but
without a notification. It comes about 8 seconds after things calm down. The agent is told
once that you are busy, never why, so that it goes on with something else. If something
cannot wait, a message that starts with `URGENT:` is announced at once, except in a cutscene.
To get every notification at once, turn off **Quiet in missions** in the settings.

**Your reply is not a permission.** Diaulos presents every message as coming from a
teammate. You can pick an option, but the permission prompts of your agent stay on the PC.

The pictures are in `game/icons`: `claude.png` for Claude Code, `codex.png`, `agy.png` for
Antigravity, `vibe.png`, and `default.png` for the others and the app. Replace them, or add
`ext.png` for your scripts (256 px, with transparent corners: the phone does not round them),
then restart the relay.

To start over with empty conversations, before recording a video for example, stop the relay
and start it with `python relay/relay.py --clear`. Only the agents' texts go: the game's own
messages and your save are not touched.

**Conversations come back with the game.** VISE forgets them when the game closes, so Angelia
keeps the last 10 texts of the 8 newest conversations and gives them back at the next start.
They stay on this PC, in `scripts/.data/angelia.json`, and `--clear` erases them. A conversation
that ends with a text of the agent shows as unread again. With very long messages, fewer come
back: one can count for 6 of the 10 texts, and VISE keeps 64 KB for each script.

**A Claude session can sleep.** The Claude app stops a session that has nothing to do. It stays
in the app, and what you write to it is kept for up to a day, then delivered when it wakes up.

## Limits

- 7 choices per question plus the open reply, 63 bytes per choice, 6 texts of 240 bytes per
  message in Messages, 200 bytes for an open reply. A choice that is too long is cut on its
  button and written in full in the text. The app shows up to 8000 bytes of a message.
- One question at a time per session. The next one waits for your reply.
- Conversations sit at the bottom of the Messages list: VISE adds them after the game's own
  ([VISE issue 554](https://github.com/letilav0/VISE/issues/554)).
- In the Messages app, two conversations of agents do not open one after the other: open one
  of the game's own in between, or take the phone out again. This comes from VISE (up to 1.2.0), not
  from the mod. The Angelia app has no such limit: go from one agent to the next there.
- The app takes the phone's screen while it is open. The game's own button hints stay in the
  corner. If no phone is found in the character's hand, the app shows as a panel on the left.
- The app draws with the game's own sprites, one per letter, and the game shows 400 a frame
  for all mods. That is about 300 letters: a longer conversation is read page by page.
- The reply window needs the game in borderless or windowed mode.
- When you type on the phone, the game does not react to your keys, but nothing keeps them from
  your launcher and your other mods: a letter that opens a menu there still opens it. In VODKA
  Continued, for one, V opens the map. That is why the window is the first choice. Caps Lock
  has no effect there, and a change of keyboard layout needs a restart of the relay. To keep the
  keys from them, see [Quiet keys](#quiet-keys).
- What an agent is doing is only known for the Claude Code, Codex and Antigravity sessions on
  this PC. The relay reads it from the journals these programs already keep there, a second or
  so late. A turn with nothing new for 10 minutes counts as over for Codex and Antigravity.
- VISE keeps 16 texts per conversation, and shows wrong ones past that. Angelia starts the
  conversation again with its last 6 texts before it is full.
- VISE and Angelia do not show in Tequila Launcher's Mods tab, which only lists the `.dll`
  and `.asi` files of its `mods` folder. They work all the same.

<a name="quiet-keys"></a>

## Quiet keys (optional)

`native/angelia_keys.c` is a small DLL for those who type on the phone. While you type, the
launcher and the mods of its `mods` folder do not get the keys. The rest of the time it changes
nothing. The other scripts of VISE still get them.

It was tried with VODKA Continued 1.1.4 only, not with Tequila. To use it, close the game, run
`native/build.cmd` (it needs Visual Studio's C++ build tools), and put `angelia_keys.dll` in the
launcher's `mods` folder. `angelia_keys.log`, next to it, says what it found.

## Why files and not a port

VISE has a local HTTP access (DevBridge), off by default. In native mode, Tequila starts two
`tequila.exe` processes, a wrapper and then the game, and VISE loads in both. The wrapper
takes the port first and the game can no longer open it ("failed to bind" in `vise.log`).
So the relay goes through two files in VISE's `scripts` folder, and the local access stays
off. `enable_luau_watch` must stay `true` in `vise.ini`.

## The path of a text

| Step | Where |
| --- | --- |
| The session writes to `ext:gta` | Diaulos, the `send` tool, then `send()` in `bridge.py` |
| The relay gets the message | Diaulos, `watch()` in `bridge.py`, read by `Diaulos._read` in `relay/relay.py` |
| It separates the text and the choices | `relay.py`: `parse_message`, `for_game`, `split_texts`, `contact_names` |
| It writes `scripts/angelia_inbox.luau` | `relay.py`: `Game.write` |
| VISE hot-reloads that file | VISE, `plugins/luau/src/directory_watch.cpp` and `plugin.cpp` |
| The mod reads the inbox and creates the text | `game/angelia.luau`: `read_inbox`, `show` |
| The library hands it to the phone | VISE, `scripts/lib/phone_comms.luau`: `native_sms_sync`, `native_sms_sync_replies` |
| VISE fills the Messages app | natives `VISE::_SMS_SEND` and `VISE::_SMS_SET_REPLIES`, `core/src/phone_comms.cpp` and `core/src/game_ui.cpp` |
| Your choice is picked up on a tick | `phone_comms.luau`: `poll_native_messenger`, then `on_reply` in `angelia.luau` |
| An open reply is typed | `relay/reply_window.py`, opened by `Relay.ask`; with a controller, `open_keyboard` in `angelia.luau`, with `UI.keyboard` from VISE's `ui_kit`; on the phone, `run_writing` in `angelia.luau`, with the keys of `typing_keys` in `relay.py` |
| The app lists the agents | `relay.py`: `Relay.look`, then `run_app` and `draw_app` in `angelia.luau` |
| A pet says what its agent is doing | `relay.py`: `agents_doing`, `describe`, then `draw_pet` in `angelia.luau` |
| A text waits for the end of a mission | `angelia.luau`: `watch_player`, `next_banner`; `relay.py`: `Relay.tell_busy` |
| The keys are kept from the launcher and its mods | `tell_writing` in `angelia.luau`, then `native/angelia_keys.c`, if you installed it |
| The mod writes it to `scripts/.data/angelia.json` | `angelia.luau`: `publish`, with `vise.storage` |
| The relay reads it | `relay.py`: `Game.read`, `Relay.collect` |
| The reply wakes the session | `relay.py`: `Diaulos.send`, then `bridge.py send` |

## Uninstall

Stop the relay, then delete the files whose name starts with `angelia` and
`.data/angelia.json` from VISE's `scripts` folder, and `angelia_keys.dll` from the launcher's
`mods` folder if you put it there.

## License

[Apache-2.0](LICENSE). The mod calls [VISE](https://github.com/letilav0/VISE) (MIT) and
ships none of its files. Drawing the app on the phone's screen was learned from
[VIPhoneApp](https://github.com/grosskeks/VIPhoneApp) (CC BY 4.0) and
[Snake](https://github.com/grosskeks/Snake) (MIT), by grosskeks.

## Tests

```powershell
python tests/test_angelia.py
```

The phone, the keyboard and VISE are fakes there, and the script runs in Lua 5.4, not in
Luau. Without a Lua 5.4 library (Wireshark's, or the `LUA54` variable) the round trip tests
are skipped. The last test goes through the real Diaulos.
