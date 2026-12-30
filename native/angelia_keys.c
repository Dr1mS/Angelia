// Optional: while a text is typed on the phone, its keys only reach Angelia. Without it, the launcher and
// the other mods hear them too: a letter can open a menu, or the map.
//
// angelia.luau keeps a count in scripts/.data/angelia.json that rises every second while it takes a text
// ("writing"), and false after it. While it rises, this DLL:
//   - gives the game a controller at rest: launchers turn the keyboard into one;
//   - tells the launcher and the mods of this folder that no key is down;
//   - takes the key presses out of the messages of the game's window;
//   - takes the turn of ViceHook's keyboard, for the mods that get their keys from it.
// VISE reads the keys by itself, so Angelia still gets them. Any other script of VISE does too.
//
// Build it with build.cmd, and put angelia_keys.dll in the launcher's `mods` folder, with the game closed.
// Tried with VODKA Continued 1.1.4 and ViceHook. Not tried with Tequila. What it finds is written to
// angelia_keys.log, next to it: what a launcher does not have is left alone.

#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <tlhelp32.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static HMODULE self;
static wchar_t folder[MAX_PATH], log_path[MAX_PATH], state_path[MAX_PATH];
static volatile LONG writing;

static void log_line(const char *format, ...) {
    FILE *f = _wfopen(log_path, L"a");
    if (!f) return;
    va_list args;
    va_start(args, format);
    vfprintf(f, format, args);
    va_end(args);
    fputc('\n', f);
    fclose(f);
}

// ---------------------------------------------------------------- is a text being typed?

#define STALE 30000000ull   // 3 s: the count no longer rises. The game is paused, or the script has stopped.

static ULONGLONG ticks_of(FILETIME t) { return (ULONGLONG)t.dwHighDateTime << 32 | t.dwLowDateTime; }

static int is_writing(void) {
    static ULONGLONG seen;
    static int answer;
    WIN32_FILE_ATTRIBUTE_DATA info;
    FILETIME now;
    if (!GetFileAttributesExW(state_path, GetFileExInfoStandard, &info)) return 0;
    ULONGLONG changed = ticks_of(info.ftLastWriteTime);
    GetSystemTimeAsFileTime(&now);
    if (ticks_of(now) > changed + STALE) return 0;
    if (changed == seen) return answer;
    HANDLE f = CreateFileW(state_path, GENERIC_READ, FILE_SHARE_READ | FILE_SHARE_WRITE | FILE_SHARE_DELETE, NULL,
                           OPEN_EXISTING, 0, NULL);
    if (f == INVALID_HANDLE_VALUE) return answer;
    DWORD size = GetFileSize(f, NULL), got = 0;
    char *text = size != INVALID_FILE_SIZE && size < 16 << 20 ? malloc((size_t)size + 1) : NULL;
    if (text && ReadFile(f, text, size, &got, NULL)) {
        text[got] = 0;
        // Inside a text, the quotes have a backslash before them: only the real key matches.
        const char *key = strstr(text, "\"writing\":");
        answer = key && atoi(key + 10) > 0;
        seen = changed;
    }
    free(text);
    CloseHandle(f);
    return answer;
}

// ---------------------------------------------------------------- the keys the launcher and the mods ask for

// A key still down when the text ends stays hidden until it is released: the Enter that sends it is not also a button.
static SHORT WINAPI our_key_state(int key) {
    static volatile BYTE hidden[256];
    SHORT state = GetAsyncKeyState(key);
    if (key < 0 || key > 255) return state;
    if (writing) {
        if (state < 0) hidden[key] = 1;
        return 0;
    }
    if (!hidden[key]) return state;
    if (state >= 0) hidden[key] = 0;
    return 0;
}

