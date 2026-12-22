"""Native Linux StatusNotifierItem tray helper (PyQt6 / AyatanaAppIndicator3).

Launched by controls.py using system Python so Wayland / KDE Plasma / GNOME
desktops get crisp transparent icons, left-click toggling, and native menus
instead of pystray's legacy X11 XEmbed fallback.
"""

import os
import signal
import sys
from pathlib import Path

from playback import automatic_playback, stop
from voices import VOICES, active_voice, set_voice, voice_installed


def _parent_alive(ppid: int) -> bool:
    if ppid <= 1:
        return False
    if os.getppid() != ppid:
        return False
    try:
        os.kill(ppid, 0)
        return True
    except OSError:
        return False


def _run_qt(home: Path, ppid: int) -> int:
    from PyQt6 import QtCore, QtGui, QtWidgets

    app = QtWidgets.QApplication([sys.argv[0]])
    app.setQuitOnLastWindowClosed(False)
    app.setApplicationName("Aperture")

    if not QtWidgets.QSystemTrayIcon.isSystemTrayAvailable():
        return 2

    icon_on = QtGui.QIcon(str(home / "tray-on.png"))
    icon_off = QtGui.QIcon(str(home / "tray-off.png"))

    tray = QtWidgets.QSystemTrayIcon(icon_on, app)
    menu = QtWidgets.QMenu()

    toggle_action = menu.addAction("Automatic playback")
    toggle_action.setCheckable(True)

    voice_menu = menu.addMenu("Voice")
    voice_group = QtGui.QActionGroup(voice_menu)
    voice_group.setExclusive(True)
    voice_actions = {}

    def select_voice(name: str):
        def _handler():
            if voice_installed(home, name):
                set_voice(home, name)
                stop(home)
                refresh()

        return _handler

    for name, spec in VOICES.items():
        action = voice_menu.addAction(spec["description"])
        action.setCheckable(True)
        voice_group.addAction(action)
        action.triggered.connect(select_voice(name))
        voice_actions[name] = action

    menu.addSeparator()
    stop_action = menu.addAction("Stop speaking")
    stop_action.triggered.connect(lambda: stop(home))

    tray.setContextMenu(menu)

    state = {"enabled": None, "voice": None, "installed": {}}

    def refresh():
        if not _parent_alive(ppid):
            app.quit()
            return
        enabled = not (home / "muted").exists()
        voice = active_voice(home)
        installed = {name: voice_installed(home, name) for name in VOICES}
        if (
            state["enabled"] != enabled
            or state["voice"] != voice
            or state["installed"] != installed
        ):
            state["enabled"] = enabled
            state["voice"] = voice
            state["installed"] = installed
            tray.setIcon(icon_on if enabled else icon_off)
            tray.setToolTip(
                f"Aperture is on ({voice}) — Click to mute"
                if enabled
                else "Aperture is off — Click to unmute"
            )
            toggle_action.blockSignals(True)
            toggle_action.setChecked(enabled)
            toggle_action.blockSignals(False)
            for name, action in voice_actions.items():
                action.setEnabled(installed[name])
                action.blockSignals(True)
                action.setChecked(name == voice)
                action.blockSignals(False)

    def on_toggle():
        automatic_playback(home, "toggle")
        refresh()

    def on_activated(reason):
        if reason in (
            QtWidgets.QSystemTrayIcon.ActivationReason.Trigger,
            QtWidgets.QSystemTrayIcon.ActivationReason.DoubleClick,
        ):
            on_toggle()
        elif reason == QtWidgets.QSystemTrayIcon.ActivationReason.MiddleClick:
            stop(home)

    toggle_action.triggered.connect(on_toggle)
    tray.activated.connect(on_activated)

    def handle_signal(signum, frame):
        app.quit()

    signal.signal(signal.SIGTERM, handle_signal)
    signal.signal(signal.SIGINT, handle_signal)

    timer = QtCore.QTimer()
    timer.timeout.connect(refresh)
    timer.start(400)

    refresh()
    tray.show()
    return app.exec()


def _run_appindicator(home: Path, ppid: int) -> int:
    import gi

    try:
        gi.require_version("AyatanaAppIndicator3", "0.1")
        from gi.repository import AyatanaAppIndicator3 as AppIndicator
    except (ValueError, ImportError):
        gi.require_version("AppIndicator3", "0.1")
        from gi.repository import AppIndicator3 as AppIndicator

    gi.require_version("Gtk", "3.0")
    from gi.repository import GLib, Gtk

    indicator = AppIndicator.Indicator.new(
        "aperture-speech",
        str(home / "tray-on.png"),
        AppIndicator.IndicatorCategory.APPLICATION_STATUS,
    )
    indicator.set_status(AppIndicator.IndicatorStatus.ACTIVE)

    menu = Gtk.Menu()
    toggle_item = Gtk.CheckMenuItem(label="Automatic playback")
    menu.append(toggle_item)

    voice_root = Gtk.MenuItem(label="Voice")
    voice_submenu = Gtk.Menu()
    voice_items = {}
    group = None

    updating = {"flag": False}

    def refresh():
        if not _parent_alive(ppid):
            Gtk.main_quit()
            return False
        enabled = not (home / "muted").exists()
        voice = active_voice(home)
        updating["flag"] = True
        try:
            indicator.set_icon_full(
                str(home / ("tray-on.png" if enabled else "tray-off.png")),
                f"Aperture is on ({voice})" if enabled else "Aperture is off",
            )
            toggle_item.set_active(enabled)
            for name, item in voice_items.items():
                item.set_sensitive(voice_installed(home, name))
                item.set_active(name == voice)
        finally:
            updating["flag"] = False
        return True

    def on_toggle(item):
        if updating["flag"]:
            return
        automatic_playback(home, "toggle")
        refresh()

    def on_voice(name):
        def _handler(item):
            if updating["flag"] or not item.get_active():
                return
            if voice_installed(home, name):
                set_voice(home, name)
                stop(home)
                refresh()

        return _handler

    for name, spec in VOICES.items():
        item = Gtk.RadioMenuItem.new_with_label_from_widget(group, spec["description"])
        if group is None:
            group = item
        item.connect("toggled", on_voice(name))
        voice_submenu.append(item)
        voice_items[name] = item

    voice_root.set_submenu(voice_submenu)
    menu.append(voice_root)

    stop_item = Gtk.MenuItem(label="Stop speaking")
    stop_item.connect("activate", lambda *_: stop(home))
    menu.append(stop_item)

    toggle_item.connect("toggled", on_toggle)
    menu.show_all()
    indicator.set_menu(menu)

    GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, signal.SIGTERM, Gtk.main_quit)
    GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, signal.SIGINT, Gtk.main_quit)
    GLib.timeout_add(400, refresh)
    refresh()
    Gtk.main()
    return 0


def main() -> int:
    if len(sys.argv) < 2:
        return 1
    home = Path(sys.argv[1]).resolve()
    ppid = int(sys.argv[2]) if len(sys.argv) > 2 else os.getppid()
    for runner in (_run_qt, _run_appindicator):
        try:
            return runner(home, ppid)
        except ImportError:
            continue
    return 3


if __name__ == "__main__":
    raise SystemExit(main())
