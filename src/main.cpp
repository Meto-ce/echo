// echo host: owns the window, input, tray and the Direct2D surface.
// All layout, state and logic live in the Python process on the other end of the bridge.
#include <windows.h>
#include <windowsx.h>
#include <shellapi.h>
#include <commdlg.h>
#include <shlobj.h>
#include <shobjidl.h>
#include <ole2.h>
#include <wininet.h>
#include <dwmapi.h>
#include <mmsystem.h>
#include <algorithm>
#include <cmath>
#include <cstdio>
#include <cstdlib>
#include <string>
#include <vector>
#include "bridge.h"
#include "gfx.h"
#include "json.h"
#include "scene.h"

using namespace echo;

namespace {

constexpr UINT kTrayMessage = WM_APP + 1;
constexpr UINT kFrameTimer = 1;
constexpr UINT kMenuPanel = 1, kMenuReload = 2, kMenuFolder = 3, kMenuQuit = 4;
constexpr UINT kMenuExport = 5, kMenuImport = 6, kMenuReset = 7, kMenuDoctor = 8;
constexpr UINT kMenuStartup = 9, kMenuUpdate = 10, kMenuMonitor = 11;
constexpr UINT kOutsideClick = WM_APP + 2;
constexpr UINT kBridgeData = WM_APP + 3;
constexpr UINT kShowInstance = WM_APP + 4;
constexpr UINT kMenuSettings = 12, kMenuGame = 13;
constexpr int kAppIcon = 101;
constexpr wchar_t kWindowClass[] = L"echoOverlay";
constexpr int kHotkeyId = 0xEC40, kGameHotkeyId = 0xEC41, kSelectHotkeyId = 0xEC42;

// What Python decided about the window. The defaults show a normal notch, which
// is also what applies whenever Python is not running.
struct Presence {
    bool hide{};     // full screen or gaming: not on screen
    bool reveal{};   // ...but the top edge of the display brings it back
    bool through{};  // clicks go to whatever is underneath
    bool game{};
    int alpha{255};
    int offsetX{}, offsetY{};
    int monitor{};   // 0 is the primary display, 1..n a specific one
};

struct Host {
    Graphics gfx;
    Surface surface;
    Scene scene;
    Bridge bridge;
    HWND hwnd{};
    std::wstring root;
    float scale{1};
    int width{900}, height{560};
    bool visible{true};
    bool tracking{false};
    bool dirty{true};
    bool bridgeFailed{};
    std::wstring bridgeError;
    ULONGLONG lastTick{};
    int outstanding{};
    NOTIFYICONDATAW tray{};
    UINT taskbarCreated{};
    bool firstFrame{};
    bool pythonGone{};
    bool buttonDown{};
    bool dragging{};          // a shelf file is being dragged out
    bool typing{};
    HWND previousForeground{};
    D2D1_RECT_F lastBounds{};
    bool hasLastBounds{};
    LARGE_INTEGER clockFrequency{};
    int requestedFps{60};
    int timerFps{60};
    ULONGLONG boostUntil{};
    ULONGLONG bridgeRestartAt{};
    bool autostart{};
    Presence presence;
    bool shown{true};         // the window is actually on screen
    bool revealed{};          // brought back over a full-screen app by the top edge
    bool forced{};            // the user asked to see it over a full-screen app
    bool menuOpen{};
    bool finePeriod{};
    bool fullRepaint{};
    HWND fullWindow{};        // the full-screen window on the notch's display
    std::string full{"none"};
    std::string process;
    std::string lastEnv;
    ULONGLONG nextWatch{};
    ULONGLONG nextTopmost{};
    ULONGLONG edgeSince{};
    ULONGLONG awaySince{};
    ULONGLONG lastAnswer{};
    unsigned failedStarts{};
    bool restarting{};
} host;

// Polling the button on a timer misses fast clicks whenever the frame rate is
// low, so the press is taken from a system-wide hook instead: it arrives whether
// the notch is running at 60 frames or 10.
HHOOK mouseHook{};

LRESULT CALLBACK mouseProc(int code, WPARAM message, LPARAM data) {
    if (code == HC_ACTION && message == WM_LBUTTONDOWN && host.hwnd) {
        const MSLLHOOKSTRUCT* info = reinterpret_cast<MSLLHOOKSTRUCT*>(data);
        POINT local = info->pt;
        ScreenToClient(host.hwnd, &local);
        if (!host.scene.inShape(local.x / host.scale, local.y / host.scale))
            PostMessageW(host.hwnd, kOutsideClick, 0, 0);
    }
    return CallNextHookEx(nullptr, code, message, data);
}

std::string utf8(const std::wstring& text) {
    if (text.empty()) return {};
    const int size = WideCharToMultiByte(CP_UTF8, 0, text.c_str(), int(text.size()), nullptr, 0,
                                         nullptr, nullptr);
    std::string out(std::size_t(size > 0 ? size : 0), '\0');
    WideCharToMultiByte(CP_UTF8, 0, text.c_str(), int(text.size()), out.data(), size, nullptr,
                        nullptr);
    return out;
}

// Typing mode: a system-wide keyboard hook, not window focus.
//
// Asking Windows for the foreground from a background process is refused more
// often than not, and when it is refused no key ever arrives. The hook works
// whatever has focus, so a field in the notch types while the app you were in
// keeps its focus - and every key is swallowed while a field is open, so the
// other app never sees what was meant for the notch.
void sendKey(const char* code);
void pasteIntoField();
void sendCommand(const char* name);
void sendChar(int ch);
void logLine(const std::string& text);

HHOOK keyHook{};

LRESULT CALLBACK keyProc(int code, WPARAM message, LPARAM data) {
    // The media keys are Windows' own: echo only reports that they happened and
    // lets them through, so the volume still changes exactly once.
    if (code == HC_ACTION && (message == WM_KEYDOWN || message == WM_SYSKEYDOWN)) {
        const KBDLLHOOKSTRUCT* key = reinterpret_cast<KBDLLHOOKSTRUCT*>(data);
        switch (key->vkCode) {
        case VK_VOLUME_UP: sendCommand("volume_up"); break;
        case VK_VOLUME_DOWN: sendCommand("volume_down"); break;
        case VK_VOLUME_MUTE: sendCommand("volume_mute"); break;
        default: break;
        }
    }
    if (code == HC_ACTION && host.typing &&
        (message == WM_KEYDOWN || message == WM_SYSKEYDOWN)) {
        const KBDLLHOOKSTRUCT* info = reinterpret_cast<KBDLLHOOKSTRUCT*>(data);
        // Modifiers and every key release always pass: swallowing them left
        // Shift or Ctrl "stuck down" in the app underneath.
        switch (info->vkCode) {
        case VK_SHIFT: case VK_LSHIFT: case VK_RSHIFT:
        case VK_CONTROL: case VK_LCONTROL: case VK_RCONTROL:
        case VK_MENU: case VK_LMENU: case VK_RMENU:
        case VK_LWIN: case VK_RWIN: case VK_CAPITAL:
            return CallNextHookEx(nullptr, code, message, data);
        default: break;
        }
        const bool ctrl = (GetAsyncKeyState(VK_CONTROL) & 0x8000) != 0;
        const bool alt = (GetAsyncKeyState(VK_MENU) & 0x8000) != 0;
        const bool win = ((GetAsyncKeyState(VK_LWIN) & 0x8000) != 0) ||
                         ((GetAsyncKeyState(VK_RWIN) & 0x8000) != 0);
        // AltGr arrives as Ctrl + right Alt and types characters.
        const bool altGr = ctrl && (GetAsyncKeyState(VK_RMENU) & 0x8000) != 0;
        if (ctrl && !alt && !win && info->vkCode == 'V') {
            pasteIntoField();   // into the notch, not the app behind it
            return 1;
        }
        if ((ctrl || alt || win) && !altGr)
            return CallNextHookEx(nullptr, code, message, data);  // shortcuts stay usable
        switch (info->vkCode) {
        case VK_BACK: sendKey("back"); return 1;
        case VK_RETURN: sendKey("enter"); return 1;
        case VK_ESCAPE: sendKey("escape"); return 1;
        case VK_LEFT: sendKey("left"); return 1;
        case VK_RIGHT: sendKey("right"); return 1;
        case VK_HOME: sendKey("home"); return 1;
        case VK_END: sendKey("end"); return 1;
        case VK_DELETE: sendKey("delete"); return 1;
        case VK_TAB: return 1;
        default: break;
        }
        BYTE state[256]{};
        if (GetAsyncKeyState(VK_SHIFT) & 0x8000) state[VK_SHIFT] = 0x80;
        if (GetKeyState(VK_CAPITAL) & 0x01) state[VK_CAPITAL] = 0x01;
        if (altGr) state[VK_CONTROL] = state[VK_MENU] = state[VK_RMENU] = 0x80;
        wchar_t buffer[8]{};
        // The layout of the window the user is in (Arabic, English ...), not of
        // this background thread.
        const HKL layout =
            GetKeyboardLayout(GetWindowThreadProcessId(GetForegroundWindow(), nullptr));
        const int count = ToUnicodeEx(info->vkCode, info->scanCode, state, buffer, 7, 0, layout);
        if (count > 0) {
            for (int index = 0; index < count; ++index) sendChar(int(buffer[index]));
            return 1;
        }
    }
    return CallNextHookEx(nullptr, code, message, data);
}

// Clipboard text typed into the focused field, one line.
void pasteIntoField() {
    if (!OpenClipboard(host.hwnd)) return;
    std::wstring text;
    if (HANDLE handle = GetClipboardData(CF_UNICODETEXT)) {
        if (const wchar_t* locked = static_cast<const wchar_t*>(GlobalLock(handle))) {
            for (const wchar_t* c = locked; *c && text.size() < 2000; ++c)
                text.push_back(*c < 32 ? L' ' : *c);
            GlobalUnlock(handle);
        }
    }
    CloseClipboard();
    for (std::size_t i = 0; i < text.size(); ++i) {
        int code = text[i];
        if (code >= 0xD800 && code < 0xDC00 && i + 1 < text.size()) {  // surrogate pair
            code = 0x10000 + ((code - 0xD800) << 10) + (int(text[i + 1]) - 0xDC00);
            ++i;
        }
        sendChar(code);
    }
}

void setTyping(bool on) {
    if (on == host.typing) return;
    host.typing = on;
    logLine(on ? "typing on" : "typing off");
}

void retimeFrames(int fps) {
    if (fps < 2 || fps > 240 || fps == host.timerFps) return;
    host.timerFps = fps;
    SetTimer(host.hwnd, kFrameTimer, UINT(1000 / fps), nullptr);
}

// A hover that waits for the next idle frame reads as a stuck UI: the pointer
// gets frames at full rate at once, and the idle cadence comes back by itself.
void boostInput() {
    host.boostUntil = GetTickCount64() + 700;
    retimeFrames(60);
}

void logLine(const std::string& text) {
    CreateDirectoryW((host.root + L"\\data").c_str(), nullptr);
    const std::wstring logPath = host.root + L"\\data\\host.log";
    WIN32_FILE_ATTRIBUTE_DATA attributes{};
    if (GetFileAttributesExW(logPath.c_str(), GetFileExInfoStandard, &attributes) &&
        (attributes.nFileSizeHigh != 0 ||
         attributes.nFileSizeLow > 2 * 1024 * 1024)) {
        for (int index = 4; index >= 1; --index) {
            std::wstring older = host.root + L"\\data\\host." + std::to_wstring(index) + L".log";
            std::wstring newer = index == 1 ? logPath :
                                 host.root + L"\\data\\host." + std::to_wstring(index - 1) + L".log";
            MoveFileExW(newer.c_str(), older.c_str(), MOVEFILE_REPLACE_EXISTING);
        }
    }
    const HANDLE file = CreateFileW(logPath.c_str(), FILE_APPEND_DATA,
                                    FILE_SHARE_READ | FILE_SHARE_WRITE | FILE_SHARE_DELETE,
                                    nullptr, OPEN_ALWAYS,
                                    FILE_ATTRIBUTE_NORMAL, nullptr);
    if (file == INVALID_HANDLE_VALUE) return;
    SYSTEMTIME now{};
    GetLocalTime(&now);
    char stamp[32];
    std::snprintf(stamp, sizeof(stamp), "%02d:%02d:%02d ", now.wHour, now.wMinute, now.wSecond);
    const std::string line = std::string(stamp) + text + "\r\n";
    DWORD written = 0;
    SetFilePointer(file, 0, nullptr, FILE_END);
    WriteFile(file, line.data(), DWORD(line.size()), &written, nullptr);
    CloseHandle(file);
}

// Shown until Python sends its first frame, and whenever Python is gone: a
// notch that draws nothing at all is impossible to debug, a plain one is not.
void drawPlaceholder() {
    static const char* kIdle =
        "{\"t\":\"scene\",\"ops\":["
        "[\"notch\",332,0,236,38,19,10,\"#0b0e14ff\"],"
        "[\"srect\",332.5,0,235,38,19,\"#242b3aff\",1],"
        "[\"rrect\",429,12.5,6,13,3,\"#8b93a7ff\"],"
        "[\"rrect\",465,12.5,6,13,3,\"#8b93a7ff\"]],"
        "\"hits\":[],\"shape\":[332,0,236,38]}";
    static const char* kDead =
        "{\"t\":\"scene\",\"ops\":["
        "[\"notch\",332,0,236,38,19,10,\"#0b0e14ff\"],"
        "[\"srect\",332.5,0,235,38,19,\"#3a2621ff\",1],"
        "[\"rrect\",429,12.5,6,13,3,\"#b08f84ff\"],"
        "[\"rrect\",465,12.5,6,13,3,\"#b08f84ff\"],"
        "[\"circle\",556,19,4,\"#ff4d4fff\"]],"
        "\"hits\":[],\"shape\":[332,0,236,38]}";
    host.scene.update(host.pythonGone ? kDead : kIdle);
    host.dirty = true;
}

void enablePerMonitorDpi() {
    using SetCtx = BOOL(WINAPI*)(DPI_AWARENESS_CONTEXT);
    auto fn = reinterpret_cast<SetCtx>(reinterpret_cast<void*>(
        GetProcAddress(GetModuleHandleW(L"user32.dll"), "SetProcessDpiAwarenessContext")));
    if (fn) {
        if (fn(DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2)) return;
        if (fn(DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE)) return;
    }
    SetProcessDPIAware();
}

float dpiScaleFor(HWND hwnd) {
    // GetDpiForWindow returns 0 for a null or not-yet-created window, so every
    // path here has to end in a usable number: a zero scale makes the window
    // zero-sized and nothing is ever drawn.
    if (hwnd) {
        using GetDpi = UINT(WINAPI*)(HWND);
        auto fn = reinterpret_cast<GetDpi>(reinterpret_cast<void*>(
            GetProcAddress(GetModuleHandleW(L"user32.dll"), "GetDpiForWindow")));
        if (fn) {
            const UINT dpi = fn(hwnd);
            if (dpi > 0) return dpi / 96.0f;
        }
    }
    HDC dc = GetDC(nullptr);
    const int dpi = dc ? GetDeviceCaps(dc, LOGPIXELSX) : 96;
    if (dc) ReleaseDC(nullptr, dc);
    const float scale = dpi > 0 ? dpi / 96.0f : 1.0f;
    return scale < 0.5f ? 1.0f : scale;
}

void startFileDrag(const std::wstring& path);
void sendInit();

int monitorCount() {
    int count = 0;
    EnumDisplayMonitors(nullptr, nullptr, [](HMONITOR, HDC, LPRECT, LPARAM param) -> BOOL {
        ++*reinterpret_cast<int*>(param);
        return TRUE;
    }, reinterpret_cast<LPARAM>(&count));
    return count;
}

// The display the notch lives on. A display that has been unplugged falls back
// to the primary one, so the notch can never be left off screen.
HMONITOR notchMonitor() {
    struct EnumData { int wanted; int current; HMONITOR selected; };
    EnumData data{host.presence.monitor, 0, nullptr};
    if (data.wanted > 0) {
        EnumDisplayMonitors(nullptr, nullptr, [](HMONITOR item, HDC, LPRECT, LPARAM param) -> BOOL {
            auto* data = reinterpret_cast<EnumData*>(param);
            if (++data->current == data->wanted) data->selected = item;
            return TRUE;
        }, reinterpret_cast<LPARAM>(&data));
    }
    return data.selected ? data.selected : MonitorFromPoint(POINT{0, 0}, MONITOR_DEFAULTTOPRIMARY);
}

void applyBounds() {
    const int w = int(std::lround(host.width * host.scale));
    const int h = int(std::lround(host.height * host.scale));
    MONITORINFO info{};
    info.cbSize = sizeof(info);
    if (!GetMonitorInfoW(notchMonitor(), &info)) return;
    const int workWidth = int(info.rcWork.right - info.rcWork.left);
    // However far it is moved, the pill itself stays on the display.
    const int limit = (std::max)(0, workWidth / 2 - int(150 * host.scale));
    const int offset = (std::max)(-limit, (std::min)(limit,
                                  int(std::lround(host.presence.offsetX * host.scale))));
    const int x = info.rcWork.left + (workWidth - w) / 2 + offset;
    const int y = info.rcWork.top + int(std::lround(host.presence.offsetY * host.scale));
    SetWindowPos(host.hwnd, HWND_TOPMOST, x, y, w, h, SWP_NOACTIVATE);
}

// Follows the notch to a display with a different scaling.
void refreshBounds() {
    applyBounds();
    const float scale = dpiScaleFor(host.hwnd);
    if (std::fabs(scale - host.scale) > 0.001f) {
        host.scale = scale;
        applyBounds();
        sendInit();
        host.dirty = host.fullRepaint = true;
    }
}

void paint() {
    if (host.width <= 0 || host.height <= 0 || host.scale <= 0.1f) {
        logLine("refusing to paint a zero-sized surface");
        return;
    }
    if (!host.surface.resize(host.gfx, int(std::lround(host.width * host.scale)),
                             int(std::lround(host.height * host.scale)), host.scale)) {
        logLine("could not create the drawing surface");
        return;
    }
    host.surface.begin(host.gfx);
    host.scene.draw(host.gfx);
    if (!host.surface.end(host.gfx)) {
        logLine("draw failed");
        return;
    }
    SIZE size{host.surface.width(), host.surface.height()};
    POINT source{0, 0};
    BLENDFUNCTION blend{AC_SRC_OVER, 0, BYTE(host.presence.alpha), AC_SRC_ALPHA};

    // Only the part of the window that moved goes to the desktop. Both the old
    // and the new outline are included, otherwise the notch leaves a trail.
    D2D1_RECT_F current{};
    const bool hasCurrent = host.scene.bounds(&current);
    RECT dirty{0, 0, size.cx, size.cy};
    bool useDirty = false;
    if (hasCurrent) {
        D2D1_RECT_F unionRect = current;
        if (host.hasLastBounds) {
            unionRect.left = (std::min)(unionRect.left, host.lastBounds.left);
            unionRect.top = (std::min)(unionRect.top, host.lastBounds.top);
            unionRect.right = (std::max)(unionRect.right, host.lastBounds.right);
            unionRect.bottom = (std::max)(unionRect.bottom, host.lastBounds.bottom);
        }
        const float pad = 40.0f;  // shadows and glow reach past the shape
        dirty.left = int(std::lround((unionRect.left - pad) * host.scale));
        dirty.top = int(std::lround((unionRect.top - pad) * host.scale));
        dirty.right = int(std::lround((unionRect.right + pad) * host.scale));
        dirty.bottom = int(std::lround((unionRect.bottom + pad) * host.scale));
        dirty.left = dirty.left < 0 ? 0 : dirty.left;
        dirty.top = dirty.top < 0 ? 0 : dirty.top;
        dirty.right = dirty.right > size.cx ? size.cx : dirty.right;
        dirty.bottom = dirty.bottom > size.cy ? size.cy : dirty.bottom;
        useDirty = !host.fullRepaint && dirty.right > dirty.left && dirty.bottom > dirty.top;
    }
    host.lastBounds = current;
    host.hasLastBounds = hasCurrent;

    bool ok = false;
    if (useDirty) {
        UPDATELAYEREDWINDOWINFO info{};
        info.cbSize = sizeof(info);
        info.pptDst = nullptr;
        info.psize = &size;
        info.hdcSrc = host.surface.dc();
        info.pptSrc = &source;
        info.crKey = 0;
        info.pblend = &blend;
        info.dwFlags = ULW_ALPHA;
        info.prcDirty = &dirty;
        ok = UpdateLayeredWindowIndirect(host.hwnd, &info) != FALSE;
    }
    if (!ok)
        ok = UpdateLayeredWindow(host.hwnd, nullptr, nullptr, &size, host.surface.dc(), &source, 0,
                                 &blend, ULW_ALPHA) != FALSE;
    if (!ok)
        logLine("UpdateLayeredWindow failed: " + std::to_string(GetLastError()));
    host.dirty = host.fullRepaint = false;
}

std::string jsonEscape(const std::string& text) {
    std::string out;
    out.reserve(text.size() + 8);
    for (char c : text) {
        if (c == '"' || c == '\\') {
            out.push_back('\\');
            out.push_back(c);
        } else if (c == '\n') {
            out += "\\n";
        } else if (static_cast<unsigned char>(c) < 0x20) {
            continue;
        } else {
            out.push_back(c);
        }
    }
    return out;
}

void sendEvent(const std::string& body) { host.bridge.send("{" + body + "}"); }

void sendKey(const char* code) {
    sendEvent(std::string("\"t\":\"key\",\"code\":\"") + code + "\"");
}

void sendChar(int ch) {
    sendEvent("\"t\":\"key\",\"ch\":" + std::to_string(ch));
}

void sendCommand(const char* name) {
    sendEvent(std::string("\"t\":\"command\",\"name\":\"") + name + "\"");
}

void sendInit() {
    sendEvent("\"t\":\"init\",\"w\":" + std::to_string(host.width) +
              ",\"h\":" + std::to_string(host.height) +
              ",\"scale\":" + std::to_string(host.scale) +
              ",\"font\":\"" + jsonEscape(utf8(host.gfx.fontName())) + "\"" +
              ",\"root\":\"" + jsonEscape(utf8(host.root)) + "\"");
}

void sendTick() {
    // Never queue work faster than Python answers: a stalled Python process
    // must not block the window in WriteFile.
    if (host.outstanding > 2) {
        // Python stopped answering altogether: replace it rather than stay frozen.
        if (host.firstFrame && GetTickCount64() - host.lastAnswer > 15000 && !host.pythonGone) {
            logLine("python stopped answering");
            host.pythonGone = true;
            host.bridge.stop();
            host.bridgeRestartAt = GetTickCount64() + 500;
            host.presence = Presence{};
            drawPlaceholder();
        }
        return;
    }
    // The millisecond tick count is far too coarse for animation pacing; the
    // performance counter gives the real interval, so a late frame is a late
    // frame and not a made-up one.
    LARGE_INTEGER now{};
    QueryPerformanceCounter(&now);
    double dt = 0.0;
    if (host.lastTick) {
        const double frequency = host.clockFrequency.QuadPart
                                     ? double(host.clockFrequency.QuadPart)
                                     : 10000000.0;
        dt = double(now.QuadPart - host.lastTick) / frequency;
        if (dt < 0.0 || dt > 0.5) dt = 0.0;
    }
    host.lastTick = now.QuadPart;
    host.outstanding += 1;
    sendEvent("\"t\":\"tick\",\"dt\":" + std::to_string(dt));
}

void applyPresence(const Presence& next);
void updateShown();
void setAutostart(bool enabled);
bool autostartEnabled();

void drainBridge() {
    std::string line;
    int guard = 0;
    while (host.bridge.receive(line) && guard++ < 240) {
        host.lastAnswer = GetTickCount64();
        if (line.rfind("{\"t\":\"ack\"", 0) == 0) {
            host.outstanding = 0;
        } else if (line.rfind("{\"t\":\"scene\"", 0) == 0) {
            std::string parseError;
            if (host.scene.update(line, &parseError)) {
                host.dirty = true;
                if (!host.firstFrame) {
                    host.firstFrame = true;
                    host.failedStarts = 0;
                    logLine("first frame from python (" + std::to_string(host.scene.opCount()) +
                            " ops)");
                }
            } else {
                logLine("bad frame: " + parseError);
            }
        } else if (line.rfind("{\"t\":\"size\"", 0) == 0) {
            const auto readInt = [&](const char* key) {
                const std::string needle = std::string("\"") + key + "\":";
                const std::size_t at = line.find(needle);
                return at == std::string::npos ? 0 : std::atoi(line.c_str() + at + needle.size());
            };
            const int w = readInt("w"), h = readInt("h");
            if (w > 0 && h > 0 && (w != host.width || h != host.height)) {
                host.width = w;
                host.height = h;
                applyBounds();
                sendInit();
                host.dirty = true;
            }
        } else if (line.rfind("{\"t\":\"idle\"", 0) == 0) {
            // Python says how fast it needs frames: 60 while something moves,
            // 10 when nothing does, so an idle notch costs almost nothing.
            const std::size_t at = line.find("\"fps\":");
            const int fps = at == std::string::npos ? 60 : std::atoi(line.c_str() + at + 6);
            host.requestedFps = fps;
            if (!host.boostUntil) retimeFrames(fps);
        } else if (line.rfind("{\"t\":\"type\"", 0) == 0) {
            setTyping(line.find("\"on\":true") != std::string::npos);
        } else if (line.rfind("{\"t\":\"visible\"", 0) == 0) {
            host.visible = line.find("\"on\":true") != std::string::npos;
            updateShown();
        } else if (line.rfind("{\"t\":\"presence\"", 0) == 0) {
            Json message;
            if (Json::parse(line, message)) {
                Presence next;
                next.hide = message["hide"].asBool();
                next.reveal = message["reveal"].asBool();
                next.through = message["through"].asBool();
                next.game = message["game"].asBool();
                next.alpha = (std::max)(40, (std::min)(255, message["alpha"].asInt(255)));
                next.offsetX = message["x"].asInt();
                next.offsetY = (std::max)(0, message["y"].asInt());
                next.monitor = message["monitor"].asInt();
                applyPresence(next);
            }
        } else if (line.rfind("{\"t\":\"autostart\"", 0) == 0) {
            setAutostart(line.find("\"on\":true") != std::string::npos);
            host.autostart = autostartEnabled();
            host.lastEnv.clear();
        } else if (line.rfind("{\"t\":\"quit\"", 0) == 0) {
            PostQuitMessage(0);
            return;
        } else if (line.rfind("{\"t\":\"drag\"", 0) == 0) {
            Json message;
            if (Json::parse(line, message))
                startFileDrag(Graphics::widen(message["path"].str()));
        } else if (line.rfind("{\"t\":\"log\"", 0) == 0) {
            logLine("python: " + line);
        }
    }
}

// Input hooks and the 1 ms timer are only worth their cost while the notch can be
// seen and used; a game gets the machine to itself.
void updateResources() {
    const bool wantHook = host.shown && !host.presence.through;
    if (wantHook && !mouseHook) {
        mouseHook = SetWindowsHookExW(WH_MOUSE_LL, mouseProc, GetModuleHandleW(nullptr), 0);
        if (!mouseHook) logLine("mouse hook failed: " + std::to_string(GetLastError()));
    } else if (!wantHook && mouseHook) {
        UnhookWindowsHookEx(mouseHook);
        mouseHook = nullptr;
    }
    // The keyboard hook is not only for typing: the media keys have to reach
    // Python while nothing is focused, which is exactly when nobody is typing.
    if (wantHook && !keyHook) {
        keyHook = SetWindowsHookExW(WH_KEYBOARD_LL, keyProc, GetModuleHandleW(nullptr), 0);
        if (!keyHook) logLine("keyboard hook failed: " + std::to_string(GetLastError()));
    } else if (!wantHook && keyHook) {
        UnhookWindowsHookEx(keyHook);
        keyHook = nullptr;
    }
    // Without the 1 ms period the system timer runs at ~15.6 ms and every
    // animation is quantised to that grid, which is what a stutter looks like.
    const bool wantPeriod = host.shown && !host.presence.through;
    if (wantPeriod != host.finePeriod) {
        host.finePeriod = wantPeriod;
        if (wantPeriod) timeBeginPeriod(1);
        else timeEndPeriod(1);
    }
}

void updateShown() {
    const bool show = host.visible && !host.presence.hide;
    if (show != host.shown) {
        host.shown = show;
        host.dirty = host.fullRepaint = true;
        if (show) refreshBounds();
        ShowWindow(host.hwnd, show ? SW_SHOWNOACTIVATE : SW_HIDE);
    }
    updateResources();
}

void applyPresence(const Presence& next) {
    const Presence previous = host.presence;
    host.presence = next;
    if (next.through != previous.through) {
        const LONG_PTR style = GetWindowLongPtrW(host.hwnd, GWL_EXSTYLE);
        SetWindowLongPtrW(host.hwnd, GWL_EXSTYLE, next.through ? style | WS_EX_TRANSPARENT
                                                              : style & ~LONG_PTR(WS_EX_TRANSPARENT));
    }
    if (next.monitor != previous.monitor || next.offsetX != previous.offsetX ||
        next.offsetY != previous.offsetY) {
        refreshBounds();
        host.dirty = host.fullRepaint = true;
    }
    if (next.alpha != previous.alpha) host.dirty = host.fullRepaint = true;
    updateShown();
}

void toggleVisible() {
    // Hidden only because something is full screen: asking for it shows it.
    if (host.visible && host.presence.hide) {
        host.forced = true;
        host.nextWatch = 0;
        return;
    }
    host.visible = !host.visible;
    host.forced = host.visible && host.full != "none";
    host.nextWatch = 0;
    updateShown();
    sendEvent(std::string("\"t\":\"visible\",\"on\":") + (host.visible ? "true" : "false"));
}

void openSettings() {
    if (!host.visible) toggleVisible();
    sendCommand("settings");
}

std::wstring processPath(HWND window) {
    DWORD id = 0;
    GetWindowThreadProcessId(window, &id);
    const HANDLE process = id ? OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, FALSE, id) : nullptr;
    if (!process) return {};
    wchar_t path[MAX_PATH * 2]{};
    DWORD size = MAX_PATH * 2;
    const bool ok = QueryFullProcessImageNameW(process, 0, path, &size) != FALSE;
    CloseHandle(process);
    return ok ? std::wstring(path, size) : std::wstring();
}

