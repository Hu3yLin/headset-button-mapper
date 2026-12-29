# -*- coding: utf-8 -*-
"""System-tray controller for headset_button_mapper.py.

Right-click the tray icon to:
  - see whether the mapper is running (PID)
  - restart / stop / start the mapper
  - open the log file or the working folder
  - quit (stops the mapper too)

Usage:
  pythonw headset_mapper_tray.py        # run in background (tray only)
"""
import os, sys, time, subprocess, threading, ctypes, ctypes.wintypes as wt, json

import pystray
from PIL import Image, ImageDraw

FROZEN = getattr(sys, "frozen", False)


def base_dir():
    """Data directory: next to the exe when frozen, next to the script otherwise."""
    if FROZEN:
        return os.path.dirname(os.path.abspath(sys.executable))
    return os.path.dirname(os.path.abspath(__file__))


HERE = base_dir()
MAPPER = os.path.join(HERE, "headset_button_mapper.py")
SETTINGS = os.path.join(HERE, "headset_mapper_settings.py")
CONFIG = os.path.join(HERE, "headset_mapper_config.json")
LOG = os.path.join(HERE, "headset_mapper.log")
PIDFILE = os.path.join(HERE, "headset_mapper.pid")
PYTHONW = os.path.join(os.path.dirname(sys.executable), "pythonw.exe")
if not os.path.exists(PYTHONW):
    PYTHONW = sys.executable

kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
kernel32.OpenProcess.argtypes = [wt.DWORD, wt.BOOL, wt.DWORD]
kernel32.OpenProcess.restype = wt.HANDLE
kernel32.GetExitCodeProcess.argtypes = [wt.HANDLE, ctypes.POINTER(wt.DWORD)]
kernel32.CloseHandle.argtypes = [wt.HANDLE]
kernel32.CreateMutexW.argtypes = [ctypes.c_void_p, wt.BOOL, wt.LPCWSTR]
kernel32.CreateMutexW.restype = wt.HANDLE

PROC_FILTER = "Name='pythonw.exe' or Name='python.exe' or Name='HeadsetButtonMapper.exe'"
DEFAULT_COMBO = "ctrl+lalt+shift+space"
# in frozen mode the mapper runs as the exe itself with --role=mapper (the tray has no such flag)
MATCH = "headset_button_mapper\\.py|HeadsetButtonMapper\\.exe.*--role=mapper"
PS_LIST = (f"Get-CimInstance Win32_Process -Filter \"{PROC_FILTER}\" | "
           f"Where-Object {{ $_.CommandLine -match '{MATCH}' }} | "
           f"Select-Object -ExpandProperty ProcessId")
PS_KILL = (f"Get-CimInstance Win32_Process -Filter \"{PROC_FILTER}\" | "
           f"Where-Object {{ $_.CommandLine -match '{MATCH}' }} | "
           f"ForEach-Object {{ Stop-Process -Id $_.ProcessId -Force }}")


CREATE_NO_WINDOW = 0x08000000


def _no_window():
    si = subprocess.STARTUPINFO()
    si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
    si.wShowWindow = 0
    return si


def _run_hidden(cmd, timeout=10):
    return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout,
                          startupinfo=_no_window(), creationflags=CREATE_NO_WINDOW)

def pid_alive(pid):
    h = kernel32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
    if not h:
        return False
    try:
        code = wt.DWORD()
        kernel32.GetExitCodeProcess(h, ctypes.byref(code))
        return code.value == 259  # STILL_ACTIVE
    finally:
        kernel32.CloseHandle(h)


