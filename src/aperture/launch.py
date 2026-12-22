"""Find the private runtime from either a checkout or an installed copy."""

import os
import subprocess
import sys
from pathlib import Path


def data_dir():
    if os.environ.get("APERTURE_HOME"):
        return Path(os.environ["APERTURE_HOME"]).expanduser().resolve()
    if sys.platform == "darwin":
        return Path.home() / "Library/Application Support/Aperture"
    if sys.platform == "win32":
        base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData/Local")
        return Path(base) / "Aperture"
    return (
        Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share")
        / "aperture"
    )


def interpreter(home):
    return home / "venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")


def windowless_interpreter(home):
    if os.name == "nt":
        pythonw = home / "venv" / "Scripts" / "pythonw.exe"
        if pythonw.is_file():
            return pythonw
    return interpreter(home)


def launch():
    home = data_dir()
    python = str(interpreter(home))
    if not Path(python).is_file():
        sys.exit("Run the Aperture installer first: uv run --no-project --python 3.12 install.py")
    cli = str(Path(__file__).with_name("cli.py").resolve())
    args = [python, "-E", "-s", "-B", "-X", "utf8", cli, *sys.argv[1:]]
    if os.name == "nt":
        sys.exit(subprocess.call(args))
    os.execv(python, args)


if __name__ == "__main__":
    launch()