// True when the window covers the whole of the notch's display: borderless
// games, video players and browser full screen. A maximized window with a title
// bar does not count, even when an auto-hidden taskbar lets it reach the edges.
bool coversDisplay(HWND window, HMONITOR monitor) {
    if (!window || !IsWindowVisible(window) || IsIconic(window)) return false;
    if (window == host.hwnd || window == GetShellWindow() || window == GetDesktopWindow()) return false;
    wchar_t name[64]{};
    GetClassNameW(window, name, 64);
    for (const wchar_t* shell : {L"Progman", L"WorkerW", L"Shell_TrayWnd", L"MultitaskingViewFrame",
                                 L"XamlExplorerHostIslandWindow", L"ForegroundStaging"})
        if (lstrcmpW(name, shell) == 0) return false;
    if (IsZoomed(window) && (GetWindowLongPtrW(window, GWL_STYLE) & WS_CAPTION) == WS_CAPTION)
        return false;
    if (MonitorFromWindow(window, MONITOR_DEFAULTTONULL) != monitor) return false;
    MONITORINFO info{};
    info.cbSize = sizeof(info);
    RECT rect{};
    if (!GetMonitorInfoW(monitor, &info) || !GetWindowRect(window, &rect)) return false;
    return rect.left <= info.rcMonitor.left && rect.top <= info.rcMonitor.top &&
           rect.right >= info.rcMonitor.right && rect.bottom >= info.rcMonitor.bottom;
}

