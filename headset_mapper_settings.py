# -*- coding: utf-8 -*-
"""Settings dialog for headset_button_mapper.py.

Click a mapping box, then just press the key combination you want: a low-level
keyboard hook swallows every keystroke while capturing, so the chord is not
delivered to other apps (Win key will not open Start, etc.).  Press Esc alone
to cancel a capture.

Values are stored in headset_mapper_config.json next to the scripts and the
mapper process is restarted after saving.

Usage:
  pythonw headset_mapper_settings.py     # opened from the tray menu
"""
import os, sys, json, subprocess, time, threading, ctypes, ctypes.wintypes as wt

def base_dir():
    """Data directory: next to the exe when frozen, next to the script otherwise."""
    if getattr(sys, "frozen", False):
        return os.path.dirname(os.path.abspath(sys.executable))
    return os.path.dirname(os.path.abspath(__file__))


HERE = base_dir()
CFG_PATH = os.path.join(HERE, "headset_mapper_config.json")

DEFAULT_CFG = {"combo": "ctrl+lalt+shift+space", "double_combo": "enter", "double_window": 0.55}

# ---------------- low-level keyboard hook (capture & swallow) ----------------
user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

WH_KEYBOARD_LL = 13
WM_KEYDOWN, WM_KEYUP = 0x0100, 0x0101
WM_SYSKEYDOWN, WM_SYSKEYUP = 0x0104, 0x0105
WM_QUIT = 0x0012

LRESULT = ctypes.c_ssize_t
HOOKPROC = ctypes.WINFUNCTYPE(LRESULT, ctypes.c_int, wt.WPARAM, wt.LPARAM)


class KBDLLHOOKSTRUCT(ctypes.Structure):
    _fields_ = [("vkCode", wt.DWORD), ("scanCode", wt.DWORD), ("flags", wt.DWORD),
                ("time", wt.DWORD), ("dwExtraInfo", ctypes.c_size_t)]


user32.SetWindowsHookExW.argtypes = [ctypes.c_int, HOOKPROC, ctypes.c_void_p, wt.DWORD]
user32.SetWindowsHookExW.restype = ctypes.c_void_p
user32.CallNextHookEx.argtypes = [ctypes.c_void_p, ctypes.c_int, wt.WPARAM, wt.LPARAM]
user32.CallNextHookEx.restype = LRESULT
user32.UnhookWindowsHookEx.argtypes = [ctypes.c_void_p]
user32.UnhookWindowsHookEx.restype = wt.BOOL
user32.PostThreadMessageW.argtypes = [wt.DWORD, wt.UINT, wt.WPARAM, wt.LPARAM]
kernel32.GetModuleHandleW.argtypes = [wt.LPCWSTR]
kernel32.GetModuleHandleW.restype = ctypes.c_void_p
kernel32.GetCurrentThreadId.restype = wt.DWORD

# generic modifier VKs -> left/right specific (the LL hook usually gives specific ones already)
_GENERIC_MOD = {0x11: 0xA2, 0x12: 0xA4, 0x10: 0xA0}

_NAME_BY_VK = {
    0xA2: "lctrl", 0xA3: "rctrl",
    0xA4: "lalt", 0xA5: "ralt",
    0xA0: "lshift", 0xA1: "rshift",
    0x5B: "lwin", 0x5C: "rwin",
    0x20: "space", 0x0D: "enter", 0x09: "tab", 0x1B: "esc",
    0xC0: "`", 0xBD: "-", 0xBB: "=",
}
for _i in range(12):
    _NAME_BY_VK[0x70 + _i] = "f%d" % (_i + 1)


def vk_to_name(vk):
    if vk in _NAME_BY_VK:
        return _NAME_BY_VK[vk]
    if 0x41 <= vk <= 0x5A:      # A-Z
        return chr(vk).lower()
    if 0x30 <= vk <= 0x39:      # 0-9
        return chr(vk)
    return None


