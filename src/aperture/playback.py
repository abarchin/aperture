"""At most one active reply. Only the worker that owns a player can kill it."""

import os
import shutil
import subprocess
import sys
import tempfile
import time
import uuid
from pathlib import Path

from speech import spoken_text, synthesize, write_wav

NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0


def _retry_win(fn):
    """Retry brief file-sharing races on Windows NTFS."""
    for attempt in range(5):
        try:
            return fn()
        except PermissionError:
            if os.name != "nt" or attempt == 4:
                raise
            time.sleep(0.015)


def claim(home: Path) -> str:
    token = uuid.uuid4().hex
    temp = home / token
    temp.write_text(token, encoding="ascii")
    try:
        _retry_win(lambda: temp.replace(home / "active"))
    except Exception:
        temp.unlink(missing_ok=True)
        raise
    return token


def current(home: Path, token: str) -> bool:
    try:
        return _retry_win(lambda: (home / "active").read_text(encoding="ascii")) == token
    except FileNotFoundError:
        return False


def stop(home: Path):
    _retry_win(lambda: (home / "active").unlink(missing_ok=True))


def automatic_playback(home, command):
    """Update the shared mute flag. Switching off also cancels current audio."""
    muted = home / "muted"
    if command == "toggle":
        command = "on" if muted.exists() else "off"
    if command in ("off", "mute"):
        _retry_win(muted.touch)
        stop(home)
    elif command in ("on", "unmute"):
        _retry_win(lambda: muted.unlink(missing_ok=True))
    return not muted.exists()


def player_command(path: Path):
    if sys.platform == "darwin":
        return ["/usr/bin/afplay", str(path)]
    if sys.platform == "win32":
        code = (
            "import sys,winsound; winsound.PlaySound(sys.argv[1],winsound.SND_FILENAME)"
        )
        return [sys.executable, "-I", "-c", code, str(path)]
    for name in ("pw-play", "paplay", "aplay"):
        player = shutil.which(name)
        if player:
            return [player, str(path)]
    raise RuntimeError("Install pw-play, paplay or aplay, or use --output instead.")


def play(home, token, markdown, voice=None):
    if not current(home, token):
        return
    text = spoken_text(markdown)
    if not text:
        return
    with tempfile.TemporaryDirectory(prefix="audio-", dir=home) as tmp:
        path = Path(tmp) / "chunk.wav"
        for part in synthesize(home, text, voice=voice):
            if not current(home, token):
                break
            write_wav(path, iter([part]))
            proc = subprocess.Popen(
                player_command(path),
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=NO_WINDOW,
            )
            try:
                while current(home, token):
                    try:
                        if proc.wait(timeout=0.075):
                            raise RuntimeError("The audio player failed.")
                        break
                    except subprocess.TimeoutExpired:
                        pass
            finally:
                if proc.poll() is None:
                    proc.kill()
                proc.wait()
            if not current(home, token):
                break


def queue(home, markdown):
    """Pass the message over a pipe, never in the command line or a text file."""
    token = claim(home)
    child = subprocess.Popen(
        [sys.executable, "-E", "-s", "-B", "-X", "utf8", __file__, token],
        stdin=subprocess.PIPE,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=os.name != "nt",
        creationflags=NO_WINDOW,
    )
    with child.stdin:
        child.stdin.write(markdown.encode("utf-8"))
    return child


if __name__ == "__main__":
    from launch import data_dir

    play(data_dir(), sys.argv[1], sys.stdin.buffer.read().decode("utf-8"))
