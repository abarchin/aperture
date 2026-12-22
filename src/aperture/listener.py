"""A single per-user listener, woken by filesystem notifications."""

import os
import select
import signal
import sqlite3
import subprocess
import sys
import threading
import time
from contextlib import contextmanager
from pathlib import Path

from feed import Feed, database
from launch import windowless_interpreter
from playback import queue, stop

DETACHED_FLAGS = (
    (getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(subprocess, "DETACHED_PROCESS", 0))
    if os.name == "nt"
    else 0
)


@contextmanager
def lock(home):
    home.mkdir(parents=True, exist_ok=True)
    with (home / ".listener.lock").open("a+b") as handle:
        locked = False
        try:
            if os.name == "nt":
                import msvcrt

                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
                locked = True
            else:
                import fcntl

                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
                locked = True
        except OSError:
            yield False
            return
        try:
            yield True
        finally:
            if locked and os.name == "nt":
                import msvcrt

                try:
                    handle.seek(0)
                    msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
                except OSError:
                    pass


def running(home):
    with lock(home) as acquired:
        return not acquired


def shutdown(home):
    if running(home):
        stop(home)
        (home / ".quit").touch()
        for _ in range(100):
            time.sleep(0.1)
            if not running(home):
                return
        raise RuntimeError("The Aperture listener did not exit. Try again after login.")


def start_background(home, script=None):
    """Start the detached listener if one is not already running."""
    if running(home):
        return False
    (home / ".quit").unlink(missing_ok=True)
    python = windowless_interpreter(home)
    if not python.is_file():
        raise RuntimeError("Run the Aperture installer first.")
    target = Path(script) if script else Path(__file__).resolve()
    subprocess.Popen(
        [str(python), "-E", "-s", "-B", "-X", "utf8", str(target), str(home)],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=os.name != "nt",
        creationflags=DETACHED_FLAGS,
        close_fds=True,
    )
    for _ in range(50):
        time.sleep(0.1)
        if running(home):
            return True
    raise RuntimeError("The Aperture listener failed to start.")


def dispatch_actions(home, actions):
    """Apply the latest effective action so stale queued messages are skipped."""
    if not actions:
        return None
    last = actions[-1]
    if last is None:
        stop(home)
        return None
    if (home / "muted").exists():
        if any(item is None for item in actions):
            stop(home)
        return None
    return queue(home, last)


class _VnodeWatcher:
    """Watch open SQLite/WAL writes on macOS where FSEvents skips in-place pwrite."""

    def __init__(self, targets, changed):
        self.targets = [Path(t) for t in targets]
        self.changed = changed
        self.stop_event = threading.Event()
        self.kq = select.kqueue()
        self.guard = threading.Lock()
        self.watched = {}  # Path -> (fd, (st_dev, st_ino))
        self.sync()
        self.thread = threading.Thread(target=self._run, daemon=True)
        self.thread.start()

    def _close_path(self, target):
        entry = self.watched.pop(target, None)
        if entry:
            try:
                os.close(entry[0])
            except OSError:
                pass

    def sync(self):
        flags = select.KQ_EV_ADD | select.KQ_EV_CLEAR
        fflags = (
            select.KQ_NOTE_WRITE
            | select.KQ_NOTE_EXTEND
            | select.KQ_NOTE_DELETE
            | select.KQ_NOTE_RENAME
        )
        with self.guard:
            if self.stop_event.is_set():
                return
            for target in self.targets:
                try:
                    info = target.stat()
                    ident = (info.st_dev, info.st_ino)
                except OSError:
                    self._close_path(target)
                    continue
                current = self.watched.get(target)
                if current and current[1] == ident:
                    continue
                self._close_path(target)
                try:
                    fd = os.open(str(target), os.O_EVTONLY)
                except OSError:
                    continue
                try:
                    ev = select.kevent(
                        fd, filter=select.KQ_FILTER_VNODE, flags=flags, fflags=fflags
                    )
                    self.kq.control([ev], 0, 0)
                    self.watched[target] = (fd, ident)
                except OSError:
                    os.close(fd)

    def _run(self):
        while not self.stop_event.is_set():
            try:
                events = self.kq.control(None, 4, 0.25)
            except OSError:
                return
            if events:
                stale = any(
                    ev.fflags & (select.KQ_NOTE_DELETE | select.KQ_NOTE_RENAME)
                    for ev in events
                )
                self.changed.set()
                if stale:
                    self.sync()

    def close(self):
        self.stop_event.set()
        self.thread.join(timeout=2)
        with self.guard:
            for target in list(self.watched):
                self._close_path(target)
            try:
                self.kq.close()
            except OSError:
                pass


