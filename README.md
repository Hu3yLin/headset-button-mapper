# Headset Button Mapper（耳机线控按钮映射）

简体中文 | [English](README.en.md)

把 3.5mm 耳机的线控按钮变成一个可自由配置的键盘快捷键。

单点线控按钮 → 发送一组自定义组合键（默认 `ctrl+win+shift`，可改成任意组合键）；
双击线控按钮 → 发送 `enter`（微信发消息）。适合"耳机按键回消息"这类场景。

## 原理

这台机器上的 Realtek SST 驱动**不**把 3.5mm 线控按钮上报成 HID / 媒体键，
所以常规的按键映射工具抓不到这个按钮。

但按钮按下的一瞬间会在物理上短接麦克风线路，导致麦克风采集流里出现一对非常快的
瞬态脉冲（按下一次、回弹一次，间隔 50~650 ms）。本工具因此：

1. 以 shared 模式打开麦克风采集流；
2. 用峰值 / 一阶差分 / 峰均比 / 起始比值等阈值识别这种"按-放"脉冲对；
3. 单点等待双击窗口（默认 0.55 s）到期后注入组合键，窗口内来了第二组脉冲则注入双击键。

## 文件

| 文件 | 作用 |
| --- | --- |
| `headset_button_mapper.py` | 核心：音频采集 + 脉冲检测 + 按键注入，带命令行参数 |
| `headset_mapper_tray.py` | 系统托盘控制器：状态图标、启停/重启监听、打开日志/目录 |
| `headset_mapper_settings.py` | 设置窗口：点一下输入框，直接按你要的组合键即可录制（Tkinter） |
| `headset_button_probe.py` | 探测工具：抓原始输入 / 媒体键 / 设备变化，用于确认按钮是否被系统上报 |
| `launcher.py` | 打包入口：按 `--role=tray|mapper|settings` 分发（单文件 exe 用） |
| `headset_mapper_config.json` | 键位配置（单点组合键、双击键、双击窗口） |
| `assets_icon.ico` | 托盘 / exe 图标 |
| `version_info.txt` | exe 版本资源（ProductName / FileDescription / 版本号 1.0.2） |
| `install_shortcuts.ps1` | 建/刷新开始菜单与自启动快捷方式（可选 `-WithAumid` 写 AppUserModelID） |

## 直接运行（需要 Python 3 + 依赖）

```powershell
pip install -r requirements.txt
pythonw headset_mapper_tray.py     # 托盘常驻，自动拉起后台监听
```

单独调参运行核心：

```powershell
python headset_button_mapper.py --dur=30            # 试跑 30 秒
python headset_button_mapper.py --no-inject         # 只检测不注入按键
python headset_button_mapper.py --combo=ctrl+lalt+shift+space --double-combo=enter
python headset_button_mapper.py --install-startup   # 写入开机自启动快捷方式
```

## 打包成单文件 exe

```powershell
pip install -r requirements.txt pyinstaller
python -m PyInstaller --noconfirm --clean --onefile --noconsole ^
  --name HeadsetButtonMapper --icon assets_icon.ico ^
  --version-file version_info.txt ^
  --hidden-import pystray._win32 --collect-submodules pystray launcher.py
```

产物：`dist\HeadsetButtonMapper.exe`（约 32 MB，自带 Python 运行时与依赖）。

exe 启动后是托盘控制器；它会以 `--role=mapper` / `--role=settings` 的方式再拉起
自身的副本，所以只需要分发这一个 exe。配置、日志、pid 文件都放在 exe 同级目录。

## 使用

1. 双击 `HeadsetButtonMapper.exe`，托盘出现麦克风图标（绿点 = 监听中）。
2. 右键托盘图标：启动 / 停止 / 重启监听、按键映射设置、查看日志、打开工作目录、退出。
3. 设置窗口里点输入框，直接按想要的组合键（录制期间会自动吞掉按键，不会误触发 Win 键）；单按 `Esc` 取消。
4. 保存后会自动重启后台监听进程。
5. 固定到开始屏幕：Windows 11 的文件右键菜单里没有这个选项，开始菜单的**搜索结果右键也没有**
   （只有“固定到任务栏”，所有应用都这样）。请用
   **开始菜单 → 所有应用 → 右键「耳机线控按钮映射 (Headset Button Mapper)」→ 固定到“开始”屏幕**。
   先跑一下本仓库的安装脚本建快捷方式：

   ```powershell
   powershell -NoProfile -ExecutionPolicy Bypass -File install_shortcuts.ps1 -Exe "C:\path\HeadsetButtonMapper.exe"
   ```

   - 在 `%APPDATA%\...\Start Menu\Programs\` 和 `Startup\` 建快捷方式
   - 快捷方式名用双语「耳机线控按钮映射 (Headset Button Mapper)」：
     Windows 搜索按名称匹配，只用中文名时搜 `Headset` 只能命中 exe 文件结果（无法固定）
   - 默认写一个**普通 .lnk**（不带 `System.AppUserModel.ID`）。
     实测在这台机器上给 `.lnk` 硬打 AUMID 反而会让开始菜单搜索结果的右键只剩“固定到任务栏”、
     而且会让之前钉好的磁贴消失，所以 AUMID 改为可选（`-WithAumid`），不建议默认开
   - 脚本最后会重启 `StartMenuExperienceHost` 让开始菜单重新枚举应用

## 配置

`headset_mapper_config.json`：

```json
{
  "combo": "ctrl+win+shift",
  "double_combo": "enter",
  "double_window": 0.55
}
```

- `combo`：单点注入的键。支持 `<单个字母/数字>`、`space` `enter` `tab` `esc`、`f1`~`f12`、
  `` ` `` `-` `=`，以及修饰键 `ctrl` `lctrl` `rctrl` `lalt` `ralt` `lshift` `rshift` `lwin` `rwin`。
  组合键顺序不敏感，修饰键会自动补齐到按下顺序之前。
- `double_combo`：双击注入的键；`double_window` 双击判定窗口（秒），设为 `0` 关闭双击。
- 命令行参数优先于配置文件。

## 已知限制

- 依赖麦克风脉冲，因此**麦克风被静音或拔掉耳机时无法识别**。
- 只支持 Windows；采集走 winmm `waveIn`，注入走 `SendInput`。
- 耳麦/线控硬件差异较大，如果识别不到可以先用 `headset_button_probe.py` 看按钮是否被上报，
  再用 `--verbose` 调 `--pk-thr` / `--dx-thr` / `--onset-ratio` 等阈值。

## 许可

MIT License，见 `LICENSE`。
