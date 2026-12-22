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
from voices import VOICES, active_voice, set_voice, voice_installed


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
        prog="aperture", description="Read T3 Code replies locally in character voices."
    )
    commands = parser.add_subparsers(dest="command", required=True)
    for name, help_text in [
        ("stop", "stop the current reply"),
        ("toggle", "switch automatic playback on or off"),
        ("status", "show automatic playback, voice, and listener status"),
        ("start", "start the background listener and visual toggle"),
        ("listen", "listen to local T3 messages in the foreground"),
        ("quit", "exit the listener until started again or next login"),
    ]:
        commands.add_parser(name, help=help_text)
    commands.add_parser(
        "off", aliases=["mute"], help="stop and silence automatic playback"
    )
    commands.add_parser("on", aliases=["unmute"], help="enable automatic playback")
    voice = commands.add_parser("voice", help="list or switch the active voice")
    voice.add_argument("name", nargs="?", choices=sorted(VOICES), help="voice to activate")
    voice.add_argument(
        "--from",
        dest="source",
        type=Path,
        help="install or update the voice from a local Piper .onnx file, directory, or archive",
    )
    speak = commands.add_parser("speak", help="read Markdown from stdin")
    read = commands.add_parser("read", help="read the latest completed T3 reply")
    read.add_argument("thread", nargs="?", default=os.getenv("T3CODE_THREAD_ID"))
    for source in (read, speak):
        source.add_argument(
            "--output", type=Path, help="write a WAV instead of playing"
        )
        source.add_argument(
            "--voice", choices=sorted(VOICES), help="override the active voice for this command"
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
    elif args.command == "voice":
        if args.source and not args.name:
            parser.error("Pass a voice name with --from (e.g. `aperture voice cortana --from ...`).")
        if args.name:
            selected = set_voice(home, args.name, source_path=args.source)
            stop(home)
            print(f"Active voice: {selected} — {VOICES[selected]['description']}")
        else:
            current = active_voice(home)
            for name, spec in VOICES.items():
                marker = "*" if name == current else " "
                state = "installed" if voice_installed(home, name) else "not installed"
                print(f"{marker} {name:8s} [{state:13s}] {spec['description']}")
    elif args.command in ("toggle", "on", "off", "mute", "unmute", "status"):
        enabled = automatic_playback(home, args.command)
        print("Automatic playback on" if enabled else "Automatic playback off")
        if args.command == "status":
            status = home / "listener.status"
            if listener.running(home):
                state = status.read_text(encoding="utf-8") if status.is_file() else "Starting"
            else:
                state = "Stopped"
            print(f"Voice: {active_voice(home)}")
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
            write_wav(args.output, synthesize(home, text, voice=args.voice))
        else:
            play(home, claim(home), markdown, voice=args.voice)


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as error:
        sys.exit(f"Aperture: {error}")
