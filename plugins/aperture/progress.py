"""Read only new, completed assistant commentary from a single Codex turn."""

import json
import os
import select
import subprocess
import sys
import time
from contextlib import closing
from pathlib import Path

from launch import data_dir
from playback import queue


def start(event):
    path = event.get("transcript_path")
    turn = event.get("turn_id")
    if not path or not turn or event.get("agent_id"):
        return
    path = Path(path)
    if not path.is_file():
        return
    # Capture the end before returning control to Codex. Never replay history.
    return subprocess.Popen(
        [
            sys.executable,
            "-E",
            "-s",
            "-B",
            __file__,
            str(path),
            str(path.stat().st_size),
            turn,
        ],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=os.name != "nt",
        creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
    )


def updates(stream):
    """Yield lines as they arrive. A partial write stays pending until the next event."""
    if hasattr(select, "kqueue"):
        with closing(select.kqueue()) as events:
            watch = select.kevent(
                stream.fileno(),
                filter=select.KQ_FILTER_VNODE,
                flags=select.KQ_EV_ADD | select.KQ_EV_CLEAR,
                fflags=select.KQ_NOTE_WRITE
                | select.KQ_NOTE_RENAME
                | select.KQ_NOTE_DELETE,
            )
            events.control([watch], 0, 0)
            while True:
                yield from read_new(stream)
                changes = events.control(None, 1, 1800)
                if not changes or changes[0].fflags & (
                    select.KQ_NOTE_DELETE | select.KQ_NOTE_RENAME
                ):
                    return
    else:
        # Only the local file is checked on systems without kqueue.
        last_write = time.monotonic()
        while time.monotonic() - last_write < 1800:
            for line in read_new(stream):
                last_write = time.monotonic()
                yield line
            time.sleep(0.35)


def read_new(stream):
    while True:
        pos = stream.tell()
        line = stream.readline()
        if not line.endswith(b"\n"):
            stream.seek(pos)
            return
        if any(
            tag in line
            for tag in (
                b'"message"',
                b'"task_started"',
                b'"task_complete"',
                b'"turn_aborted"',
            )
        ):
            yield line


def commentary(lines, turn):
    seen = set()
    for line in lines:
        try:
            record = json.loads(line)
        except ValueError:
            continue
        if not isinstance(record, dict) or not isinstance(record.get("payload"), dict):
            continue
        item = record["payload"]
        kind = item.get("type")
        if record.get("type") == "event_msg":
            if kind in ("task_complete", "turn_aborted"):
                return
            if kind == "task_started" and item.get("turn_id") != turn:
                return
        if (
            record.get("type") != "response_item"
            or kind != "message"
            or item.get("role") != "assistant"
        ):
            continue
        if item.get("phase") == "final_answer":
            return  # The Stop hook handles the final answer exactly once.
        if item.get("phase") != "commentary" or item.get("status") != "completed":
            continue
        key = item.get("id")
        if key and key in seen:
            continue
        if key:
            seen.add(key)
        text = " ".join(
            part["text"]
            for part in item.get("content", [])
            if isinstance(part, dict)
            and part.get("type") == "output_text"
            and isinstance(part.get("text"), str)
        ).strip()
        if text:
            yield text


def follow(home, path, offset, turn):
    with open(path, "rb") as stream:
        stream.seek(offset)
        for text in commentary(updates(stream), turn):
            if not (home / "muted").exists():
                queue(home, text)


if __name__ == "__main__":
    follow(data_dir(), sys.argv[1], int(sys.argv[2]), sys.argv[3])
