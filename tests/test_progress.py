import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "plugins" / "aperture"))
import cli
import progress


def message(text="Working.", **changes):
    payload = {
        "id": "item",
        "type": "message",
        "role": "assistant",
        "phase": "commentary",
        "status": "completed",
        "content": [{"type": "output_text", "text": text}],
    }
    payload.update(changes)
    return json.dumps({"type": "response_item", "payload": payload}).encode() + b"\n"


def event(kind, turn="a"):
    return (
        json.dumps(
            {"type": "event_msg", "payload": {"type": kind, "turn_id": turn}}
        ).encode()
        + b"\n"
    )


class ProgressTests(unittest.TestCase):
    def test_only_completed_visible_updates_once(self):
        lines = [
            message(role="user"),
            message(role="developer"),
            message(type="function_call_output"),
            message(type="reasoning"),
            message(phase=None),
            message(status="in_progress"),
            b"invalid\n",
            message(),
            message(),
            message("Testing.", id="next"),
            message(phase="final_answer"),
            message("Too late.", id="late"),
        ]
        self.assertEqual(
            list(progress.commentary(lines, "a")), ["Working.", "Testing."]
        )

    def test_turn_boundaries(self):
        for end in (
            event("turn_aborted"),
            event("task_complete"),
            event("task_started", "b"),
        ):
            lines = [event("task_started"), message(), end, message(id="next")]
            self.assertEqual(list(progress.commentary(lines, "a")), ["Working."])

    def test_partial_write(self):
        line = message()
        stream = io.BytesIO(line[:-3])
        self.assertEqual(list(progress.read_new(stream)), [])
        self.assertEqual(stream.tell(), 0)
        stream.seek(0, 2)
        stream.write(line[-3:])
        stream.seek(0)
        self.assertEqual(list(progress.read_new(stream)), [line])

    def test_prompt_starts_at_end_and_exits_on_final(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "events.jsonl"
            path.write_bytes(message("History."))
            start = path.stat().st_size
            with path.open("ab") as out:
                out.write(message("New."))
                out.write(message(phase="final_answer"))
            with patch.object(progress, "queue") as play:
                progress.follow(Path(folder), path, start, "a")
                play.assert_called_once_with(Path(folder), "New.")

    def test_muting_drops_updates_and_resume_speaks_only_new_ones(self):
        with tempfile.TemporaryDirectory() as folder:
            home = Path(folder)
            path = home / "events.jsonl"
            path.touch()

            def lines(stream):
                cli.automatic_playback(home, "off")
                yield message()
                cli.automatic_playback(home, "on")
                yield message("Back.", id="next")
                yield event("task_complete")

            with (
                patch.object(progress, "updates", lines),
                patch.object(progress, "queue") as play,
            ):
                progress.follow(home, path, 0, "a")
                play.assert_called_once_with(home, "Back.")

    def test_missing_transcript_is_harmless(self):
        with patch.object(progress.subprocess, "Popen") as start:
            progress.start({"turn_id": "a", "transcript_path": None})
            progress.start({"turn_id": "a", "transcript_path": "missing"})
            start.assert_not_called()
