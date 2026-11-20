"""Where CORE keeps its files.

On Windows this is %APPDATA%\\CORE (for example C:\\Users\\you\\AppData\\Roaming\\CORE).
Set the CORE_HOME environment variable to use a different folder.
"""
import os
from pathlib import Path


def data_dir() -> Path:
    override = os.environ.get("CORE_HOME")
    if override:
        path = Path(override)
    elif os.name == "nt" and os.environ.get("APPDATA"):
        path = Path(os.environ["APPDATA"]) / "CORE"
    else:
        path = Path.home() / ".core"
    path.mkdir(parents=True, exist_ok=True)
    return path


def credentials_path() -> Path:
    return data_dir() / "credentials.json"


def token_path() -> Path:
    return data_dir() / "token.json"


def db_path() -> Path:
    return data_dir() / "core.db"


def gtfs_path() -> Path:
    return data_dir() / "busit.db"
