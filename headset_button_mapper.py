# -*- coding: utf-8 -*-
"""3.5mm headset inline-button -> keyboard shortcut mapper (mic-transient based).

The Realtek SST driver on this machine does NOT report the 3.5mm inline button
as a HID/media key. However the button electrically shorts the mic line, which
produces a pair of very fast transients in the mic capture stream (one on press,
one on release, 50-650 ms apart). This helper listens to the microphone in
shared mode, detects press+release pulse pairs, and injects keyboard shortcuts:

  single click  -> Ctrl+LeftAlt+Shift+Space (configurable, see headset_mapper_config.json)
  double click  -> Enter           (send message in WeChat)

A single click fires after the double-click window (default 0.55 s) expires;
if a second complete click arrives inside that window, Enter is injected instead.

Usage:
  pythonw headset_button_mapper.py                 # run in background (no console)
  python  headset_button_mapper.py --dur=30        # test run for 30s
  python  headset_button_mapper.py --no-inject     # detect only, log events
  python  headset_button_mapper.py --combo=ctrl+lalt+shift+space --double-combo=enter
  python  headset_button_mapper.py --double-window=0.55   # 0 disables double click
  python  headset_button_mapper.py --install-startup   # autostart with Windows
"""
import ctypes, ctypes.wintypes as wt, sys, os, time, struct, math, argparse, threading, json

def base_dir():
    """Data directory: next to the exe when frozen, next to the script otherwise."""
    if getattr(sys, "frozen", False):
        return os.path.dirname(os.path.abspath(sys.executable))
    return os.path.dirname(os.path.abspath(__file__))


HERE = base_dir()
CONFIG_PATH = os.path.join(HERE, "headset_mapper_config.json")


def load_config(path=CONFIG_PATH):
    """Read key-mapping overrides from the shared JSON config (missing = defaults)."""
    try:
        with open(path, "r", encoding="utf-8") as f:
            cfg = json.load(f)
    except Exception:
        return {}
    return cfg if isinstance(cfg, dict) else {}

winmm = ctypes.WinDLL("winmm")
user32 = ctypes.WinDLL("user32")
kernel32 = ctypes.WinDLL("kernel32")


def _pid_alive(pid):
    h = kernel32.OpenProcess(0x1000, False, pid)
    if not h:
        return False
    try:
        code = wt.DWORD()
        kernel32.GetExitCodeProcess(h, ctypes.byref(code))
        return code.value == 259  # STILL_ACTIVE
    finally:
        kernel32.CloseHandle(h)

# ---------------- winmm capture ----------------
class WAVEFORMATEX(ctypes.Structure):
    _fields_ = [("wFormatTag", wt.WORD), ("nChannels", wt.WORD), ("nSamplesPerSec", wt.DWORD),
                ("nAvgBytesPerSec", wt.DWORD), ("nBlockAlign", wt.WORD), ("wBitsPerSample", wt.WORD),
                ("cbSize", wt.WORD)]

class WAVEHDR(ctypes.Structure):
    _fields_ = [("lpData", ctypes.c_void_p), ("dwBufferLength", wt.DWORD), ("dwBytesRecorded", wt.DWORD),
                ("dwUser", ctypes.c_size_t), ("dwFlags", wt.DWORD), ("dwLoops", wt.DWORD),
                ("lpNext", ctypes.c_void_p), ("reserved", ctypes.c_size_t)]

winmm.waveInOpen.argtypes = [ctypes.c_void_p, wt.UINT, ctypes.c_void_p, ctypes.c_size_t, ctypes.c_size_t, wt.DWORD]
winmm.waveInOpen.restype = wt.UINT
winmm.waveInPrepareHeader.argtypes = [wt.HANDLE, ctypes.c_void_p, wt.UINT]
winmm.waveInPrepareHeader.restype = wt.UINT
winmm.waveInAddBuffer.argtypes = [wt.HANDLE, ctypes.c_void_p, wt.UINT]
winmm.waveInAddBuffer.restype = wt.UINT
winmm.waveInStart.argtypes = [wt.HANDLE]
winmm.waveInStart.restype = wt.UINT
winmm.waveInStop.argtypes = [wt.HANDLE]
winmm.waveInReset.argtypes = [wt.HANDLE]
winmm.waveInUnprepareHeader.argtypes = [wt.HANDLE, ctypes.c_void_p, wt.UINT]
winmm.waveInClose.argtypes = [wt.HANDLE]

