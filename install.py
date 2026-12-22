#!/usr/bin/env python3
"""Install the private Python runtime and the checksum-pinned English voice."""

import hashlib
import shutil
import subprocess
import tarfile
import tempfile
import urllib.request
from pathlib import Path

from plugins.aperture.launch import data_dir, interpreter
from plugins.aperture.speech import VOICE

DIGEST = "fa2b82a4984468081db8cebbaa7c0b1e008492ac2b4276d7f628d6141b6a2d1c"
URL = f"https://github.com/k2-fsa/sherpa-onnx/releases/download/tts-models/{VOICE}.tar.bz2"


def install_voice(home):
    marker = ".verified-" + DIGEST
    target = home / VOICE
    if (target / marker).is_file():
        return
    if target.exists():
        raise SystemExit(f"Unverified model at {target}. Move it aside and retry.")
    with tempfile.TemporaryDirectory(dir=home) as temp:
        archive = Path(temp) / "voice.tar.bz2"
        print("Downloading the English voice…", flush=True)
        with (
            urllib.request.urlopen(URL, timeout=60) as response,
            archive.open("wb") as file,
        ):
            shutil.copyfileobj(response, file)
        with archive.open("rb") as file:
            if hashlib.file_digest(file, "sha256").hexdigest() != DIGEST:
                raise SystemExit("Voice checksum mismatch. The download was discarded.")
        with tarfile.open(archive, "r:bz2") as bundle:
            bundle.extractall(temp, filter="data")
        (Path(temp) / VOICE / marker).touch()
        (Path(temp) / VOICE).rename(target)


def main():
    home = data_dir()
    home.mkdir(mode=0o700, parents=True, exist_ok=True)
    python = interpreter(home)
    if not python.is_file():
        subprocess.run(["uv", "venv", "--python", "3.12", home / "venv"], check=True)
    lock = Path(__file__).resolve().with_name("requirements.txt")
    subprocess.run(
        [
            "uv",
            "pip",
            "sync",
            "--require-hashes",
            "--only-binary",
            ":all:",
            "--python",
            python,
            lock,
        ],
        check=True,
    )
    install_voice(home)
    print(f"Speech runtime ready in {home}")


if __name__ == "__main__":
    main()