void detectFullscreen() {
    const HMONITOR monitor = notchMonitor();
    const HWND front = GetForegroundWindow();
    if (front == host.hwnd) return;  // our own menu or dialog changes nothing
    std::string full = "none";
    HWND window = nullptr;
    QUERY_USER_NOTIFICATION_STATE state{};
    const bool known = SUCCEEDED(SHQueryUserNotificationState(&state));
    if (coversDisplay(front, monitor)) {
        window = front;
        full = "window";
    } else if (front && MonitorFromWindow(front, MONITOR_DEFAULTTONULL) != monitor &&
               coversDisplay(host.fullWindow, monitor)) {
        window = host.fullWindow;    // a video keeps playing while another screen has focus
        full = "window";
    }
    if (known && state == QUNS_RUNNING_D3D_FULL_SCREEN) {
        full = "d3d";
        if (!window) window = front;
    } else if (known && state == QUNS_PRESENTATION_MODE) {
        full = "present";
    }
    if (window != host.fullWindow) {
        host.fullWindow = window;
        host.process = window ? utf8(processPath(window)) : std::string();
    }
    if (full != host.full) {
        host.full = full;
        host.forced = false;
        host.revealed = false;
    }
}

// Pushing the pointer against the top of the display, where the notch is, brings
// it back; it leaves again shortly after the pointer does.
void watchEdge(ULONGLONG now) {
    if (!host.presence.reveal) {
        host.revealed = false;
        host.edgeSince = host.awaySince = 0;
        return;
    }
    POINT at{};
    MONITORINFO info{};
    info.cbSize = sizeof(info);
    if (!GetCursorPos(&at) || !GetMonitorInfoW(notchMonitor(), &info)) return;
    RECT window{};
    GetWindowRect(host.hwnd, &window);
    const int centre = (window.left + window.right) / 2;
    const bool atEdge = at.y <= info.rcMonitor.top + 1 && at.y >= info.rcMonitor.top &&
                        std::abs(int(at.x) - centre) <= int(160 * host.scale);
    if (!host.revealed) {
        if (!atEdge) host.edgeSince = 0;
        else if (!host.edgeSince) host.edgeSince = now;
        else if (now - host.edgeSince >= 200) {
            host.revealed = true;
            host.awaySince = 0;
            host.nextWatch = 0;
        }
        return;
    }
    const float x = (at.x - window.left) / host.scale, y = (at.y - window.top) / host.scale;
    if (atEdge || host.scene.inShape(x, y)) {
        host.awaySince = 0;
    } else if (!host.awaySince) {
        host.awaySince = now;
    } else if (now - host.awaySince >= 900) {
        host.revealed = false;
        host.edgeSince = 0;
        host.nextWatch = 0;
    }
}