WHDR_DONE = 0x00000001
CALLBACK_NULL = 0
WAVE_MAPPER = 0xFFFFFFFF
SR = 16000
MONO16 = 2  # bytes per sample

# ---------------- SendInput ----------------
ULONG_PTR = ctypes.c_size_t
class KEYBDINPUT(ctypes.Structure):
    _fields_ = [("wVk", wt.WORD), ("wScan", wt.WORD), ("dwFlags", wt.DWORD),
                ("time", wt.DWORD), ("dwExtraInfo", ULONG_PTR)]

class MOUSEINPUT(ctypes.Structure):
    _fields_ = [("dx", wt.LONG), ("dy", wt.LONG), ("mouseData", wt.DWORD), ("dwFlags", wt.DWORD),
                ("time", wt.DWORD), ("dwExtraInfo", ULONG_PTR)]

class _INPUTUNION(ctypes.Union):
    _fields_ = [("ki", KEYBDINPUT), ("mi", MOUSEINPUT)]

class INPUT(ctypes.Structure):
    _fields_ = [("type", wt.DWORD), ("u", _INPUTUNION)]

INPUT_KEYBOARD = 1
KEYEVENTF_KEYUP = 0x0002
user32.SendInput.argtypes = [wt.UINT, ctypes.c_void_p, ctypes.c_int]
user32.SendInput.restype = wt.UINT

# Use explicit left-side modifier VKs + scan codes: generic VK_SHIFT/VK_CONTROL
# injection gets mangled (seen as 0xE8 / missing events) when combined with Win.
VK = {
    "ctrl": 0xA2, "control": 0xA2, "lctrl": 0xA2, "rctrl": 0xA3,
    "shift": 0xA0, "lshift": 0xA0, "rshift": 0xA1,
    "alt": 0xA4, "lalt": 0xA4, "ralt": 0xA5,
    "win": 0x5B, "lwin": 0x5B, "rwin": 0x5C,
    "space": 0x20, "enter": 0x0D, "tab": 0x09, "esc": 0x1B,
    "f1": 0x70, "f2": 0x71, "f3": 0x72, "f4": 0x73, "f5": 0x74, "f6": 0x75,
    "f7": 0x76, "f8": 0x77, "f9": 0x78, "f10": 0x79, "f11": 0x7A, "f12": 0x7B,
}
for c in "abcdefghijklmnopqrstuvwxyz0123456789":
    VK[c] = ord(c.upper())

user32.MapVirtualKeyW.argtypes = [wt.UINT, wt.UINT]
user32.MapVirtualKeyW.restype = wt.UINT

def vk_scan(vk):
    return user32.MapVirtualKeyW(vk, 0) & 0xFF

def parse_combo(combo):
    keys = []
    for part in combo.lower().replace(" ", "").split("+"):
        if not part:
            continue
        if part not in VK:
            raise SystemExit(f"unknown key in combo: {part}")
        keys.append(VK[part])
    if not keys:
        raise SystemExit("empty combo")
    return keys

def _send_key(vk, up=False):
    inp = INPUT()
    inp.type = INPUT_KEYBOARD
    inp.u.ki = KEYBDINPUT(wVk=vk, wScan=vk_scan(vk),
                          dwFlags=KEYEVENTF_KEYUP if up else 0, time=0, dwExtraInfo=0)
    user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(INPUT))

def inject_combo(vks, hold=0.15, gap=0.02):
    for vk in vks:
        _send_key(vk, False)
        time.sleep(gap)
    time.sleep(hold)
    for vk in reversed(vks):
        _send_key(vk, True)
        time.sleep(gap)

