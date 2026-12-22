"""Find the private runtime from either a checkout or an installed plugin."""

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
        return Path(os.environ["LOCALAPPDATA"]) / "Aperture"
    return (
        Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share")
        / "aperture"
    )


def interpreter(home):
    return home / "venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")


def in_t3():
    # T3 can assign the ID only to shell tools. Its Codex host runs the hooks.
    return bool(os.environ.get("T3CODE_THREAD_ID")) or (
        os.environ.get("CODEX_INTERNAL_ORIGINATOR_OVERRIDE") == "T3 Code"
        and bool(os.environ.get("T3CODE_CLI_PATH"))
    )


def start_menu(home):
    """Start one optional menu bar control for the lifetime of the T3 desktop host."""
    binary = home / "ApertureMenu"
    if sys.platform != "darwin" or not binary.is_file():
        return
    import fcntl

    try:
        # The child inherits this lock and releases it on exit. Never wait on it.
        with (home / ".menu.lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            subprocess.Popen(
                [str(binary), str(home)],
                pass_fds=(lock.fileno(),),
                start_new_session=True,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
    except OSError:
        # An existing control or a failed UI launch must never block speech.
        pass


def launch():
    home = data_dir()
    hook = sys.argv[1:] == ["hook"]
    if hook:
        if not in_t3():
            return
        start_menu(home)
    python = str(interpreter(home))
    if not Path(python).is_file():
        if hook:
            return
        sys.exit("Run uv run --no-project --python 3.12 install.py first.")
    cli = str(Path(__file__).with_name("cli.py").resolve())
    args = [python, "-E", "-s", "-B", "-X", "utf8", cli, *sys.argv[1:]]
    if os.name == "nt":
        sys.exit(subprocess.call(args))
    os.execv(python, args)


if __name__ == "__main__":
    launch()