class KeyCapture:
    """Global low-level keyboard capture: swallows all keys while active."""

    def __init__(self):
        self.lock = threading.Lock()
        self.down = []          # vk codes in press order for the current chord
        self.held = set()       # currently held vk codes
        self.done = None        # ("ok", combo) | ("cancel", None) | ("error", msg)
        self.active = False
        self.tid = None
        self.hook = None
        self._proc = None
        self._ready = threading.Event()
        self._thread = None

    # -- hook thread --
    def _run(self):
        self.tid = kernel32.GetCurrentThreadId()
        self._proc = HOOKPROC(self._on_event)
        self.hook = user32.SetWindowsHookExW(WH_KEYBOARD_LL, self._proc,
                                             kernel32.GetModuleHandleW(None), 0)
        if not self.hook:
            self.done = ("error", "无法安装键盘钩子（err=%d）" % ctypes.get_last_error())
            self.active = False
            self._ready.set()
            return
        self._ready.set()
        msg = wt.MSG()
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            user32.TranslateMessage(ctypes.byref(msg))
            user32.DispatchMessageW(ctypes.byref(msg))
        user32.UnhookWindowsHookEx(self.hook)
        self.hook = None

    def _on_event(self, nCode, wParam, lParam):
        if nCode < 0 or not self.active:
            return user32.CallNextHookEx(None, nCode, wParam, lParam)
        kb = ctypes.cast(lParam, ctypes.POINTER(KBDLLHOOKSTRUCT)).contents
        vk = _GENERIC_MOD.get(kb.vkCode, kb.vkCode)
        is_down = wParam in (WM_KEYDOWN, WM_SYSKEYDOWN)

        if is_down:
            if vk not in self.held:
                self.held.add(vk)
                self.down.append(vk)
        else:
            self.held.discard(vk)
            if not self.held and self.down:
                keys = list(self.down)
                self.down = []
                if keys == [0x1B]:
                    self.done = ("cancel", None)
                else:
                    names = []
                    bad = None
                    for k in keys:
                        n = vk_to_name(k)
                        if n is None:
                            bad = k
                            break
                        names.append(n)
                    self.done = ("error", "不支持的按键 (vk=0x%02X)" % bad) if bad else ("ok", "+".join(names))
                self.active = False
                user32.PostThreadMessageW(self.tid, WM_QUIT, 0, 0)
        return 1  # swallow the key: nothing reaches other apps

    # -- public --
    def start(self):
        self.down = []
        self.held = set()
        self.done = None
        self.active = True
        self._ready.clear()
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()
        if not self._ready.wait(2.0):
            self.active = False
            self.done = ("error", "键盘钩子启动超时")

    def stop(self):
        self.active = False
        if self.tid:
            user32.PostThreadMessageW(self.tid, WM_QUIT, 0, 0)

    def poll(self):
        """Return ('ok', combo) / ('cancel', None) / ('error', msg) once finished, else None."""
        with self.lock:
            return self.done


# ---------------- config ----------------
def load_cfg():
    cfg = dict(DEFAULT_CFG)
    try:
        with open(CFG_PATH, "r", encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, dict):
            cfg.update({k: data[k] for k in DEFAULT_CFG if k in data})
    except Exception:
        pass
    return cfg