# ---------------- detection ----------------
class Detector:
    FRAME_MS = 20
    FRAME_LEN = SR * FRAME_MS // 1000  # 320 samples

    def __init__(self, opts, log):
        self.o = opts
        self.log = log
        self.prev_pks = []
        self.last_pulse = -9.0
        self.pending = None      # (t_press, strong) waiting for release pulse
        self.tap = None          # (t_down, t_up, deadline) completed click waiting for 2nd click
        self.consume_until = 0.0 # swallow the release pulse of a double-click's 2nd press
        self.buf = bytearray()
        self.t0 = time.time()
        self.triggers = 0
        self.n_frames = 0

    def feed(self, data, t_now):
        self.buf.extend(data)
        blen = self.FRAME_LEN * MONO16
        while len(self.buf) >= blen:
            chunk = bytes(self.buf[:blen]); del self.buf[:blen]
            self.process_frame(chunk, t_now)
            t_now += self.FRAME_MS / 1000.0

    def process_frame(self, chunk, t):
        self.n_frames += 1
        n = len(chunk) // 2
        s = struct.unpack(f"<{n}h", chunk)
        pk = max(abs(v) for v in s) if s else 0
        dx = 0
        prev = s[0]
        for v in s[1:]:
            d = v - prev
            if d < 0: d = -d
            if d > dx: dx = d
            prev = v
        rms = math.sqrt(sum(v * v for v in s) / n) if n else 0.0
        crest = pk / rms if rms > 0.5 else 0.0

        prevmax = max(self.prev_pks[-3:]) if self.prev_pks else 0
        ref = max(prevmax, self.o.onset_floor)
        is_onset = pk >= self.o.onset_ratio * ref and (t - self.last_pulse) >= self.o.cooldown
        # strong pulse: near full-scale electrical short of the mic line (real button)
        strong = (pk >= self.o.pk_thr and dx >= self.o.dx_thr and crest >= self.o.crest_thr and is_onset)
        # weak pulse: allowed as the weaker edge of a pair only
        weak = (pk >= self.o.weak_pk_thr and dx >= self.o.weak_dx_thr and crest >= self.o.crest_thr and is_onset)
        is_pulse = strong or weak

        self.prev_pks.append(pk)
        self.prev_pks = self.prev_pks[-8:]

        # drop stale pending press
        if self.pending is not None and (t - self.pending[0]) > self.o.pending_timeout:
            if self.o.verbose:
                print(f"PENDING TIMEOUT t={self.pending[0] - self.t0:.2f}")
            self.pending = None
            if self.tap is not None:      # second click never completed -> first was single
                d_down, d_up, _ = self.tap
                self.tap = None
                self.fire(d_up, d_down, "single")

        # tap window expired without a second click -> single click
        if self.tap is not None and self.pending is None and t >= self.tap[2]:
            d_down, d_up, _ = self.tap
            self.tap = None
            self.fire(d_up, d_down, "single")

        if self.consume_until and t > self.consume_until:
            self.consume_until = 0.0

        if not is_pulse:
            return
        self.last_pulse = t
        self.log(f"PULSE t={t - self.t0:7.3f} pk={pk} dx={dx} rms={rms:.0f} crest={crest:.1f} "
                 f"({'strong' if strong else 'weak'})")
        if self.o.verbose:
            print(f"PULSE t={t - self.t0:6.2f} pk={pk} dx={dx} crest={crest:.1f} {'S' if strong else 'w'}")

        # release pulse of a double-click's 2nd press: swallow it
        if self.consume_until:
            self.log("  (2nd click release pulse consumed)")
            self.consume_until = 0.0
            return

        if self.pending is None:
            if self.tap is not None and t <= self.tap[2]:
                # pulse inside double-click window after a complete click:
                # a strong pulse = 2nd press -> double click; weak = speech noise, ignore
                if strong:
                    d_down, d_up, _ = self.tap
                    self.tap = None
                    self.fire(t, d_down, "double")
                    self.consume_until = t + self.o.pair_hi
                else:
                    self.log("  weak pulse ignored while waiting 2nd click")
                return
            self.pending = (t, strong)           # press edge, wait for release edge
            return
        t_prev, prev_strong = self.pending
        gap = t - t_prev
        if gap < self.o.pair_lo:
            self.log(f"  bounce ignored gap={gap*1000:.0f}ms")
            return
        if gap <= self.o.pair_hi and (strong or prev_strong):
            self.pending = None
            if self.o.double_window > 0:
                self.tap = (t_prev, t, t + self.o.double_window)
                if self.o.verbose:
                    print(f"TAP at {t - self.t0:.2f}s, waiting {self.o.double_window*1000:.0f}ms for 2nd click")
            else:
                self.fire(t, t_prev, "single")
        else:
            # too far apart, or two weak pulses (speech): treat this pulse as a new press
            self.pending = (t, strong)

    def fire(self, t, t_press, kind="single"):
        self.triggers += 1
        if kind == "double":
            combo_name, vks = self.o.double_combo, self.o.double_vks
        else:
            combo_name, vks = self.o.combo, self.o.vks
        self.log(f"TRIGGER #{self.triggers} [{kind}] t1={t_press - self.t0:.3f} "
                 f"t2={t - self.t0:.3f} gap={(t - t_press)*1000:.0f}ms -> inject {combo_name}")
        if self.o.verbose:
            print(f"TRIGGER #{self.triggers} [{kind}] at {t - self.t0:.2f}s -> {combo_name}")
        if not self.o.no_inject:
            try:
                inject_combo(vks)
            except Exception as e:
                self.log(f"inject failed: {e!r}")