def listen(home, path=None, tray=True):
    from watchdog.events import FileSystemEventHandler
    from watchdog.observers import Observer

    home = Path(home).resolve()
    path = Path(path).resolve() if path else database()
    wal = path.with_name(path.name + "-wal")
    quit_file = home / ".quit"
    status = home / "listener.status"
    changed = threading.Event()
    exiting = threading.Event()

    def request_exit(signum, frame):
        exiting.set()
        changed.set()

    prev_handlers = {}
    if threading.current_thread() is threading.main_thread():
        for sig in (signal.SIGINT, getattr(signal, "SIGTERM", None)):
            if sig is not None:
                prev_handlers[sig] = signal.getsignal(sig)
                signal.signal(sig, request_exit)

    class Changes(FileSystemEventHandler):
        def on_any_event(self, event):
            if event.is_directory or event.event_type not in {"modified", "created", "moved", "deleted"}:
                return
            for name in (event.src_path, getattr(event, "dest_path", "")):
                if name and Path(name).name in {path.name, wal.name, "muted", ".quit"}:
                    changed.set()

    try:
        with lock(home) as acquired:
            if not acquired:
                return
            quit_file.unlink(missing_ok=True)
            observer = Observer()
            handler = Changes()
            observer.schedule(handler, str(home))
            observer.start()
            vnodes = (
                _VnodeWatcher((path, wal), changed)
                if hasattr(select, "kqueue") and hasattr(os, "O_EVTONLY")
                else None
            )
            watch = None
            identity = None
            feed = Feed()
            state = None
            control = None
            player = None
            try:
                if tray:
                    from controls import start_control

                    control = start_control(home)
                while not exiting.is_set() and not quit_file.exists():
                    changed.clear()
                    try:
                        if watch is None and path.parent.is_dir():
                            watch = observer.schedule(handler, str(path.parent))
                        info = path.stat()
                        if identity != (info.st_dev, info.st_ino):
                            identity = (info.st_dev, info.st_ino)
                            feed = Feed()
                        if vnodes:
                            vnodes.sync()
                        actions = feed.read(path)
                        launched = dispatch_actions(home, actions)
                        if launched is not None:
                            player = launched
                        note = "Listening"
                        if player and player.poll() is not None:
                            if player.returncode:
                                note = "Playback failed. Try the speak command to check the audio player."
                            player = None
                    except FileNotFoundError:
                        note = "Waiting for T3 Code"
                    except sqlite3.OperationalError as error:
                        note = "T3 database busy" if "locked" in str(error) else "Cannot read T3 schema"
                    except (sqlite3.Error, OSError):
                        note = "Cannot read T3 data or start playback"
                    if note != state:
                        status.write_text(note, encoding="utf-8")
                        state = note
                    if control:
                        control.refresh()
                    # Recover from missed notifications and late directory creation.
                    if (
                        changed.wait(30 if note == "Listening" else 2)
                        and not exiting.is_set()
                        and not quit_file.exists()
                    ):
                        time.sleep(0.06)
            finally:
                if vnodes:
                    vnodes.close()
                observer.stop()
                observer.join()
                if control:
                    control.close()
                quit_file.unlink(missing_ok=True)
                status.unlink(missing_ok=True)
    finally:
        for sig, prev in prev_handlers.items():
            signal.signal(sig, prev)


if __name__ == "__main__":
    from launch import data_dir

    if len(sys.argv) > 1:
        os.environ["APERTURE_HOME"] = sys.argv[1]
    listen(data_dir(), Path(sys.argv[2]) if len(sys.argv) > 2 else None)
