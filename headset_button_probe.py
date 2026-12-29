# -*- coding: utf-8 -*-
"""Probe for 3.5mm headset button events on Windows.

Captures:
  - WH_KEYBOARD_LL  (all vt keys incl. media keys)
  - Raw Input (keyboard / consumer / system pages) + device change notify
  - GetAsyncKeyState polling fallback
  - WM_DEVICECHANGE for HID / audio interfaces
"""
import ctypes, ctypes.wintypes as wt, sys, time, threading, struct, os

user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
hid = ctypes.WinDLL("hid", use_last_error=True)

# ---- prototypes (64-bit safe) ----
user32.DefWindowProcW.argtypes = [wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM]
user32.DefWindowProcW.restype = ctypes.c_ssize_t
user32.CreateWindowExW.argtypes = [wt.DWORD, wt.LPCWSTR, wt.LPCWSTR, wt.DWORD, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, wt.HWND, wt.HMENU, wt.HINSTANCE, wt.LPVOID]
user32.CreateWindowExW.restype = wt.HWND
user32.RegisterClassExW.argtypes = [ctypes.c_void_p]
user32.RegisterClassExW.restype = wt.ATOM
user32.GetRawInputData.argtypes = [wt.HANDLE, wt.UINT, ctypes.c_void_p, ctypes.POINTER(wt.UINT), wt.UINT]
user32.GetRawInputData.restype = wt.UINT
user32.GetRawInputDeviceInfoW.argtypes = [wt.HANDLE, wt.UINT, ctypes.c_void_p, ctypes.POINTER(wt.UINT)]
user32.GetRawInputDeviceInfoW.restype = wt.UINT
user32.GetAsyncKeyState.argtypes = [ctypes.c_int]
user32.GetAsyncKeyState.restype = ctypes.c_short
user32.CallNextHookEx.argtypes = [wt.HANDLE, ctypes.c_int, wt.WPARAM, wt.LPARAM]
user32.CallNextHookEx.restype = ctypes.c_ssize_t
user32.SetWindowsHookExW.argtypes = [ctypes.c_int, ctypes.c_void_p, wt.HINSTANCE, wt.DWORD]
user32.SetWindowsHookExW.restype = wt.HANDLE
user32.UnhookWindowsHookEx.argtypes = [wt.HANDLE]
user32.UnhookWindowsHookEx.restype = wt.BOOL
user32.PeekMessageW.argtypes = [ctypes.c_void_p, wt.HWND, wt.UINT, wt.UINT, wt.UINT]
user32.PeekMessageW.restype = wt.BOOL
user32.TranslateMessage.argtypes = [ctypes.c_void_p]
user32.DispatchMessageW.argtypes = [ctypes.c_void_p]
user32.DispatchMessageW.restype = ctypes.c_ssize_t
user32.RegisterRawInputDevices.argtypes = [ctypes.c_void_p, wt.UINT, wt.UINT]
user32.RegisterRawInputDevices.restype = wt.BOOL
user32.keybd_event.argtypes = [wt.BYTE, wt.BYTE, wt.DWORD, ctypes.c_size_t]
kernel32.GetModuleHandleW.argtypes = [wt.LPCWSTR]
kernel32.GetModuleHandleW.restype = wt.HMODULE
hid.HidP_GetCaps.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
hid.HidP_GetCaps.restype = wt.ULONG

LOG_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "headset_button_probe.log")
_t0 = time.time()
_logf = open(LOG_PATH, "w", encoding="utf-8", buffering=1)

def log(msg):
    line = f"[{time.time() - _t0:7.3f}] {msg}"
    print(line, flush=True)
    _logf.write(line + "\n")