// Runs on every frame tick: watches the desktop, keeps the window where it
// belongs and tells Python when something changed.
void watchDesktop() {
    const ULONGLONG now = GetTickCount64();
    watchEdge(now);
    if (now < host.nextWatch) return;
    host.nextWatch = now + 400;
    detectFullscreen();

    // Other topmost windows, resolution changes and "show desktop" can all bury
    // or move the notch, so its place is asserted again and again.
    if (now >= host.nextTopmost && host.shown && !host.menuOpen) {
        host.nextTopmost = now + 1500;
        refreshBounds();
        if (IsIconic(host.hwnd) || !IsWindowVisible(host.hwnd)) {
            ShowWindow(host.hwnd, SW_SHOWNOACTIVATE);
            host.dirty = host.fullRepaint = true;
        }
    }

    const auto flag = [](bool value) { return value ? "true" : "false"; };
    const std::string env = "\"t\":\"env\",\"full\":\"" + host.full + "\",\"process\":\"" +
                            jsonEscape(host.process) + "\",\"autostart\":" + flag(host.autostart) +
                            ",\"monitors\":" + std::to_string(monitorCount()) +
                            ",\"revealed\":" + flag(host.revealed) +
                            ",\"forced\":" + flag(host.forced);
    if (env != host.lastEnv) {
        host.lastEnv = env;
        sendEvent(env);
    }
}