// Puts our_key_state in the imports of a module.
static void hide_keys_from(HMODULE module, const wchar_t *name) {
    BYTE *base = (BYTE *)module;
    IMAGE_NT_HEADERS64 *nt = (IMAGE_NT_HEADERS64 *)(base + ((IMAGE_DOS_HEADER *)base)->e_lfanew);
    DWORD imports = nt->OptionalHeader.DataDirectory[IMAGE_DIRECTORY_ENTRY_IMPORT].VirtualAddress;
    if (!imports) return;
    for (IMAGE_IMPORT_DESCRIPTOR *d = (IMAGE_IMPORT_DESCRIPTOR *)(base + imports); d->Name; d++) {
        if (_stricmp((char *)(base + d->Name), "user32.dll") != 0 || !d->OriginalFirstThunk) continue;
        ULONGLONG *names = (ULONGLONG *)(base + d->OriginalFirstThunk);
        void **slot = (void **)(base + d->FirstThunk);
        for (; *names; names++, slot++) {
            DWORD before;
            if (*names >> 63 || *slot == (void *)our_key_state) continue;
            if (strcmp((char *)((IMAGE_IMPORT_BY_NAME *)(base + *names))->Name, "GetAsyncKeyState") != 0) continue;
            if (!VirtualProtect(slot, sizeof *slot, PAGE_READWRITE, &before)) continue;
            InterlockedExchangePointer(slot, (void *)our_key_state);
            VirtualProtect(slot, sizeof *slot, before, &before);
            log_line("keys hidden from %ls while typing", name);
        }
    }
}

// Calls `use` for each mod of our folder that is loaded. By name: some loaders run a copy from another folder.
static void each_mod(void (*use)(HMODULE module, const wchar_t *name)) {
    MODULEENTRY32W m = {sizeof m};
    wchar_t path[MAX_PATH];
    HANDLE all = CreateToolhelp32Snapshot(TH32CS_SNAPMODULE, GetCurrentProcessId());
    if (all == INVALID_HANDLE_VALUE) return;
    for (BOOL ok = Module32FirstW(all, &m); ok; ok = Module32NextW(all, &m)) {
        if (m.hModule == self || _snwprintf_s(path, MAX_PATH, _TRUNCATE, L"%s%s", folder, m.szModule) < 0) continue;
        if (GetFileAttributesW(path) != INVALID_FILE_ATTRIBUTES) use(m.hModule, m.szModule);
    }
    CloseHandle(all);
}

static void hide_from_mod(HMODULE module, const wchar_t *name) {
    if (_wcsicmp(name, L"ViceHook.dll") != 0) hide_keys_from(module, name);   // it has its own way, below
}

// ---------------------------------------------------------------- ViceHook

// It gives no key press to a mod whose turn is under the one of another. Each mod gets a turn, and ours goes on top.
typedef int (*PushFn)(HMODULE module, const char *name, UINT32 block);
typedef BOOL (*PopFn)(int id);
static PushFn push_turn;
static PopFn pop_turn;
static int turns[48], turn_count;

static void push_mod(HMODULE module, const wchar_t *name) {
    (void)name;
    int id = turn_count < 47 ? push_turn(module, "waits for Angelia", 0) : 0;
    if (id) turns[turn_count++] = id;
}

static void take_turn(int take) {
    if (!push_turn || !pop_turn || take == (turn_count > 0)) return;
    if (take) {
        each_mod(push_mod);
        int id = push_turn(self, "Angelia", 0);
        if (id) turns[turn_count++] = id;
    } else {
        while (turn_count) pop_turn(turns[--turn_count]);
    }
}

// ---------------------------------------------------------------- the messages of the game's window

static LRESULT CALLBACK on_message(int code, WPARAM wp, LPARAM lp) {
    MSG *m = (MSG *)lp;
    if (code == HC_ACTION && writing && m->message == WM_KEYDOWN) m->message = WM_NULL;
    return CallNextHookEx(NULL, code, wp, lp);
}

// ---------------------------------------------------------------- the controller

// The game reads it from GameInput, and VODKA answers with its own version of that interface, where the keyboard is
// already mixed in. GetGamepadState is wrapped there.
typedef struct {
    UINT32 buttons;
    float triggers[2], sticks[4];
} Gamepad;