def main():
    import tkinter as tk
    from tkinter import ttk, messagebox
    import headset_button_mapper as mapper_impl
    import headset_mapper_tray as tray_ctl

    cfg = load_cfg()
    cap = KeyCapture()

    root = tk.Tk()
    root.title("耳机线控按钮 - 按键映射设置")
    root.resizable(False, False)

    frm = ttk.Frame(root, padding=14)
    frm.grid(row=0, column=0, sticky="nsew")

    v_combo = tk.StringVar(value=str(cfg.get("combo", "")))
    v_double = tk.StringVar(value=str(cfg.get("double_combo", "")))
    v_window = tk.StringVar(value=str(cfg.get("double_window", 0.55)))

    class CaptureBox(tk.Label):
        """Click to start global capture; shows the recorded chord."""

        def __init__(self, master, var):
            super().__init__(master, text=var.get() or "", relief="sunken", bd=1,
                             bg="white", anchor="w", padx=8, pady=6,
                             width=44, cursor="hand2")
            self.var = var
            self.bind("<Button-1>", self.begin)

        def sync(self):
            self.configure(text=self.var.get() or "")

        def begin(self, event=None):
            if cap.active:
                return
            self.configure(text="请按下组合键…（单独按 Esc 取消）", bg="#fff8c4")
            cap.start()
            root.after(50, self._poll)

        def _poll(self):
            res = cap.poll()
            if res is None:
                root.after(50, self._poll)
                return
            kind, payload = res
            self.configure(bg="white")
            if kind == "ok":
                self.var.set(payload)
            elif kind == "error":
                messagebox.showerror("捕获失败", payload, parent=root)
            self.sync()

    ttk.Label(frm, text="单点映射（按一下耳机按钮）：").grid(row=0, column=0, sticky="w", pady=(0, 2))
    e1 = CaptureBox(frm, v_combo)
    e1.grid(row=1, column=0, columnspan=2, sticky="we", pady=(0, 10))

    ttk.Label(frm, text="双击映射（快速按两下）：").grid(row=2, column=0, sticky="w", pady=(0, 2))
    e2 = CaptureBox(frm, v_double)
    e2.grid(row=3, column=0, columnspan=2, sticky="we", pady=(0, 10))

    ttk.Label(frm, text="双击判定窗口（秒，0 = 关闭双击）：").grid(row=4, column=0, sticky="w", pady=(0, 2))
    e3 = ttk.Entry(frm, textvariable=v_window, width=10)
    e3.grid(row=5, column=0, sticky="w", pady=(0, 10))

    ttk.Label(frm, text="点击上面两个白框即可开始捕获：按下想要的键，松开后自动填入。\n"
                        "捕获期间所有按键都被本窗口拦截，不会发给其他程序；单独按 Esc 取消捕获。\n"
                        "注意：这里必须是目标软件里实际设置的快捷键（微信“语音输入”= Ctrl+Win+Shift），\n"
                        "两边不一致时按了不会有任何反应。",
              foreground="#666666", justify="left").grid(
        row=6, column=0, columnspan=2, sticky="w", pady=(0, 12))

    def validate(combo, double_combo, window):
        for name, val in (("单点映射", combo), ("双击映射", double_combo)):
            if not val.strip():
                raise ValueError(f"{name}不能为空")
            try:
                mapper_impl.parse_combo(val)
            except SystemExit as e:
                raise ValueError(f"{name}里有无法识别的键：{e}")
        try:
            w = float(window)
            if w < 0:
                raise ValueError
        except ValueError:
            raise ValueError("双击判定窗口必须是非负数字（秒）")
        return w

    def do_save():
        try:
            w = validate(v_combo.get(), v_double.get(), v_window.get())
        except ValueError as e:
            messagebox.showerror("保存失败", str(e), parent=root)
            return
        new_cfg = {
            "combo": v_combo.get().strip().lower().replace(" ", ""),
            "double_combo": v_double.get().strip().lower().replace(" ", ""),
            "double_window": w,
        }
        try:
            with open(CFG_PATH, "w", encoding="utf-8") as f:
                json.dump(new_cfg, f, ensure_ascii=False, indent=2)
        except Exception as e:
            messagebox.showerror("保存失败", f"写入配置失败：{e!r}", parent=root)
            return
        # restart the background mapper with the new mapping
        tray_ctl.kill_mapper()
        pid = tray_ctl.start_mapper()
        if pid:
            messagebox.showinfo("已保存", f"映射已保存并重启监听。\n\n单点：{new_cfg['combo']}\n"
                                        f"双击：{new_cfg['double_combo']}", parent=root)
        else:
            messagebox.showwarning("已保存", "映射已保存，但监听进程未能启动。\n请到托盘菜单里点“重启监听”。",
                                   parent=root)
        root.destroy()

    def do_reset():
        v_combo.set(DEFAULT_CFG["combo"])
        v_double.set(DEFAULT_CFG["double_combo"])
        v_window.set(str(DEFAULT_CFG["double_window"]))
        e1.sync()
        e2.sync()

    def on_close():
        cap.stop()
        root.destroy()

    btns = ttk.Frame(frm)
    btns.grid(row=7, column=0, columnspan=2, sticky="e")
    ttk.Button(btns, text="恢复默认", command=do_reset).grid(row=0, column=0, padx=(0, 8))
    ttk.Button(btns, text="取消", command=on_close).grid(row=0, column=1, padx=(0, 8))
    ttk.Button(btns, text="保存并重启监听", command=do_save).grid(row=0, column=2)

    root.bind("<Escape>", lambda ev: on_close())
    root.protocol("WM_DELETE_WINDOW", on_close)

    root.attributes("-topmost", True)
    root.after(300, lambda: root.attributes("-topmost", False))
    root.update_idletasks()
    w, h = root.winfo_width(), root.winfo_height()
    sw, sh = root.winfo_screenwidth(), root.winfo_screenheight()
    root.geometry(f"+{(sw - w) // 2}+{(sh - h) // 2}")
    root.mainloop()


if __name__ == "__main__":
    main()