# ---------------- main loop ----------------
def run_capture(opts, log, stop_event):
    det = Detector(opts, log)
    fmt = WAVEFORMATEX()
    fmt.wFormatTag = 1
    fmt.nChannels = 1
    fmt.nSamplesPerSec = SR
    fmt.wBitsPerSample = 16
    fmt.nBlockAlign = MONO16
    fmt.nAvgBytesPerSec = SR * MONO16

    NBUF = 6
    BUF_MS = 50
    buf_bytes = SR * MONO16 * BUF_MS // 1000

    def open_stream():
        h = wt.HANDLE()
        r = winmm.waveInOpen(ctypes.byref(h), WAVE_MAPPER, ctypes.byref(fmt), 0, 0, CALLBACK_NULL)
        if r != 0:
            return None, r
        bufs = []
        hdrs = []
        for _ in range(NBUF):
            b = ctypes.create_string_buffer(buf_bytes)
            hd = WAVEHDR()
            hd.lpData = ctypes.cast(b, ctypes.c_void_p)
            hd.dwBufferLength = buf_bytes
            winmm.waveInPrepareHeader(h, ctypes.byref(hd), ctypes.sizeof(WAVEHDR))
            winmm.waveInAddBuffer(h, ctypes.byref(hd), ctypes.sizeof(WAVEHDR))
            bufs.append(b); hdrs.append(hd)
        r = winmm.waveInStart(h)
        if r != 0:
            return None, r
        return (h, bufs, hdrs), 0

    def close_stream(st):
        h, bufs, hdrs = st
        try:
            winmm.waveInStop(h)
            winmm.waveInReset(h)
            for hd in hdrs:
                winmm.waveInUnprepareHeader(h, ctypes.byref(hd), ctypes.sizeof(WAVEHDR))
            winmm.waveInClose(h)
        except Exception:
            pass

    stream = None
    last_data = time.time()
    deadline = time.time() + opts.dur if opts.dur > 0 else None
    log(f"mapper start (dur={opts.dur}, combo={opts.combo}, double={opts.double_combo} "
        f"window={opts.double_window}, inject={not opts.no_inject})")

    while not stop_event.is_set():
        if deadline and time.time() > deadline:
            break
        if stream is None:
            stream, err = open_stream()
            if stream is None:
                log(f"waveInOpen/Start failed err={err}, retry in 1s")
                time.sleep(1.0)
                continue
            log("capture stream opened")
            last_data = time.time()
        h, bufs, hdrs = stream
        got = False
        stalled = False
        for i, hd in enumerate(hdrs):
            if hd.dwFlags & WHDR_DONE:
                nbytes = hd.dwBytesRecorded
                data = bytes(bufs[i].raw[:nbytes]) if nbytes else b""
                # re-arm
                winmm.waveInUnprepareHeader(h, ctypes.byref(hd), ctypes.sizeof(WAVEHDR))
                hd.dwFlags = 0
                hd.dwBytesRecorded = 0
                hd.dwBufferLength = buf_bytes
                if winmm.waveInPrepareHeader(h, ctypes.byref(hd), ctypes.sizeof(WAVEHDR)) != 0 or \
                   winmm.waveInAddBuffer(h, ctypes.byref(hd), ctypes.sizeof(WAVEHDR)) != 0:
                    stalled = True
                    break
                if data:
                    det.feed(data, time.time())
                got = True
                last_data = time.time()
        if stalled or (stream is not None and time.time() - last_data > opts.stall_timeout):
            log(f"capture stalled ({time.time() - last_data:.1f}s without buffers), reopening stream")
            close_stream(stream)
            stream = None
            last_data = time.time()
            time.sleep(0.5)
            continue
        if not got:
            time.sleep(0.004)

    if stream is not None:
        close_stream(stream)
    log(f"mapper end (frames={det.n_frames}, triggers={det.triggers})")
    return det


