"""Aperture CLI. Speech libraries load only when needed."""

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path
from urllib.parse import urlsplit

import listener
from feed import database
from launch import data_dir
from playback import automatic_playback, claim, play, stop
from speech import spoken_text, synthesize, write_wav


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
    if last.get("role") == "assistant" and not last.get("streaming") and last.get("runId") == run:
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


def main():
    parser = argparse.ArgumentParser(
        prog="aperture", description="Read T3 Code replies locally in GLaDOS's voice."
    )
    commands = parser.add_subparsers(dest="command", required=True)
    for name, help_text in [
        ("stop", "stop the current reply"),
        ("toggle", "switch automatic playback on or off"),
        ("status", "show automatic playback and listener status"),
        ("start", "start the background listener and visual toggle"),
        ("listen", "listen to local T3 messages in the foreground"),
        ("quit", "exit the listener until started again or next login"),
    ]:
        commands.add_parser(name, help=help_text)
    commands.add_parser(
        "off", aliases=["mute"], help="stop and silence automatic playback"
    )
    commands.add_parser("on", aliases=["unmute"], help="enable automatic playback")
    speak = commands.add_parser("speak", help="read Markdown from stdin")
    read = commands.add_parser("read", help="read the latest completed T3 reply")
    read.add_argument("thread", nargs="?", default=os.getenv("T3CODE_THREAD_ID"))
    for source in (read, speak):
        source.add_argument(
            "--output", type=Path, help="write a WAV instead of playing"
        )
    args = parser.parse_args()
    home = data_dir()
    if args.command == "read" and not args.thread:
        parser.error("Pass a T3 thread ID or link.")
    if args.command == "listen":
        listener.listen(home)
    elif args.command == "start":
        started = listener.start_background(home)
        print("Listener started" if started else "Listener already running")
    elif args.command == "quit":
        listener.shutdown(home)
    elif args.command == "stop":
        stop(home)
    elif args.command in ("toggle", "on", "off", "mute", "unmute", "status"):
        enabled = automatic_playback(home, args.command)
        print("Automatic playback on" if enabled else "Automatic playback off")
        if args.command == "status":
            status = home / "listener.status"
            if listener.running(home):
                state = status.read_text(encoding="utf-8") if status.is_file() else "Starting"
            else:
                state = "Stopped"
            print(f"Listener: {state}")
            print(f"Runtime: {home}")
            print(f"T3 data: {database()}")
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