// Python is gone or starting over: fall back to a plain, visible notch.
void resetPresence() {
    applyPresence(Presence{});
    host.lastEnv.clear();
    host.nextWatch = 0;
}

void restartBridge() {
    if (host.restarting) return;  // the error box below pumps messages
    host.restarting = true;
    host.outstanding = 0;         // unanswered ticks of the old process
    host.lastAnswer = GetTickCount64();
    host.bridgeRestartAt = 0;
    std::wstring error;
    host.bridgeError.clear();
    host.bridgeFailed = false;
    host.firstFrame = false;
    host.pythonGone = false;
    resetPresence();
    logLine("starting python side");
    if (!host.bridge.start(host.root, &error, host.failedStarts)) {
        logLine("python did not start");
        host.bridgeFailed = true;
        host.bridgeError = error;
        MessageBoxW(nullptr,
                    (L"echo could not start its Python side.\n\n" + error +
                     L"\n\nRun run.cmd once from the project folder to check the setup.")
                        .c_str(),
                    L"echo", MB_ICONERROR | MB_OK);
        host.restarting = false;
        return;
    }
    logLine("python started: " + utf8(host.bridge.pythonPath()));
    sendInit();
    host.restarting = false;
}

bool autostartEnabled() {
    HKEY key{};
    if (RegOpenKeyExW(HKEY_CURRENT_USER,
                      L"Software\\Microsoft\\Windows\\CurrentVersion\\Run",
                      0, KEY_READ, &key) != ERROR_SUCCESS) return false;
    wchar_t value[MAX_PATH * 2]{};
    DWORD size = sizeof(value);
    const bool enabled = RegQueryValueExW(key, L"echo", nullptr, nullptr,
                                          reinterpret_cast<LPBYTE>(value), &size) == ERROR_SUCCESS;
    RegCloseKey(key);
    return enabled;
}

// The app was called "Echo Notch" before 2.21. An install from then still has
// EchoNotch.exe in the folder and an autostart entry under the old value name,
// so Windows would keep launching the old build at login. Both are fixed once,
// here, the first time the renamed build runs.
void migrateFromTheOldName() {
    const std::wstring stale = host.root + L"\\EchoNotch.exe";
    if (GetFileAttributesW(stale.c_str()) != INVALID_FILE_ATTRIBUTES) DeleteFileW(stale.c_str());

    HKEY key{};
    if (RegOpenKeyExW(HKEY_CURRENT_USER,
                      L"Software\\Microsoft\\Windows\\CurrentVersion\\Run",
                      0, KEY_READ | KEY_WRITE, &key) != ERROR_SUCCESS) return;
    wchar_t value[MAX_PATH * 2]{};
    DWORD size = sizeof(value);
    if (RegQueryValueExW(key, L"Echo Notch", nullptr, nullptr,
                         reinterpret_cast<LPBYTE>(value), &size) == ERROR_SUCCESS) {
        RegDeleteValueW(key, L"Echo Notch");
        RegCloseKey(key);
        setAutostart(true);          // rewrites it under the new name and path
        return;
    }
    RegCloseKey(key);
}