VK_NAMES = {
    0xB0: "VK_MEDIA_NEXT_TRACK", 0xB1: "VK_MEDIA_PREV_TRACK",
    0xB2: "VK_MEDIA_STOP", 0xB3: "VK_MEDIA_PLAY_PAUSE",
    0xAD: "VK_VOLUME_MUTE", 0xAE: "VK_VOLUME_DOWN", 0xAF: "VK_VOLUME_UP",
    0xA6: "VK_BROWSER_BACK", 0xA7: "VK_BROWSER_FORWARD", 0xA8: "VK_BROWSER_REFRESH",
    0xA9: "VK_BROWSER_STOP", 0xAA: "VK_BROWSER_SEARCH", 0xAB: "VK_BROWSER_FAVORITES",
    0xAC: "VK_BROWSER_HOME", 0x0D: "VK_RETURN", 0x20: "VK_SPACE",
    0x5B: "VK_LWIN", 0x5C: "VK_RWIN", 0x1B: "VK_ESCAPE",
}
def vkname(vk):
    if vk in VK_NAMES:
        return f"{VK_NAMES[vk]}(0x{vk:02X})"
    ch = chr(vk) if 0x20 <= vk < 0x7F else "?"
    return f"0x{vk:02X}('{ch}')"

# ---------- Raw input structs ----------
class RAWINPUTDEVICE(ctypes.Structure):
    _fields_ = [("usUsagePage", wt.USHORT), ("usUsage", wt.USHORT),
                ("dwFlags", wt.DWORD), ("hwndTarget", wt.HWND)]

class RAWINPUTHEADER(ctypes.Structure):
    _fields_ = [("dwType", wt.DWORD), ("dwSize", wt.DWORD),
                ("hDevice", wt.HANDLE), ("wParam", wt.WPARAM)]

class RAWKEYBOARD(ctypes.Structure):
    _fields_ = [("MakeCode", wt.USHORT), ("Flags", wt.USHORT), ("Reserved", wt.USHORT),
                ("VKey", wt.USHORT), ("Message", wt.UINT), ("ExtraInformation", wt.UINT)]

class RAWHID(ctypes.Structure):
    _fields_ = [("dwSizeHid", wt.DWORD), ("dwCount", wt.DWORD), ("bRawData", wt.BYTE * 1)]

class RID_DEVICE_INFO_HID(ctypes.Structure):
    _fields_ = [("dwVendorId", wt.DWORD), ("dwProductId", wt.DWORD),
                ("dwVersionNumber", wt.DWORD), ("usUsagePage", wt.USHORT), ("usUsage", wt.USHORT)]

class RID_DEVICE_INFO(ctypes.Structure):
    _fields_ = [("cbSize", wt.DWORD), ("dwType", wt.DWORD), ("hid", RID_DEVICE_INFO_HID)]

RIM_TYPEKEYBOARD = 1
RIM_TYPEMOUSE = 0
RIM_TYPEHID = 2

HIDP_STATUS_SUCCESS = 0x00110000

class HIDP_CAPS(ctypes.Structure):
    _fields_ = [("Usage", wt.USHORT), ("UsagePage", wt.USHORT),
                ("InputReportByteLength", wt.USHORT), ("OutputReportByteLength", wt.USHORT),
                ("FeatureReportByteLength", wt.USHORT),
                ("Reserved", wt.USHORT * 17),
                ("NumberLinkCollectionNodes", wt.USHORT),
                ("NumberInputButtonCaps", wt.USHORT), ("NumberInputValueCaps", wt.USHORT),
                ("NumberInputDataIndices", wt.USHORT),
                ("NumberOutputButtonCaps", wt.USHORT), ("NumberOutputValueCaps", wt.USHORT),
                ("NumberOutputDataIndices", wt.USHORT),
                ("NumberFeatureButtonCaps", wt.USHORT), ("NumberFeatureValueCaps", wt.USHORT),
                ("NumberFeatureDataIndices", wt.USHORT)]

_hid_caps_cache = {}
def dev_name(hdev):
    size = wt.UINT(0)
    user32.GetRawInputDeviceInfoW(hdev, 0x20000007, None, ctypes.byref(size))
    if size.value == 0:
        return "?"
    buf = ctypes.create_unicode_buffer(size.value)
    user32.GetRawInputDeviceInfoW(hdev, 0x20000007, buf, ctypes.byref(size))
    return buf.value

