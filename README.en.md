# Headset Button Mapper

English | [简体中文](README.md)

Turn the inline button of a 3.5 mm headset into a freely configurable keyboard shortcut.

- **Single click** → injects a custom chord (default `ctrl+win+shift`, any combination works)
- **Double click** → injects `enter` (e.g. send a message in WeChat)

Built for the "reply from the headset button" use case.

## How it works

On the machine this was developed on, the Realtek SST driver does **not** report the
3.5 mm inline button as a HID / media key, so ordinary key-remapping tools never see it.

Pressing the button physically shorts the microphone line for an instant, which leaves a
pair of very fast transients in the mic capture stream (one on press, one on release,
50–650 ms apart). So this tool:

1. opens the microphone capture stream in shared mode;
2. detects press/release pulse pairs using peak / first-difference / crest-factor /
   onset-ratio thresholds;
3. waits for the double-click window (default 0.55 s) to expire, then injects the single
   click chord — or injects the double-click key if a second pulse pair arrives in time.

## Files

| File | Purpose |
| --- | --- |
| `headset_button_mapper.py` | Core: audio capture + pulse detection + key injection, fully CLI-configurable |
| `headset_mapper_tray.py` | Tray controller: status icon, start/stop/restart listening, open log/folder |
| `headset_mapper_settings.py` | Settings dialog: click a field and press the chord you want (Tkinter) |
| `headset_button_probe.py` | Probe: raw input / media keys / device change, to check what the button reports |
| `launcher.py` | Packaging entry point: dispatches `--role=tray|mapper|settings` (single-file exe) |
| `headset_mapper_config.json` | Key mapping (single-click chord, double-click key, double-click window) |
| `assets_icon.ico` | Tray / exe icon |
| `version_info.txt` | Windows version resource (ProductName / FileDescription / 1.0.2) |
| `install_shortcuts.ps1` | Creates/refreshes the Start Menu and Startup shortcuts (optional `-WithAumid`) |

## Run from source (Python 3 + dependencies)

```powershell
pip install -r requirements.txt
pythonw headset_mapper_tray.py     # tray stays resident and launches the background mapper
```

Run the core directly to tune it:

```powershell
python headset_button_mapper.py --dur=30            # test run for 30 s
python headset_button_mapper.py --no-inject         # detect only, do not inject keys
python headset_button_mapper.py --combo=ctrl+lalt+shift+space --double-combo=enter
python headset_button_mapper.py --install-startup   # write the Windows startup shortcut
```

## Build a single-file exe

```powershell
pip install -r requirements.txt pyinstaller
python -m PyInstaller --noconfirm --clean --onefile --noconsole ^
  --name HeadsetButtonMapper --icon assets_icon.ico ^
  --version-file version_info.txt ^
  --hidden-import pystray._win32 --collect-submodules pystray launcher.py
```

Output: `dist\HeadsetButtonMapper.exe` (about 32 MB, Python runtime and dependencies bundled).

The exe starts as the tray controller and re-launches copies of itself with
`--role=mapper` / `--role=settings`, so a single exe is all you need to ship. The config,
log and pid files live next to the exe.

## Usage

1. Double-click `HeadsetButtonMapper.exe`; a microphone icon appears in the tray
   (green dot = listening).
2. Right-click the tray icon: start / stop / restart listening, key mapping settings,
   view log, open working folder, quit.
3. In the settings dialog click a field and press the chord you want — all keys are
   swallowed while capturing, so the Win key will not open Start; press `Esc` to cancel.
4. Saving restarts the background mapper automatically.
5. Pinning to Start: Windows 11 has no "Pin to Start" in file context menus, and the
   **search results menu does not have it either** (only "Pin to taskbar") — that is
   normal Windows 11 behaviour for every app. Use
   **Start → All apps → right-click "耳机线控按钮映射 (Headset Button Mapper)" → Pin to Start**.
   Create the shortcuts first:

   ```powershell
   powershell -NoProfile -ExecutionPolicy Bypass -File install_shortcuts.ps1 -Exe "C:\path\HeadsetButtonMapper.exe"
   ```

   - creates the shortcuts in `%APPDATA%\...\Start Menu\Programs\` and `Startup\`
   - the shortcut name is bilingual on purpose: Windows search matches on the shortcut
     name, so a Chinese-only name makes a search for `Headset` return only the exe *file*
     result
   - by default it writes a plain `.lnk` (no `System.AppUserModel.ID`). Stamping an AUMID
     made things worse here: the app entry lost "Pin to Start" and previously pinned tiles
     disappeared, so AUMID is opt-in via `-WithAumid`
   - the script restarts `StartMenuExperienceHost` so the Start menu re-enumerates apps

## Configuration

`headset_mapper_config.json`:

```json
{
  "combo": "ctrl+win+shift",
  "double_combo": "enter",
  "double_window": 0.55
}
```

- `combo`: key injected on a single click. Supports `<single letter/digit>`, `space`
  `enter` `tab` `esc`, `f1`–`f12`, `` ` `` `-` `=`, and modifiers `ctrl` `lctrl` `rctrl`
  `lalt` `ralt` `lshift` `rshift` `lwin` `rwin`. Modifier order does not matter; modifiers
  are automatically placed before the pressed keys.
- `double_combo`: key injected on a double click; `double_window` is the double-click
  window in seconds (`0` disables double click).
- Command-line arguments take precedence over the config file.

## Known limitations

- Relies on microphone pulses, so it cannot detect the button when the mic is muted or the
  headset is unplugged.
- Windows only; capture uses winmm `waveIn`, injection uses `SendInput`.
- Headsets and inline remotes vary a lot. If detection fails, run `headset_button_probe.py`
  to see whether the button is reported at all, then tune `--pk-thr` / `--dx-thr` /
  `--onset-ratio` etc. with `--verbose`.

## License

MIT License, see `LICENSE`.