void setAutostart(bool enabled) {
    HKEY key{};
    if (RegCreateKeyExW(HKEY_CURRENT_USER,
                        L"Software\\Microsoft\\Windows\\CurrentVersion\\Run",
                        0, nullptr, 0, KEY_WRITE, nullptr, &key, nullptr) != ERROR_SUCCESS) return;
    if (enabled) {
        wchar_t exe[MAX_PATH]{};
        GetModuleFileNameW(nullptr, exe, MAX_PATH);
        std::wstring command = L"\"" + std::wstring(exe) + L"\"";
        RegSetValueExW(key, L"echo", 0, REG_SZ,
                       reinterpret_cast<const BYTE*>(command.c_str()),
                       DWORD((command.size() + 1) * sizeof(wchar_t)));
    } else {
        RegDeleteValueW(key, L"echo");
    }
    RegCloseKey(key);
    host.autostart = enabled;
}

bool chooseFile(HWND owner, bool save, std::wstring& path) {
    wchar_t buffer[MAX_PATH]{};
    OPENFILENAMEW dialog{};
    dialog.lStructSize = sizeof(dialog);
    dialog.hwndOwner = owner;
    dialog.lpstrFilter = L"echo settings\0*.json\0JSON files\0*.json\0All files\0*.*\0";
    dialog.lpstrFile = buffer;
    dialog.nMaxFile = MAX_PATH;
    dialog.lpstrDefExt = L"json";
    dialog.Flags = OFN_EXPLORER | (save ? OFN_OVERWRITEPROMPT : OFN_FILEMUSTEXIST);
    const bool ok = save ? GetSaveFileNameW(&dialog) : GetOpenFileNameW(&dialog);
    if (ok) path = buffer;
    return ok;
}

void exportSettings(HWND owner) {
    std::wstring path;
    if (!chooseFile(owner, true, path)) return;
    const std::wstring source = host.root + L"\\data\\settings.json";
    if (!CopyFileW(source.c_str(), path.c_str(), FALSE)) {
        MessageBoxW(owner, L"Could not export the settings file.", L"echo", MB_ICONERROR);
    }
}

void importSettings(HWND owner) {
    std::wstring path;
    if (!chooseFile(owner, false, path)) return;
    const std::wstring target = host.root + L"\\data\\settings.json";
    CreateDirectoryW((host.root + L"\\data").c_str(), nullptr);
    if (!CopyFileW(path.c_str(), target.c_str(), FALSE)) {
        MessageBoxW(owner, L"Could not import the settings file.", L"echo", MB_ICONERROR);
        return;
    }
    restartBridge();
}

void resetSettings(HWND owner) {
    if (MessageBoxW(owner,
                    L"Reset echo to all default settings?",
                    L"echo", MB_ICONQUESTION | MB_YESNO) != IDYES) return;
    DeleteFileW((host.root + L"\\data\\settings.json").c_str());
    restartBridge();
}

void copyDoctorReport(HWND owner) {
    // The interpreter that runs the notch, not whatever `py` happens to find.
    std::wstring command = host.bridge.pythonPath().empty() ? L"py -3" : host.bridge.pythonPath();
    command += L" \"" + host.root + L"\\python\\main.py\" --doctor";
    STARTUPINFOW si{};
    si.cb = sizeof(si);
    si.dwFlags = STARTF_USESHOWWINDOW;
    si.wShowWindow = SW_HIDE;
    PROCESS_INFORMATION pi{};
    std::vector<wchar_t> buffer(command.begin(), command.end());
    buffer.push_back(L'\0');
    if (!CreateProcessW(nullptr, buffer.data(), nullptr, nullptr, FALSE,
                        CREATE_NO_WINDOW, nullptr, host.root.c_str(), &si, &pi)) return;
    WaitForSingleObject(pi.hProcess, 10000);
    CloseHandle(pi.hThread);
    CloseHandle(pi.hProcess);

    const std::wstring reportPath = host.root + L"\\data\\doctor.json";
    HANDLE file = CreateFileW(reportPath.c_str(), GENERIC_READ, FILE_SHARE_READ,
                              nullptr, OPEN_EXISTING, FILE_ATTRIBUTE_NORMAL, nullptr);
    if (file == INVALID_HANDLE_VALUE) return;
    LARGE_INTEGER size{};
    if (!GetFileSizeEx(file, &size) || size.QuadPart <= 0 || size.QuadPart > 1024 * 1024) {
        CloseHandle(file);
        return;
    }
    std::string bytes(static_cast<std::size_t>(size.QuadPart), '\0');
    DWORD read = 0;
    const bool ok = ReadFile(file, bytes.data(), DWORD(bytes.size()), &read, nullptr) != FALSE;
    CloseHandle(file);
    if (!ok) return;

    int wideSize = MultiByteToWideChar(CP_UTF8, 0, bytes.data(), int(read), nullptr, 0);
    std::wstring text(static_cast<std::size_t>(wideSize), L'\0');
    MultiByteToWideChar(CP_UTF8, 0, bytes.data(), int(read), text.data(), wideSize);
    if (OpenClipboard(owner)) {
        EmptyClipboard();
        HGLOBAL memory = GlobalAlloc(GMEM_MOVEABLE, (text.size() + 1) * sizeof(wchar_t));
        if (memory) {
            wchar_t* target = static_cast<wchar_t*>(GlobalLock(memory));
            if (target) {
                wcscpy_s(target, text.size() + 1, text.c_str());
                GlobalUnlock(memory);
                SetClipboardData(CF_UNICODETEXT, memory);
            } else {
                GlobalFree(memory);
            }
        }
        CloseClipboard();
    }
}

void showMenu(HWND owner) {
    HMENU menu = CreatePopupMenu();
    AppendMenuW(menu, MF_STRING | (host.visible ? MF_CHECKED : 0), kMenuPanel,
                L"Show notch\tCtrl+Alt+E");
    AppendMenuW(menu, MF_STRING | (host.presence.game ? MF_CHECKED : 0), kMenuGame,
                L"Gaming mode\tCtrl+Alt+G");
    AppendMenuW(menu, MF_STRING, kMenuSettings, L"Settings");
    AppendMenuW(menu, MF_SEPARATOR, 0, nullptr);
    AppendMenuW(menu, MF_STRING, kMenuReload, L"Restart Python side");
    AppendMenuW(menu, MF_STRING | (host.autostart ? MF_CHECKED : 0),
                kMenuStartup, L"Start with Windows");
    AppendMenuW(menu, MF_STRING, kMenuMonitor, L"Cycle monitor");
    AppendMenuW(menu, MF_SEPARATOR, 0, nullptr);
    AppendMenuW(menu, MF_STRING, kMenuExport, L"Export settings");
    AppendMenuW(menu, MF_STRING, kMenuImport, L"Import settings");
    AppendMenuW(menu, MF_STRING, kMenuReset, L"Reset settings");
    AppendMenuW(menu, MF_STRING, kMenuDoctor, L"Copy Doctor report");
    AppendMenuW(menu, MF_STRING, kMenuUpdate, L"Check for updates");
    AppendMenuW(menu, MF_SEPARATOR, 0, nullptr);
    AppendMenuW(menu, MF_STRING, kMenuFolder, L"Open project folder");
    AppendMenuW(menu, MF_SEPARATOR, 0, nullptr);
    AppendMenuW(menu, MF_STRING, kMenuQuit, L"Quit echo");
    POINT p;
    GetCursorPos(&p);
    SetForegroundWindow(owner);
    host.menuOpen = true;
    const int choice =
        TrackPopupMenu(menu, TPM_RETURNCMD | TPM_RIGHTBUTTON, p.x, p.y, 0, owner, nullptr);
    PostMessageW(owner, WM_NULL, 0, 0);  // lets the menu close on an outside click
    DestroyMenu(menu);
    host.menuOpen = false;
    switch (choice) {
    case kMenuPanel: toggleVisible(); break;
    case kMenuReload: restartBridge(); break;
    case kMenuStartup: setAutostart(!host.autostart); break;
    case kMenuMonitor: sendCommand("monitor_next"); break;
    case kMenuSettings: openSettings(); break;
    case kMenuGame: sendCommand("game_toggle"); break;
    case kMenuExport: exportSettings(owner); break;
    case kMenuImport: importSettings(owner); break;
    case kMenuReset: resetSettings(owner); break;
    case kMenuDoctor:
        copyDoctorReport(owner);
        break;
    case kMenuUpdate:
        ShellExecuteW(owner, L"open", L"cmd.exe",
                      L"/d /k py -3 tools\\updater.py --check",
                      host.root.c_str(), SW_SHOWNORMAL);
        break;
    case kMenuFolder:
        ShellExecuteW(nullptr, L"open", host.root.c_str(), nullptr, nullptr, SW_SHOWNORMAL);
        break;
    case kMenuQuit: PostQuitMessage(0); break;
    default: break;
    }
}