def hid_usage_name(page, usage):
    if page == 0x0C:
        return {0xB0: "Play", 0xB1: "Pause", 0xB2: "Record", 0xB3: "FastForward",
                0xB4: "Rewind", 0xB5: "ScanNextTrack", 0xB6: "ScanPreviousTrack",
                0xB7: "Stop", 0xCD: "Play/Pause", 0xE2: "Mute", 0xE9: "VolumeUp",
                0xEA: "VolumeDown", 0x20: "AC_Home", 0x24: "AC_Back",
                0x21: "AC_New", 0x30: "Power"}.get(usage, f"Consumer(0x{usage:02X})")
    if page == 0x01:
        return {0x80: "SystemPowerDown", 0x81: "SystemSleep", 0x82: "SystemWakeUp"}.get(
            usage, f"GenericDesktop(0x{usage:02X})")
    return f"Page0x{page:02X}_0x{usage:02X}"

def decode_hid(hdev, data_bytes):
    # use device caps + HidP_GetUsages to decode consumer usages from report
    preparsed = None
    size = wt.UINT(0)
    if user32.GetRawInputDeviceInfoW(hdev, 0x20000005, None, ctypes.byref(size)) and size.value:
        buf = ctypes.create_string_buffer(size.value)
        if user32.GetRawInputDeviceInfoW(hdev, 0x20000005, buf, ctypes.byref(size)):
            preparsed = ctypes.cast(buf, ctypes.c_void_p)
            caps = HIDP_CAPS()
            st = hid.HidP_GetCaps(preparsed, ctypes.byref(caps))
            if st == HIDP_STATUS_SUCCESS:
                usage_lists = []
                if caps.NumberInputButtonCaps or caps.NumberInputValueCaps:
                    usage_lists = [(caps.UsagePage, 0x09 if caps.NumberInputButtonCaps else 0x00)]
                # brute: check button usage lists for button caps in each button cap page
                from ctypes import wintypes
                class HIDP_BUTTON_CAPS_MIN(ctypes.Structure):
                    _fields_ = [("UsagePage", wt.USHORT), ("ReportID", wt.BYTE), ("pad", wt.BYTE),
                                ("IsAlias", wt.BOOLEAN), ("BitField", wt.USHORT), ("LinkCollection", wt.USHORT),
                                ("LinkUsage", wt.USHORT), ("LinkUsagePage", wt.USHORT), ("IsRange", wt.BOOLEAN),
                                ("IsStringRange", wt.BOOLEAN), ("IsDesignatorRange", wt.BOOLEAN), ("IsAbsolute", wt.BOOLEAN),
                                ("res", wt.ULONG), ("u1", wt.ULONG * 4), ("u2", wt.ULONG * 4), ("u3", wt.ULONG * 4),
                                ("u4", wt.ULONG * 8), ("u5", wt.ULONG * 8)]
                return f"HID report {data_bytes.hex()} (caps page=0x{caps.UsagePage:02X} usage=0x{caps.Usage:02X})"
    return f"HID report {data_bytes.hex()}"

# ---------- Globals ----------
running = True
seen_vk = {}

def handle_raw(lparam):
    size = wt.UINT(0)
    user32.GetRawInputData(lparam, 0x10000003, None, ctypes.byref(size), ctypes.sizeof(RAWINPUTHEADER))
    if size.value == 0:
        return
    buf = ctypes.create_string_buffer(size.value)
    got = user32.GetRawInputData(lparam, 0x10000003, buf, ctypes.byref(size), ctypes.sizeof(RAWINPUTHEADER))
    if got == 0xFFFFFFFF:
        return
    hdr = RAWINPUTHEADER.from_buffer_copy(buf.raw[:ctypes.sizeof(RAWINPUTHEADER)])
    name = dev_name(hdr.hDevice)
    if hdr.dwType == RIM_TYPEKEYBOARD:
        kb = RAWKEYBOARD.from_buffer_copy(buf.raw[ctypes.sizeof(RAWINPUTHEADER):ctypes.sizeof(RAWINPUTHEADER)+ctypes.sizeof(RAWKEYBOARD)])
        log(f"RAW-KBD  vk={vkname(kb.VKey)} scan=0x{kb.MakeCode:02X} flags=0x{kb.Flags:04X} msg=0x{kb.Message:X} device={name}")
    elif hdr.dwType == RIM_TYPEHID:
        rest = buf.raw[ctypes.sizeof(RAWINPUTHEADER):]
        if len(rest) >= 8:
            sz, cnt = struct.unpack_from("<II", rest, 0)
            data = rest[8:8 + sz * cnt]
            # usage page from registry lookup via RIDI_DEVICEINFO
            info = RID_DEVICE_INFO()
            info.cbSize = ctypes.sizeof(RID_DEVICE_INFO)
            isz = wt.UINT(info.cbSize)
            user32.GetRawInputDeviceInfoW(hdr.hDevice, 0x2000000B, ctypes.byref(info), ctypes.byref(isz))
            log(f"RAW-HID  page=0x{info.hid.usUsagePage:04X} usage=0x{info.hid.usUsage:04X} vid=0x{info.hid.dwVendorId:04X} pid=0x{info.hid.dwProductId:04X} data={data.hex()} device={name}")
    else:
        log(f"RAW-OTHER type={hdr.dwType} device={name}")

