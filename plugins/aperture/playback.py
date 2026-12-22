"""At most one active reply. Only the worker that owns a player can kill it."""

import os
import shutil
import subprocess
import sys
import tempfile
import uuid
from pathlib import Path

from speech import spoken_text, synthesize, write_wav


def claim(home: Path) -> str:
    token = uuid.uuid4().hex
    temp = home / token
    temp.write_text(token, encoding="ascii")
    temp.replace(home / "active")
    return token


def current(home: Path, token: str) -> bool:
    try:
        return (home / "active").read_text(encoding="ascii") == token
    except FileNotFoundError:
        return False


def stop(home: Path):
    (home / "active").unlink(missing_ok=True)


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


def play(home, token, markdown):
    if not current(home, token):
        return
    text = spoken_text(markdown)
    if not text:
        return
    with tempfile.TemporaryDirectory(prefix="audio-", dir=home) as tmp:
        path = Path(tmp) / "chunk.wav"
        for part in synthesize(home, text):
            if not current(home, token):
                break
            write_wav(path, iter([part]))
            proc = subprocess.Popen(player_command(path))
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
        creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
    )
    with child.stdin:
        child.stdin.write(markdown.encode("utf-8"))
    return child


if __name__ == "__main__":
    from launch import data_dir

    play(data_dir(), sys.argv[1], sys.stdin.buffer.read().decode("utf-8"))
