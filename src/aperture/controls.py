"""Menu bar on macOS, notification area on Windows and Linux."""

import math
import os
import shutil
import subprocess
import sys
from pathlib import Path

from playback import automatic_playback, stop
from voices import VOICES, active_voice, set_voice, voice_installed


def shutter(enabled, size=64):
    from PIL import Image, ImageDraw

    image = Image.new("RGBA", (520, 520))
    draw = ImageDraw.Draw(image)
    color = "#ffffff" if enabled else "#9299a1"
    for index in range(8):
        angle = math.pi * index / 4

        def point(x, y, a=angle):
            return (
                260 + x * math.cos(a) - y * math.sin(a),
                260 + x * math.sin(a) + y * math.cos(a),
            )

        blade = [point(16, -153)]
        for step in range(17):
            t = step / 16
            u = 1 - t
            blade.append(
                point(
                    -101 * u**3 - 3 * 158 * u * u * t - 3 * 206 * u * t * t - 232 * t**3,
                    -234 * u**3 - 3 * 210 * u * u * t - 3 * 165 * u * t * t - 107 * t**3,
                )
            )
        draw.polygon(blade, color)
    if not enabled:
        draw.line((55, 55, 465, 465), fill="#e24a38", width=48)
    return image.resize((size, size), Image.Resampling.LANCZOS)


class Tray:
    def __init__(self, home):
        import pystray

        self.home = home
        self.enabled = None
        self.voice = None
        voice_items = [
            pystray.MenuItem(
                spec["description"],
                self._select_voice(name),
                radio=True,
                checked=self._is_voice_active(name),
                enabled=self._is_voice_installed(name),
            )
            for name, spec in VOICES.items()
        ]
        self.icon = pystray.Icon(
            "Aperture",
            menu=pystray.Menu(
                pystray.MenuItem(
                    "Automatic playback",
                    self.toggle,
                    default=True,
                    checked=lambda item: self.enabled,
                ),
                pystray.MenuItem("Voice", pystray.Menu(*voice_items)),
                pystray.MenuItem("Stop speaking", lambda icon=None, item=None: stop(home)),
            ),
        )
        self.refresh()
        self.icon.run_detached()

    def _select_voice(self, name):
        def handler(icon=None, item=None):
            set_voice(self.home, name)
            stop(self.home)
            self.refresh()

        return handler

    def _is_voice_active(self, name):
        return lambda item: self.voice == name

    def _is_voice_installed(self, name):
        return lambda item: voice_installed(self.home, name)

    def toggle(self, icon=None, item=None):
        automatic_playback(self.home, "toggle")
        self.refresh()

    def refresh(self):
        enabled = not (self.home / "muted").exists()
        voice = active_voice(self.home)
        if self.enabled != enabled or self.voice != voice:
            self.enabled = enabled
            self.voice = voice
            self.icon.icon = shutter(enabled)
            self.icon.title = f"Aperture is on ({voice})" if enabled else "Aperture is off"
            self.icon.update_menu()

    def close(self):
        self.icon.stop()


class Menu:
    def __init__(self, home):
        binary = home / "ApertureMenu"
        if not binary.is_file():
            raise FileNotFoundError(binary)
        self.process = subprocess.Popen(
            [str(binary), str(home)],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )

    def refresh(self):
        self.process.poll()

    def close(self):
        if self.process.poll() is None:
            self.process.terminate()
            try:
                self.process.wait(timeout=3)
            except subprocess.TimeoutExpired:
                self.process.kill()
                self.process.wait()


class LinuxTray:
    """Native StatusNotifierItem tray via system Python (PyQt6 / AppIndicator3)."""

    def __init__(self, home):
        helper = Path(__file__).with_name("linux_tray.py").resolve()
        if not helper.is_file():
            raise FileNotFoundError(helper)
        system_python = self._find_system_python()
        if not system_python:
            raise RuntimeError("No system Python with PyQt6 or AppIndicator3 found.")
        home = Path(home)
        shutter(True, size=128).save(home / "tray-on.png")
        shutter(False, size=128).save(home / "tray-off.png")
        self.process = subprocess.Popen(
            [system_python, str(helper), str(home), str(os.getpid())],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )

    @staticmethod
    def _find_system_python() -> str | None:
        candidates = []
        for path in ("/usr/bin/python3", shutil.which("python3")):
            if path and Path(path).is_file() and path not in candidates:
                candidates.append(path)
        probe = (
            "import importlib.util, sys\n"
            "ok = importlib.util.find_spec('PyQt6') is not None\n"
            "if not ok and importlib.util.find_spec('gi') is not None:\n"
            "    import gi\n"
            "    for ns in ('AyatanaAppIndicator3', 'AppIndicator3'):\n"
            "        try:\n"
            "            gi.require_version(ns, '0.1')\n"
            "            ok = True\n"
            "            break\n"
            "        except ValueError:\n"
            "            pass\n"
            "sys.exit(0 if ok else 1)\n"
        )
        for py in candidates:
            result = subprocess.run(
                [py, "-c", probe],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=5,
                check=False,
            )
            if result.returncode == 0:
                return py
        return None

    def refresh(self):
        self.process.poll()

    def close(self):
        if self.process.poll() is None:
            self.process.terminate()
            try:
                self.process.wait(timeout=3)
            except subprocess.TimeoutExpired:
                self.process.kill()
                self.process.wait()


def start_control(home):
    try:
        if sys.platform == "darwin":
            return Menu(home)
        if sys.platform.startswith("linux") and (
            os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")
        ):
            try:
                return LinuxTray(home)
            except Exception:  # noqa: BLE001
                return Tray(home)
        if os.name == "nt":
            return Tray(home)
    except Exception:  # noqa: BLE001
        # Headless sessions and desktops without a tray still support the CLI.
        return None
    return None