def wndproc(hwnd, msg, wparam, lparam):
    try:
        if msg == 0x00FF:  # WM_INPUT
            handle_raw(lparam)
        elif msg == 0x00FE:  # WM_INPUT_DEVICE_CHANGE
            action = "ARRIVAL" if wparam == 1 else "REMOVAL"
            log(f"RAW-DEV  {action} device={dev_name(lparam)}")
        elif msg == 0x0219:  # WM_DEVICECHANGE
            log(f"SYS-DEVCHANGE wparam=0x{wparam:X} lparam=0x{lparam:X}")
        elif msg == 0x0002:  # WM_DESTROY
            user32.PostQuitMessage(0)
        return user32.DefWindowProcW(hwnd, msg, wparam, lparam)
    except Exception as e:
        log(f"wndproc error: {e!r}")
        return 0

LRESULT = ctypes.c_ssize_t
WNDPROC = ctypes.WINFUNCTYPE(LRESULT, wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM)

class WNDCLASSEXW(ctypes.Structure):
    _fields_ = [("cbSize", wt.UINT), ("style", wt.UINT), ("lpfnWndProc", WNDPROC),
                ("cbClsExtra", ctypes.c_int), ("cbWndExtra", ctypes.c_int), ("hInstance", wt.HINSTANCE),
                ("hIcon", wt.HICON), ("hCursor", wt.HANDLE), ("hbrBackground", wt.HBRUSH),
                ("lpszMenuName", wt.LPCWSTR), ("lpszClassName", wt.LPCWSTR), ("hIconSm", wt.HICON)]

HOOKPROC = ctypes.WINFUNCTYPE(LRESULT, ctypes.c_int, wt.WPARAM, wt.LPARAM)

class KBDLLHOOKSTRUCT(ctypes.Structure):
    _fields_ = [("vkCode", wt.DWORD), ("scanCode", wt.DWORD), ("flags", wt.DWORD),
                ("time", wt.DWORD), ("dwExtraInfo", ctypes.c_size_t)]

def kb_hook(code, wparam, lparam):
    if code >= 0:
        try:
            kb = ctypes.cast(lparam, ctypes.POINTER(KBDLLHOOKSTRUCT)).contents
            log(f"KB-HOOK   vk={vkname(kb.vkCode)} scan=0x{kb.scanCode:02X} flags=0x{kb.flags:04X} dir={'down' if wparam in (0,1) else 'up'}")
        except Exception as e:
            log(f"kb_hook err {e!r}")
    return user32.CallNextHookEx(None, code, wparam, lparam)

def poll_keys():
    interesting = list(range(0xB0, 0xB8)) + [0xAD, 0xAE, 0xAF, 0xA6, 0xA7, 0xA8, 0xA9, 0xAA, 0xAB, 0xAC,
                                             0x0D, 0x20, 0x1B, 0x5B, 0x5C]
    state = {}
    while running:
        for vk in interesting:
            down = user32.GetAsyncKeyState(vk) & 0x8000
            was = state.get(vk, False)
            if bool(down) != was:
                state[vk] = bool(down)
                log(f"KEYSTATE  vk={vkname(vk)} -> {'DOWN' if down else 'UP'}")
        time.sleep(0.02)