def install_startup():
    startup = os.path.join(os.environ.get("APPDATA", ""), r"Microsoft\Windows\Start Menu\Programs\Startup")
    lnk = os.path.join(startup, "HeadsetButtonMapper.lnk")
    if getattr(sys, "frozen", False):
        target, args = os.path.abspath(sys.executable), ""
    else:
        target = os.path.join(os.path.dirname(sys.executable), "pythonw.exe")
        args = '"%s"' % os.path.abspath(__file__)
    pyw = target
    script = os.path.abspath(sys.executable if getattr(sys, "frozen", False) else __file__)
    ps = f'''$s=(New-Object -COM WScript.Shell).CreateShortcut("{lnk}");
$s.TargetPath="{target}"; $s.Arguments='{args}';
$s.WorkingDirectory="{os.path.dirname(script)}"; $s.WindowStyle=7; $s.Description="Headset button mapper";
$s.Save()'''
    import subprocess
    r = subprocess.run(["powershell", "-NoProfile", "-Command", ps], capture_output=True, text=True)
    print("startup shortcut:", lnk, "rc=", r.returncode, r.stderr.strip())
    print("note: pythonw is required for silent background; check it exists:", os.path.exists(pyw))


def main():
    cfg = load_config()
    ap = argparse.ArgumentParser()
    ap.add_argument("--dur", type=float, default=0, help="seconds to run (0 = forever)")
    ap.add_argument("--combo", default=str(cfg.get("combo", "ctrl+lalt+shift+space")))
    ap.add_argument("--double-combo", default=str(cfg.get("double_combo", "enter")), dest="double_combo")
    ap.add_argument("--double-window", type=float, default=float(cfg.get("double_window", 0.55)), dest="double_window",
                    help="seconds after release to wait for a second click (0 = disable double click)")
    ap.add_argument("--no-inject", action="store_true")
    ap.add_argument("--pk-thr", type=float, default=18000, dest="pk_thr",
                    help="strong pulse: peak amplitude threshold")
    ap.add_argument("--dx-thr", type=float, default=8000, dest="dx_thr",
                    help="strong pulse: max sample-to-sample delta threshold")
    ap.add_argument("--weak-pk-thr", type=float, default=2500, dest="weak_pk_thr")
    ap.add_argument("--weak-dx-thr", type=float, default=1500, dest="weak_dx_thr")
    ap.add_argument("--crest-thr", type=float, default=3.5, dest="crest_thr")
    ap.add_argument("--onset-ratio", type=float, default=3.5, dest="onset_ratio")
    ap.add_argument("--onset-floor", type=float, default=40, dest="onset_floor")
    ap.add_argument("--cooldown", type=float, default=0.08)
    ap.add_argument("--pair-lo", type=float, default=0.05, dest="pair_lo")
    ap.add_argument("--pair-hi", type=float, default=0.65, dest="pair_hi")
    ap.add_argument("--pending-timeout", type=float, default=1.2, dest="pending_timeout")
    ap.add_argument("--stall-timeout", type=float, default=4.0, dest="stall_timeout",
                    help="seconds without capture buffers before reopening the stream")
    ap.add_argument("--log", default=os.path.join(HERE, "headset_mapper.log"))
    ap.add_argument("--pidfile", default=os.path.join(HERE, "headset_mapper.pid"),
                    help="pid file used by the tray controller ('' disables)")
    ap.add_argument("--verbose", action="store_true")
    ap.add_argument("--install-startup", action="store_true")
    opts = ap.parse_args()
    opts.vks = parse_combo(opts.combo)
    opts.double_vks = parse_combo(opts.double_combo)

    if opts.install_startup:
        install_startup()
        return

    logf = open(opts.log, "a", encoding="utf-8", buffering=1)
    def log(msg):
        line = f"[{time.strftime('%H:%M:%S')}] {msg}"
        logf.write(line + "\n")
        if opts.verbose:
            print(line, flush=True)

    # single-instance guard via pidfile
    pidfile = opts.pidfile
    if pidfile:
        old = 0
        try:
            with open(pidfile, "r", encoding="utf-8") as f:
                old = int(f.read().strip())
        except Exception:
            pass
        if old and old != os.getpid() and _pid_alive(old):
            log(f"another mapper is already running (pid {old}), exiting")
            logf.close()
            return
        try:
            with open(pidfile, "w", encoding="utf-8") as f:
                f.write(str(os.getpid()))
        except Exception:
            pidfile = None

    stop = threading.Event()
    try:
        run_capture(opts, log, stop)
    except KeyboardInterrupt:
        stop.set()
        log("interrupted")
    finally:
        if pidfile:
            try:
                with open(pidfile, "r", encoding="utf-8") as f:
                    if f.read().strip() == str(os.getpid()):
                        os.remove(pidfile)
            except Exception:
                pass
        logf.close()


if __name__ == "__main__":
    main()
