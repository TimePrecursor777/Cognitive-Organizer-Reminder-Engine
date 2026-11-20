"""Start CORE automatically when you sign in to Windows.

This puts one small file (CORE.vbs) in your Startup folder. The file launches the
tray app with no console window. Remove it any time with `python -m core autostart off`.
"""
import os
import sys
from pathlib import Path

FILE_NAME = "CORE.vbs"


def startup_dir() -> Path:
    appdata = os.environ.get("APPDATA")
    if not appdata:
        raise RuntimeError("Start-with-Windows only works on Windows (no APPDATA folder found).")
    return Path(appdata) / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Startup"


def script_path() -> Path:
    return startup_dir() / FILE_NAME


def _q(text: str) -> str:
    return text.replace('"', '""')


def build_script(pythonw: Path | str, workdir: Path | str) -> str:
    return (
        'Set sh = CreateObject("WScript.Shell")\n'
        f'sh.CurrentDirectory = "{_q(str(workdir))}"\n'
        f'sh.Run """{_q(str(pythonw))}"" -m core tray", 0, False\n'
    )


def _pythonw() -> Path:
    exe = Path(sys.executable)
    candidate = exe.with_name("pythonw.exe")
    return candidate if candidate.exists() else exe


def enable() -> Path:
    workdir = Path(__file__).resolve().parent.parent  # the `desktop` folder
    path = script_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(build_script(_pythonw(), workdir), encoding="utf-8")
    return path


def disable() -> bool:
    path = script_path()
    if path.exists():
        path.unlink()
        return True
    return False


def is_enabled() -> bool:
    return script_path().exists()