def simulate_vk(vk):
    user32.keybd_event(vk, 0, 0, 0)
    time.sleep(0.05)
    user32.keybd_event(vk, 0, 2, 0)

def main():
    selftest = "--selftest" in sys.argv
    dur = 60
    for a in sys.argv[1:]:
        if a.startswith("--dur="):
            dur = float(a.split("=")[1])

    hinst = kernel32.GetModuleHandleW(None)
    wc = WNDCLASSEXW()
    wc.cbSize = ctypes.sizeof(WNDCLASSEXW)
    wc.lpfnWndProc = WNDPROC(wndproc)
    wc.hInstance = hinst
    wc.lpszClassName = "PiHeadsetProbeWnd"
    atom = user32.RegisterClassExW(ctypes.byref(wc))
    if not atom:
        log(f"RegisterClassExW failed: {ctypes.get_last_error()}")
    hwnd = user32.CreateWindowExW(0, "PiHeadsetProbeWnd", "probe", 0, 0, 0, 0, 0,
                                  None, None, hinst, None)
    if not hwnd:
        log(f"CreateWindowExW failed: {ctypes.get_last_error()}")

    RIDEV_INPUTSINK = 0x00000100
    RIDEV_DEVNOTIFY = 0x00002000
    devs = [
        (0x01, 0x06, RIDEV_INPUTSINK | RIDEV_DEVNOTIFY),  # keyboard
        (0x01, 0x80, RIDEV_INPUTSINK | RIDEV_DEVNOTIFY),  # system control
        (0x0C, 0x01, RIDEV_INPUTSINK | RIDEV_DEVNOTIFY),  # consumer control
        (0x01, 0x07, RIDEV_INPUTSINK | RIDEV_DEVNOTIFY),  # keypad
    ]
    arr = (RAWINPUTDEVICE * len(devs))()
    for i, (p, u, f) in enumerate(devs):
        arr[i].usUsagePage, arr[i].usUsage, arr[i].dwFlags, arr[i].hwndTarget = p, u, f, hwnd
    ok = user32.RegisterRawInputDevices(ctypes.cast(arr, ctypes.c_void_p), len(devs), ctypes.sizeof(RAWINPUTDEVICE))
    log(f"RegisterRawInputDevices -> {ok} err={ctypes.get_last_error()}")

    # register device notifications for HID + audio interfaces
    class DEV_BROADCAST_DEVICEINTERFACE_W(ctypes.Structure):
        _fields_ = [("dbcc_size", wt.DWORD), ("dbcc_devicetype", wt.DWORD), ("dbcc_reserved", wt.DWORD),
                    ("dbcc_classguid", ctypes.c_byte * 16), ("dbcc_name", wt.WCHAR * 1)]
    # (skip explicit notifications; WM_DEVICECHANGE on message-only window is best-effort)

    kb_hook_cb = HOOKPROC(kb_hook)
    hook = user32.SetWindowsHookExW(13, ctypes.cast(kb_hook_cb, ctypes.c_void_p), None, 0)
    log(f"SetWindowsHookEx WH_KEYBOARD_LL -> {hook} err={ctypes.get_last_error()}")

    threading.Thread(target=poll_keys, daemon=True).start()

    log(f"=== PROBE START (dur={dur}s, selftest={selftest}) LOG={LOG_PATH} ===")
    if selftest:
        def st():
            time.sleep(2.5)
            log("SELFTEST: injecting VK_MEDIA_PLAY_PAUSE via keybd_event")
            simulate_vk(0xB3)
            time.sleep(1.0)
            log("SELFTEST: injecting VK_MEDIA_PLAY_PAUSE via SendInput-ish keybd_event done")
        threading.Thread(target=st, daemon=True).start()

    deadline = time.time() + dur
    msg = wt.MSG()
    while time.time() < deadline:
        while user32.PeekMessageW(ctypes.byref(msg), None, 0, 0, 1):
            user32.TranslateMessage(ctypes.byref(msg))
            user32.DispatchMessageW(ctypes.byref(msg))
        time.sleep(0.005)
    global running
    running = False
    user32.UnhookWindowsHookEx(hook) if hook else None
    log("=== PROBE END ===")

if __name__ == "__main__":
    main()