typedef unsigned char (*GamepadFn)(void *reading, Gamepad *out);
typedef HRESULT (*CreateFn)(void **out);
typedef HRESULT (*CurrentReadingFn)(void *input, UINT32 kind, void *device, void **out);
typedef ULONG (*ReleaseFn)(void *object);

#define KIND_GAMEPAD 0x00040000u
#define SLOT_RELEASE 2
#define SLOT_CURRENT_READING 4
#define SLOT_GAMEPAD_STATE 22

static GamepadFn original;

static unsigned char our_gamepad(void *reading, Gamepad *out) {
    unsigned char ok = original(reading, out);
    if (ok && out && writing) memset(out, 0, sizeof *out);
    return ok;
}

static int inside(ULONG_PTR p, const BYTE *base, ULONG_PTR size) { return p >= (ULONG_PTR)base && p < (ULONG_PTR)base + size; }

static int is_name(const char *s) {
    int n = 0;
    while (n < 64 && s[n] >= 0x20 && s[n] <= 0x7e) n++;
    return n > 4 && n < 64 && s[n] == 0;
}

// The copy of the game that VODKA loads. Its import directory points to the empty entry at the end: the real ones are
// before it. GameInputCreate (GameInput.dll, #1) is the address that VODKA wrote there.
static CreateFn find_create(const BYTE *game, DWORD size, const BYTE *host, DWORD host_size) {
    IMAGE_NT_HEADERS64 *nt = (IMAGE_NT_HEADERS64 *)(game + ((IMAGE_DOS_HEADER *)game)->e_lfanew);
    DWORD end = nt->OptionalHeader.DataDirectory[IMAGE_DIRECTORY_ENTRY_IMPORT].VirtualAddress;
    if (!end || end >= size) return NULL;
    for (DWORD at = end - sizeof(IMAGE_IMPORT_DESCRIPTOR); at > 0x1000 && at < size; at -= sizeof(IMAGE_IMPORT_DESCRIPTOR)) {
        const IMAGE_IMPORT_DESCRIPTOR *d = (const IMAGE_IMPORT_DESCRIPTOR *)(game + at);
        if (!d->Name || d->Name >= size - 64 || !d->FirstThunk || d->FirstThunk >= size) break;
        const char *dll = (const char *)(game + d->Name);
        if (!is_name(dll)) break;
        if (_strnicmp(dll, "gameinput", 9) != 0 || !d->OriginalFirstThunk || d->OriginalFirstThunk >= size) continue;
        const ULONGLONG *names = (const ULONGLONG *)(game + d->OriginalFirstThunk);
        const ULONGLONG *slots = (const ULONGLONG *)(game + d->FirstThunk);
        for (int i = 0; i < 64 && names[i]; i++) {
            if (names[i] >> 63 && (names[i] & 0xffff) == 1)
                return inside((ULONG_PTR)slots[i], host, host_size) ? (CreateFn)(ULONG_PTR)slots[i] : NULL;
        }
    }
    return NULL;
}

// 1: done. 0: not yet. -1: this launcher does it in another way.
static int wrap_gamepad(void) {
    const BYTE *host = (const BYTE *)GetModuleHandleW(NULL), *game = NULL;
    DWORD host_size = ((IMAGE_NT_HEADERS64 *)(host + ((IMAGE_DOS_HEADER *)host)->e_lfanew))->OptionalHeader.SizeOfImage;
    DWORD game_size = 0, before;
    MODULEENTRY32W m = {sizeof m};
    HANDLE all = CreateToolhelp32Snapshot(TH32CS_SNAPMODULE, GetCurrentProcessId());
    if (all == INVALID_HANDLE_VALUE) return 0;
    for (BOOL ok = Module32FirstW(all, &m); ok && !game; ok = Module32NextW(all, &m)) {
        if (_wcsnicmp(m.szModule, L"larp-image-", 11) != 0) continue;
        game = m.modBaseAddr;
        game_size = m.modBaseSize;
    }
    CloseHandle(all);
    CreateFn create = game ? find_create(game, game_size, host, host_size) : NULL;
    void *input = NULL, *reading = NULL;
    if (!create || FAILED(create(&input)) || !input) return 0;
    CurrentReadingFn current = (*(CurrentReadingFn **)input)[SLOT_CURRENT_READING];
    if (FAILED(current(input, KIND_GAMEPAD, NULL, &reading)) || !reading) return 0;
    void **table = *(void ***)reading;
    int done = -1;
    if (inside((ULONG_PTR)table[SLOT_GAMEPAD_STATE], host, host_size) &&
        VirtualProtect(&table[SLOT_GAMEPAD_STATE], sizeof(void *), PAGE_READWRITE, &before)) {
        original = (GamepadFn)table[SLOT_GAMEPAD_STATE];
        InterlockedExchangePointer(&table[SLOT_GAMEPAD_STATE], (void *)our_gamepad);
        VirtualProtect(&table[SLOT_GAMEPAD_STATE], sizeof(void *), before, &before);
        done = 1;
    }
    ((ReleaseFn)table[SLOT_RELEASE])(reading);
    return done;
}

