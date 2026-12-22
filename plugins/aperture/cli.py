"""CLI and Codex hook dispatcher. Keep hook startup free of model imports."""

import argparse
import json
import os
import subprocess
import sys
import time
from pathlib import Path
from urllib.parse import urlsplit

from launch import data_dir
from playback import claim, play, queue, stop
from speech import spoken_text, synthesize, write_wav


def on_event(home, event):
    if not isinstance(event, dict) or not os.environ.get("T3CODE_THREAD_ID"):
        return
    name = event.get("hook_event_name")
    if name in ("UserPromptSubmit", "Interrupt"):
        stop(home)
    elif name == "Stop" and not (home / "muted").exists():
        message = event.get("last_assistant_message")
        if isinstance(message, str) and message.strip():
            queue(home, message)


def latest_reply(snapshot):
    thread = snapshot["thread"]
    run = thread.get("latestRunId")
    if (
        snapshot.get("error")
        or not run
        or thread.get("activeRunId")
        or thread["status"] != "completed"
    ):
        return None
    messages = snapshot.get("messages", [])
    if not messages:
        return None
    last = messages[-1]
    if last.get("role") == "assistant" and last.get("runId") == run:
        return last.get("text")
    return None


def snapshot(thread):
    thread = urlsplit(thread).path.rstrip("/").split("/")[-1]
    if not thread or thread.startswith("-"):
        raise ValueError("Expected a T3 thread ID or link.")
    result = subprocess.run(
        ["t3", "thread", "show", thread, "--messages", "1", "--json"],
        capture_output=True,
        check=True,
        timeout=15,
    )
    return json.loads(result.stdout)


def watch(home, thread):
    """Offer automatic reading even when the host does not surface Codex hooks."""
    first = snapshot(thread)["thread"]
    seen = first.get("latestRunId") if first["status"] == "completed" else None
    previous = first.get("latestRunId")
    print("Waiting for new replies. Press Ctrl-C to stop.", flush=True)
    try:
        while True:
            time.sleep(2)
            result = snapshot(thread)
            run = result["thread"].get("latestRunId")
            if run != previous:
                stop(home)
                previous = run
            message = latest_reply(result)
            if message and run != seen:
                seen = run
                if not (home / "muted").exists():
                    queue(home, message)
    except KeyboardInterrupt:
        stop(home)


def main():
    parser = argparse.ArgumentParser(
        prog="aperture", description="Read T3 replies locally."
    )
    commands = parser.add_subparsers(dest="command", required=True)
    for name, help_text in [
        ("stop", "stop the current reply"),
        ("mute", "stop and silence automatic reading"),
        ("unmute", "resume automatic reading"),
        ("status", "show automatic playback settings"),
        ("hook", "handle Codex event JSON on stdin"),
    ]:
        commands.add_parser(name, help=help_text)
    speak = commands.add_parser("speak", help="read Markdown from stdin")
    read = commands.add_parser("read", help="read the latest completed T3 reply")
    follow = commands.add_parser("watch", help="read new replies in one T3 thread")
    for source in (read, follow):
        source.add_argument("thread", nargs="?", default=os.getenv("T3CODE_THREAD_ID"))
    for source in (read, speak):
        source.add_argument(
            "--output", type=Path, help="write a WAV instead of playing"
        )
    args = parser.parse_args()
    home = data_dir()
    muted = home / "muted"
    if args.command in ("watch", "read") and not args.thread:
        parser.error("Pass a T3 thread ID or link.")
    if args.command == "watch":
        watch(home, args.thread)
    elif args.command == "hook":
        try:
            on_event(home, json.load(sys.stdin))
        except (ValueError, OSError):
            # A speech failure must not block a prompt or ask Codex to continue.
            print(json.dumps({"systemMessage": "Aperture could not start playback."}))
        else:
            print("{}")
    elif args.command == "stop":
        stop(home)
    elif args.command in ("mute", "unmute", "status"):
        if args.command == "mute":
            muted.touch()
            stop(home)
        if args.command == "unmute":
            muted.unlink(missing_ok=True)
        print(
            "Automatic reading is muted."
            if muted.exists()
            else "Automatic reading is unmuted."
        )
        print(f"Runtime: {home}")
    else:
        if args.command == "read":
            markdown = latest_reply(snapshot(args.thread))
            if not markdown:
                parser.error("No completed reply in the latest turn.")
        else:
            markdown = sys.stdin.read()
        if args.output:
            text = spoken_text(markdown)
            if not text:
                parser.error("No speakable text.")
            write_wav(args.output, synthesize(home, text))
        else:
            play(home, claim(home), markdown)


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as error:
        sys.exit(f"Aperture: {error}")
