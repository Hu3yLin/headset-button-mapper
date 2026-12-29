# -*- coding: utf-8 -*-
"""Frozen-exe entry point: dispatches --role=tray|mapper|settings (default tray).

When packaged as a single exe the tray spawns copies of itself with a role flag,
because bundled .py files can no longer be launched with pythonw.
"""
import sys


def main():
    args = list(sys.argv[1:])
    role = "tray"
    if args and args[0].startswith("--role="):
        role = args[0].split("=", 1)[1].strip().lower()
        args = args[1:]
    sys.argv = [sys.argv[0]] + args

    if role == "mapper":
        import headset_button_mapper as mod
    elif role == "settings":
        import headset_mapper_settings as mod
    else:
        role = "tray"
        import headset_mapper_tray as mod
    mod.main()


if __name__ == "__main__":
    main()