// A file from the shelf dragged out of the notch: hand it to the shell as a
// normal file drag, so any app that accepts dropped files takes it.
void startFileDrag(const std::wstring& path) {
    PIDLIST_ABSOLUTE pidl = nullptr;
    if (FAILED(SHParseDisplayName(path.c_str(), nullptr, &pidl, 0, nullptr)) || !pidl) {
        logLine("drag: cannot resolve " + utf8(path));
        return;
    }
    ComPtr<IDataObject> data;
    PCUITEMID_CHILD child = pidl;
    if (SUCCEEDED(SHCreateDataObject(nullptr, 1, &child, nullptr, IID_PPV_ARGS(&data))) && data) {
        host.dragging = true;
        DWORD effect = DROPEFFECT_COPY;
        SHDoDragDrop(host.hwnd, data.Get(), nullptr, DROPEFFECT_COPY, &effect);
        host.dragging = false;
        logLine("drag: finished effect=" + std::to_string(effect));
    }
    CoTaskMemFree(pidl);
}

LRESULT CALLBACK windowProc(HWND hwnd, UINT message, WPARAM wParam, LPARAM lParam) {
    if (host.taskbarCreated && message == host.taskbarCreated) {
        Shell_NotifyIconW(NIM_ADD, &host.tray);
        return 0;
    }
    switch (message) {
    case WM_NCHITTEST: {
        POINT screen{GET_X_LPARAM(lParam), GET_Y_LPARAM(lParam)};
        POINT client = screen;
        ScreenToClient(hwnd, &client);
        const float x = client.x / host.scale, y = client.y / host.scale;
        if (!host.shown || host.presence.through) return HTTRANSPARENT;
        if (host.scene.hasShape()) return host.scene.inShape(x, y) ? HTCLIENT : HTTRANSPARENT;
        if (x >= 0 && y >= 0 && x < host.width && y < host.height) return HTCLIENT;
        return HTTRANSPARENT;
    }
    case WM_MOUSEMOVE: {
        boostInput();
        const float x = GET_X_LPARAM(lParam) / host.scale, y = GET_Y_LPARAM(lParam) / host.scale;
        if (!host.tracking) {
            TRACKMOUSEEVENT track{sizeof(track), TME_LEAVE, hwnd, 0};
            TrackMouseEvent(&track);
            host.tracking = true;
            sendEvent("\"t\":\"pointer\",\"kind\":\"enter\",\"x\":" + std::to_string(x) +
                      ",\"y\":" + std::to_string(y));
        }
        sendEvent("\"t\":\"pointer\",\"kind\":\"move\",\"x\":" + std::to_string(x) +
                  ",\"y\":" + std::to_string(y));
        return 0;
    }
    case WM_MOUSELEAVE:
        boostInput();
        host.tracking = false;
        sendEvent("\"t\":\"pointer\",\"kind\":\"leave\"");
        return 0;
    case WM_LBUTTONDOWN: {
        boostInput();
        SetCapture(hwnd);
        const float x = GET_X_LPARAM(lParam) / host.scale, y = GET_Y_LPARAM(lParam) / host.scale;
        sendEvent("\"t\":\"pointer\",\"kind\":\"down\",\"x\":" + std::to_string(x) +
                  ",\"y\":" + std::to_string(y) + ",\"id\":\"" +
                  jsonEscape(host.scene.hitAt(x, y)) + "\"");
        return 0;
    }
    case WM_DROPFILES: {
        HDROP drop = reinterpret_cast<HDROP>(wParam);
        const UINT count = DragQueryFileW(drop, 0xFFFFFFFF, nullptr, 0);
        std::string payload = "\"t\":\"drop\",\"paths\":[";
        bool first = true;
        for (UINT index = 0; index < count; ++index) {
            wchar_t buffer[32768]{};
            const UINT length = DragQueryFileW(drop, index, buffer, 32768);
            if (!length) continue;
            if (!first) payload += ",";
            first = false;
            payload += "\"" + jsonEscape(utf8(std::wstring(buffer, length))) + "\"";
        }
        payload += "]";
        DragFinish(drop);
        if (!first) {
            logLine("drop: " + std::to_string(count) + " item(s)");
            sendEvent(payload);
        }
        return 0;
    }
    case WM_LBUTTONUP: {
        boostInput();
        ReleaseCapture();
        const float x = GET_X_LPARAM(lParam) / host.scale, y = GET_Y_LPARAM(lParam) / host.scale;
        sendEvent("\"t\":\"pointer\",\"kind\":\"click\",\"x\":" + std::to_string(x) +
                  ",\"y\":" + std::to_string(y) + ",\"id\":\"" + jsonEscape(host.scene.hitAt(x, y)) + "\"");
        return 0;
    }
    case WM_RBUTTONUP:
        showMenu(hwnd);
        return 0;
    case WM_MOUSEWHEEL: {
        POINT at{GET_X_LPARAM(lParam), GET_Y_LPARAM(lParam)};  // screen coordinates
        ScreenToClient(hwnd, &at);
        boostInput();
        const int delta = GET_WHEEL_DELTA_WPARAM(wParam) > 0 ? 1 : -1;
        sendEvent("\"t\":\"pointer\",\"kind\":\"wheel\",\"x\":" +
                  std::to_string(at.x / host.scale) + ",\"y\":" + std::to_string(delta));
        return 0;
    }
    case kTrayMessage:
        if (LOWORD(lParam) == WM_RBUTTONUP || LOWORD(lParam) == WM_CONTEXTMENU)
            showMenu(hwnd);
        else if (LOWORD(lParam) == WM_LBUTTONUP)
            toggleVisible();
        return 0;
    case kShowInstance:
        if (!host.visible || host.presence.hide) toggleVisible();
        return 0;
    case kBridgeData:
        if (!host.bridgeFailed && !host.pythonGone) {
            drainBridge();
            if (host.dirty && host.shown) paint();
        }
        return 0;
    case WM_MOUSEACTIVATE:
        return MA_NOACTIVATE;
    case WM_CHAR:
        if (host.typing) {
            const int ch = int(wParam);
            if (ch == 8) sendKey("back");
            else if (ch == 13) sendKey("enter");
            else if (ch == 27) sendKey("escape");
            else if (ch == 9) sendKey("tab");
            else if (ch >= 32 && ch != 127) sendChar(ch);
            return 0;
        }
        break;
    case WM_KEYDOWN:
        if (host.typing) {
            if (wParam == VK_LEFT) { sendKey("left"); return 0; }
            if (wParam == VK_RIGHT) { sendKey("right"); return 0; }
            if (wParam == VK_HOME) { sendKey("home"); return 0; }
            if (wParam == VK_END) { sendKey("end"); return 0; }
            if (wParam == VK_DELETE) { sendKey("delete"); return 0; }
            if (wParam == VK_BACK) return 0;
        }
        break;
    case WM_KILLFOCUS:
        if (host.typing) {
            host.typing = false;
            LONG_PTR style = GetWindowLongPtrW(host.hwnd, GWL_EXSTYLE);
            SetWindowLongPtrW(host.hwnd, GWL_EXSTYLE, style | WS_EX_NOACTIVATE);
            sendKey("blur");
        }
        break;
    case WM_TIMER:
        if (wParam == kFrameTimer) {
            watchDesktop();
            if (host.boostUntil && GetTickCount64() > host.boostUntil) {
                host.boostUntil = 0;
                retimeFrames(host.requestedFps);
            }
            if (!host.bridgeFailed) {
                if (!host.firstFrame && !host.pythonGone) drawPlaceholder();
                if (host.bridge.exited()) {
                    if (!host.pythonGone) {
                        setTyping(false);
                        host.pythonGone = true;
                        logLine("python exited with code " +
                                std::to_string(host.bridge.exitCode()));
                        drawPlaceholder();
                        // Back off when it keeps dying: 3, 6, 12 ... 30 seconds.
                        if (!host.firstFrame) host.failedStarts += 1;
                        const unsigned shift = host.failedStarts > 4 ? 4 : host.failedStarts;
                        const ULONGLONG wait = 3000ull << (shift ? shift - 1 : 0);
                        host.bridgeRestartAt = GetTickCount64() + (wait > 30000 ? 30000 : wait);
                    }
                } else if (!host.pythonGone || host.bridge.running()) {
                    sendTick();
                    drainBridge();
                }
                if (host.pythonGone && host.bridgeRestartAt &&
                    GetTickCount64() >= host.bridgeRestartAt) {
                    host.bridgeRestartAt = 0;
                    logLine("watchdog restarting python side");
                    restartBridge();
                }
            } else if (!host.pythonGone) {
                host.pythonGone = true;
                drawPlaceholder();
            }
            if (host.dirty && host.shown) paint();
        }
        return 0;
    case kOutsideClick:
        sendEvent("\"t\":\"pointer\",\"kind\":\"outside\"");
        return 0;
    case WM_HOTKEY:
        if (wParam == kHotkeyId) toggleVisible();
        if (wParam == kGameHotkeyId) sendCommand("game_toggle");
        if (wParam == kSelectHotkeyId) sendCommand("selection");
        return 0;
    case WM_DISPLAYCHANGE:
    case WM_DPICHANGED: {
        host.scale = dpiScaleFor(hwnd);
        applyBounds();
        sendInit();
        host.dirty = host.fullRepaint = true;
        host.lastEnv.clear();
        return 0;
    }
    case WM_SETTINGCHANGE:  // the taskbar moved or changed size
        if (wParam == SPI_SETWORKAREA) applyBounds();
        break;
    case WM_POWERBROADCAST:  // waking from sleep can leave the window blank
        if (wParam == PBT_APMRESUMEAUTOMATIC) {
            host.dirty = host.fullRepaint = true;
            host.nextWatch = host.nextTopmost = 0;
        }
        break;
    case WM_DESTROY:
        Shell_NotifyIconW(NIM_DELETE, &host.tray);
        PostQuitMessage(0);
        return 0;
    default:
        break;
    }
    return DefWindowProcW(hwnd, message, wParam, lParam);
}

