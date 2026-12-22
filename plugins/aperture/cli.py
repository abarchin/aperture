"""CLI and Codex hook dispatcher. Keep hook startup free of model imports."""

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path
from urllib.parse import urlsplit

import progress
from launch import data_dir, in_t3
from playback import claim, play, queue, stop
from speech import spoken_text, synthesize, write_wav


def on_event(home, event):
    if not isinstance(event, dict) or not in_t3():
        return
    name = event.get("hook_event_name")
    if name in ("UserPromptSubmit", "Interrupt"):
        stop(home)
        if name == "UserPromptSubmit":
            progress.start(event)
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


def automatic_playback(home, command):
    """Update the shared mute flag. Switching off also cancels current audio."""
    muted = home / "muted"
    if command == "toggle":
        command = "on" if muted.exists() else "off"
    if command in ("off", "mute"):
        muted.touch()
        stop(home)
    elif command in ("on", "unmute"):
        muted.unlink(missing_ok=True)
    return not muted.exists()


def main():
    parser = argparse.ArgumentParser(
        prog="aperture", description="Read T3 replies locally."
    )
    commands = parser.add_subparsers(dest="command", required=True)
    for name, help_text in [
        ("stop", "stop the current reply"),
        ("toggle", "switch automatic playback on or off"),
        ("status", "show automatic playback settings"),
        ("hook", "handle Codex event JSON on stdin"),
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
    if args.command == "hook":
        try:
            on_event(home, json.load(sys.stdin))
        except (ValueError, OSError):
            # A speech failure must not block a prompt or ask Codex to continue.
            print(json.dumps({"systemMessage": "Aperture could not start playback."}))
        else:
            print("{}")
    elif args.command == "stop":
        stop(home)
    elif args.command in ("toggle", "on", "off", "mute", "unmute", "status"):
        enabled = automatic_playback(home, args.command)
        print("Automatic playback on" if enabled else "Automatic playback off")
        if args.command == "status":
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