// ---------------------------------------------------------------- start

static DWORD WINAPI wait_for_game(void *unused) {
    (void)unused;
    int done = 0;
    for (int i = 0; i < 1200 && !done; i++, Sleep(500)) done = wrap_gamepad();   // up to 10 minutes
    log_line(done == 1 ? "controller held while typing" : "controller not found: the game still gets its buttons");
    DWORD process = 0, thread = 0;
    for (; process != GetCurrentProcessId(); Sleep(500))   // the window in front is the game's, not one of VISE's
        thread = GetWindowThreadProcessId(GetForegroundWindow(), &process);
    if (!SetWindowsHookExW(WH_GETMESSAGE, on_message, NULL, thread)) {
        log_line("no hook on the window (%lu): the launcher still gets its shortcuts", GetLastError());
        return 0;
    }
    log_line("key messages held while typing");
    Sleep(INFINITE);   // the hook lasts as long as this thread
    return 0;
}

static DWORD WINAPI watch(void *unused) {
    (void)unused;
    HMODULE vicehook = NULL;
    for (int i = 0; !vicehook && i < 600; i++, Sleep(100)) vicehook = GetModuleHandleW(L"ViceHook.dll");
    if (vicehook) {
        push_turn = (PushFn)(void *)GetProcAddress(vicehook, "inputOwnerPush");
        pop_turn = (PopFn)(void *)GetProcAddress(vicehook, "inputOwnerPop");
    }
    log_line(push_turn && pop_turn ? "ViceHook found" : "no ViceHook with turns: its mods still get the keys");
    hide_keys_from(GetModuleHandleW(NULL), L"the launcher");
    for (;; Sleep(120)) {
        int now = is_writing();
        if (now && !writing) each_mod(hide_from_mod);   // those loaded since the last text too
        writing = now;
        take_turn(now);
    }
}

BOOL WINAPI DllMain(HINSTANCE instance, DWORD reason, void *reserved) {
    (void)reserved;
    if (reason != DLL_PROCESS_ATTACH) return TRUE;
    DisableThreadLibraryCalls(instance);
    self = instance;
    // .../mods/angelia_keys.dll -> .../mods/ and .../scripts/.data/angelia.json
    GetModuleFileNameW(instance, folder, MAX_PATH);
    wchar_t *slash = wcsrchr(folder, L'\\');
    if (!slash) return TRUE;
    slash[1] = 0;
    if (_snwprintf_s(log_path, MAX_PATH, _TRUNCATE, L"%sangelia_keys.log", folder) < 0 ||
        _snwprintf_s(state_path, MAX_PATH, _TRUNCATE, L"%s..\\scripts\\.data\\angelia.json", folder) < 0) return TRUE;
    DeleteFileW(log_path);
    HANDLE t = CreateThread(NULL, 0, watch, NULL, 0, NULL);
    if (t) CloseHandle(t);
    t = CreateThread(NULL, 0, wait_for_game, NULL, 0, NULL);
    if (t) CloseHandle(t);
    return TRUE;
}