def mapper_pid(allow_scan=False):
    """Return the live mapper PID, or 0."""
    try:
        with open(PIDFILE, "r", encoding="utf-8") as f:
            pid = int(f.read().strip())
        if pid and pid_alive(pid):
            return pid
    except Exception:
        pass
    if not allow_scan:
        return 0
    # fallback: scan processes (handles legacy mappers started without a pidfile)
    # NOTE: a scan costs ~1s (PowerShell startup), and the tray menu rebuilds on
    # the UI thread, so results are cached briefly to keep the menu responsive.
    now = time.time()
    cached = _scan_cache[1]
    if cached and now - _scan_cache[0] < SCAN_TTL and pid_alive(cached):
        return cached
    try:
        r = _run_hidden(["powershell", "-NoProfile", "-Command", PS_LIST], timeout=10)
        for tok in r.stdout.split():
            if tok.isdigit():
                _scan_cache[0], _scan_cache[1] = now, int(tok)
                return int(tok)
    except Exception:
        pass
    return 0


SCAN_TTL = 5.0
_scan_cache = [0.0, 0]


def kill_mapper():
    # pidfile first (fast path)
    try:
        with open(PIDFILE, "r", encoding="utf-8") as f:
            pid = int(f.read().strip())
        if pid and pid_alive(pid):
            _run_hidden(["taskkill", "/F", "/PID", str(pid)])
    except Exception:
        pass
    # sweep any leftover mapper instances
    try:
        _run_hidden(["powershell", "-NoProfile", "-Command", PS_KILL], timeout=15)
    except Exception:
        pass
    for _ in range(20):
        if not mapper_pid(allow_scan=True):
            break
        time.sleep(0.15)


def load_config():
    try:
        with open(CONFIG, "r", encoding="utf-8") as f:
            cfg = json.load(f)
    except Exception:
        return {}
    return cfg if isinstance(cfg, dict) else {}


def mapper_args():
    """Build mapper CLI args from the shared JSON config."""
    cfg = load_config()
    args = []
    if cfg.get("combo"):
        args.append("--combo=" + str(cfg["combo"]))
    if cfg.get("double_combo"):
        args.append("--double-combo=" + str(cfg["double_combo"]))
    if "double_window" in cfg:
        args.append("--double-window=" + str(cfg["double_window"]))
    return args


def mapper_cmd():
    """Command line that launches the background mapper (exe role or plain script)."""
    if FROZEN:
        return [sys.executable, "--role=mapper"]
    return [PYTHONW, MAPPER]


def settings_cmd():
    """Command line that launches the settings dialog."""
    if FROZEN:
        return [sys.executable, "--role=settings"]
    return [PYTHONW, SETTINGS]


def start_mapper():
    if not FROZEN and not os.path.exists(MAPPER):
        return 0
    pid = mapper_pid(allow_scan=True)
    if pid:
        return pid
    subprocess.Popen(mapper_cmd() + mapper_args(), cwd=HERE, creationflags=CREATE_NO_WINDOW,
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                     startupinfo=_no_window())
    for _ in range(40):
        time.sleep(0.15)
        pid = mapper_pid(allow_scan=True)
        if pid:
            return pid
    return 0


BLUE = (31, 111, 235, 255)      # #1F6FEB
BLUE_DARK = (20, 78, 170, 255)
WHITE = (255, 255, 255, 255)


def make_icon(running):
    img = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    # blue rounded tile so the icon stays visible on dark taskbars
    d.rounded_rectangle((3, 3, 61, 61), radius=14, fill=BLUE, outline=BLUE_DARK, width=2)
    # capsule (mic body)
    d.rounded_rectangle((25, 11, 39, 35), radius=7, fill=WHITE)
    # mic holder arc
    d.arc((19, 20, 45, 45), start=0, end=180, fill=WHITE, width=4)
    # stand
    d.line((32, 45, 32, 53), fill=WHITE, width=4)
    d.line((24, 54, 40, 54), fill=WHITE, width=4)
    # status dot
    d.ellipse((39, 39, 59, 59), fill=(46, 204, 113, 255) if running else (231, 76, 60, 255),
              outline=BLUE_DARK, width=2)
    return img