std::wstring executableFolder() {
    wchar_t path[MAX_PATH]{};
    GetModuleFileNameW(nullptr, path, MAX_PATH);
    std::wstring full(path);
    const std::size_t slash = full.find_last_of(L'\\');
    return slash == std::wstring::npos ? L"." : full.substr(0, slash);
}

bool createWindow(HINSTANCE instance) {
    WNDCLASSEXW wc{};
    wc.cbSize = sizeof(wc);
    wc.lpfnWndProc = windowProc;
    wc.hInstance = instance;
    wc.hCursor = LoadCursorW(nullptr, IDC_ARROW);
    wc.lpszClassName = kWindowClass;
    if (!RegisterClassExW(&wc)) return false;

    host.scale = dpiScaleFor(nullptr);
    logLine("scale " + std::to_string(host.scale));
    const int w = int(std::lround(host.width * host.scale));
    const int h = int(std::lround(host.height * host.scale));

    host.hwnd = CreateWindowExW(
        WS_EX_LAYERED | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE | WS_EX_TOPMOST, kWindowClass,
        L"echo", WS_POPUP, 0, 0, w, h, nullptr, nullptr, instance, nullptr);
    if (!host.hwnd) return false;
    applyBounds();
    ShowWindow(host.hwnd, SW_SHOWNOACTIVATE);
    return true;
}

void addTrayIcon(HINSTANCE instance) {
    host.tray.cbSize = sizeof(host.tray);
    host.tray.hWnd = host.hwnd;
    host.tray.uID = 1;
    host.tray.uFlags = NIF_MESSAGE | NIF_ICON | NIF_TIP;
    host.tray.uCallbackMessage = kTrayMessage;
    host.tray.hIcon = LoadIconW(instance, MAKEINTRESOURCEW(kAppIcon));
    if (!host.tray.hIcon) host.tray.hIcon = LoadIconW(nullptr, IDI_APPLICATION);
    wcscpy_s(host.tray.szTip, L"echo");
    Shell_NotifyIconW(NIM_ADD, &host.tray);
}

}  // namespace

int WINAPI wWinMain(HINSTANCE instance, HINSTANCE, LPWSTR, int) {
    enablePerMonitorDpi();

    HANDLE instanceMutex = CreateMutexW(nullptr, TRUE, L"Local\\echo");
    if (GetLastError() == ERROR_ALREADY_EXISTS) {
        HWND existing = FindWindowW(kWindowClass, nullptr);
        if (existing) PostMessageW(existing, kShowInstance, 0, 0);
        if (instanceMutex) CloseHandle(instanceMutex);
        return 0;
    }

    if (!host.gfx.init()) {
        MessageBoxW(nullptr, L"Direct2D is not available on this system.", L"echo",
                    MB_ICONERROR);
        return 1;
    }
    host.root = executableFolder();
    CoInitializeEx(nullptr, COINIT_APARTMENTTHREADED);  // for album art decoding
    migrateFromTheOldName();
    host.autostart = autostartEnabled();
    if (!createWindow(instance)) return 1;
    host.taskbarCreated = RegisterWindowMessageW(L"TaskbarCreated");
    addTrayIcon(instance);
    DragAcceptFiles(host.hwnd, TRUE);   // files can be dropped on the notch
    RegisterHotKey(host.hwnd, kHotkeyId, MOD_CONTROL | MOD_ALT, 'E');
    RegisterHotKey(host.hwnd, kGameHotkeyId, MOD_CONTROL | MOD_ALT, 'G');
    RegisterHotKey(host.hwnd, kSelectHotkeyId, MOD_CONTROL | MOD_ALT, 'S');
    updateResources();

    host.bridge.notify(host.hwnd, kBridgeData);
    QueryPerformanceFrequency(&host.clockFrequency);
    restartBridge();
    host.lastTick = 0;
    SetTimer(host.hwnd, kFrameTimer, 16, nullptr);

    MSG message;
    while (GetMessageW(&message, nullptr, 0, 0) > 0) {
        TranslateMessage(&message);
        DispatchMessageW(&message);
    }
    KillTimer(host.hwnd, kFrameTimer);
    UnregisterHotKey(host.hwnd, kHotkeyId);
    if (mouseHook) UnhookWindowsHookEx(mouseHook);
    if (keyHook) UnhookWindowsHookEx(keyHook);
    if (host.finePeriod) timeEndPeriod(1);
    UnregisterHotKey(host.hwnd, kGameHotkeyId);
    UnregisterHotKey(host.hwnd, kSelectHotkeyId);
    host.bridge.stop();
    CoUninitialize();
    if (instanceMutex) CloseHandle(instanceMutex);
    return 0;
}
