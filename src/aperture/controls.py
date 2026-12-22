"""Menu bar on macOS, notification area on Windows and Linux."""

import math
import os
import subprocess
import sys

from playback import automatic_playback, stop


def shutter(enabled):
    from PIL import Image, ImageDraw

    image = Image.new("RGBA", (520, 520))
    draw = ImageDraw.Draw(image)
    color = "#19bfff" if enabled else "#9299a1"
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
    return image.resize((64, 64), Image.Resampling.LANCZOS)


class Tray:
    def __init__(self, home):
        import pystray

        self.home = home
        self.enabled = None
        self.icon = pystray.Icon(
            "Aperture",
            menu=pystray.Menu(
                pystray.MenuItem(
                    "Automatic playback",
                    self.toggle,
                    default=True,
                    checked=lambda item: self.enabled,
                ),
                pystray.MenuItem("Stop speaking", lambda icon=None, item=None: stop(home)),
            ),
        )
        self.refresh()
        self.icon.run_detached()

    def toggle(self, icon=None, item=None):
        automatic_playback(self.home, "toggle")
        self.refresh()

    def refresh(self):
        enabled = not (self.home / "muted").exists()
        if self.enabled != enabled:
            self.enabled = enabled
            self.icon.icon = shutter(enabled)
            self.icon.title = "Aperture is on" if enabled else "Aperture is off"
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


def start_control(home):
    try:
        if sys.platform == "darwin":
            return Menu(home)
        if os.name == "nt" or os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY"):
            return Tray(home)
    except Exception:  # noqa: BLE001
        # Headless sessions and desktops without a tray still support the CLI.
        return None
    return None