class TrayApp:
    def __init__(self, icon):
        self.icon = icon
        self.last_state = None

    def refresh(self):
        running = bool(mapper_pid())
        if running != self.last_state:
            self.last_state = running
            self.icon.icon = make_icon(running)
            self.icon.title = "耳机线控按钮映射：运行中" if running else "耳机线控按钮映射：已停止"
            # Rebuild the menu only when the state really flips: update_menu()
            # destroys and recreates the native menu, which would yank an open
            # popup menu away from under the cursor.
            try:
                self.icon.update_menu()
            except Exception:
                pass

    def status(self, item=None):
        # pidfile only: the menu text is built on the UI thread, so no process
        # scan here (a PowerShell scan costs ~1s and would stall the menu).
        pid = mapper_pid()
        return f"运行中 (PID {pid})" if pid else "已停止"

    def _spawn(self, fn):
        """Run a blocking mapper operation off the UI thread so the tray stays responsive."""
        threading.Thread(target=fn, daemon=True).start()

    def do_start(self, icon=None, item=None):
        self._spawn(self._start_worker)

    def _start_worker(self):
        start_mapper()
        self.refresh()

    def do_stop(self, icon=None, item=None):
        self._spawn(self._stop_worker)

    def _stop_worker(self):
        kill_mapper()
        self.refresh()

    def do_restart(self, icon=None, item=None):
        self._spawn(self._restart_worker)

    def _restart_worker(self):
        kill_mapper()
        start_mapper()
        self.refresh()

    def do_log(self, icon=None, item=None):
        if os.path.exists(LOG):
            os.startfile(LOG)

    def do_settings(self, icon=None, item=None):
        if FROZEN or os.path.exists(SETTINGS):
            subprocess.Popen(settings_cmd(), cwd=HERE)

    def do_dir(self, icon=None, item=None):
        os.startfile(HERE)

    def do_quit(self, icon=None, item=None):
        self._spawn(kill_mapper)
        self.icon.stop()

    def loop(self):
        while True:
            time.sleep(2.0)
            self.refresh()


def main():
    # single tray instance
    mutex = kernel32.CreateMutexW(None, False, "HeadsetMapperTrayMutex")
    if ctypes.get_last_error() == 183 and mutex:  # ERROR_ALREADY_EXISTS
        return

    running = bool(mapper_pid())  # fast path: keep icon appearance instant
    icon = pystray.Icon("headset_mapper_tray", make_icon(running),
                        "耳机线控按钮映射" + ("：运行中" if running else "：已停止"),
                        menu=pystray.Menu(
                            pystray.MenuItem(lambda item: app.status(), None, enabled=False),
                            pystray.MenuItem(lambda item: "单点: " + str(load_config().get("combo", DEFAULT_COMBO)),
                                             None, enabled=False),
                            pystray.MenuItem(lambda item: "双击: " + str(load_config().get("double_combo", "enter")),
                                             None, enabled=False),
                            pystray.Menu.SEPARATOR,
                            pystray.MenuItem("重启监听", lambda icon, item: app.do_restart()),
                            pystray.MenuItem("启动监听", lambda icon, item: app.do_start()),
                            pystray.MenuItem("停止监听", lambda icon, item: app.do_stop()),
                            pystray.Menu.SEPARATOR,
                            pystray.MenuItem(lambda item: "按键映射设置…", lambda icon, item: app.do_settings()),
                            pystray.MenuItem("查看日志", lambda icon, item: app.do_log()),
                            pystray.MenuItem("打开工作目录", lambda icon, item: app.do_dir()),
                            pystray.Menu.SEPARATOR,
                            pystray.MenuItem("退出", lambda icon, item: app.do_quit()),
                        ))
    app = TrayApp(icon)
    app.last_state = running

    threading.Thread(target=app.loop, daemon=True).start()
    # make sure the mapper is up when the tray starts
    if not running:
        threading.Thread(target=lambda: (start_mapper(), app.refresh()), daemon=True).start()
    icon.run()


if __name__ == "__main__":
    main()
