import io
import os
import subprocess
import sys
import tempfile
import unittest
import wave
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "plugins" / "aperture"))
import cli
import playback
import speech


def turn(run="abc", state="completed", text="The build passed."):
    return {
        "thread": {"latestRunId": run, "status": state, "activeRunId": None},
        "messages": [{"role": "assistant", "runId": run, "text": text}],
        "error": None,
    }


class TextTests(unittest.TestCase):
    def test_only_prose(self):
        markdown = """
# **Summary**

The [build](https://example.com/x) passed. See https://example.com
![chart](chart.png)

~~~python
print('do not read')
~~~

    more code

| skip | me |
| ---- | -- |
| SQL  | JS |

- Try **again**
"""
        self.assertEqual(
            speech.spoken_text(markdown), "Summary. The build passed. See. Try again."
        )

    def test_inline_code_and_bare_links(self):
        self.assertEqual(
            speech.spoken_text("Run `pytest`. <https://example.org>"),
            "Run pytest.",
        )
        self.assertEqual(speech.spoken_text("~~~\ncode\n~~~"), "")

    def test_long_replies_are_bounded(self):
        text = "Yes. " + "Test sentence. " * 120 + "x" * 800
        chunks = list(speech.chunks(text))
        self.assertTrue(all(0 < len(c) <= 250 for c in chunks))
        self.assertEqual("".join(chunks).replace(" ", ""), text.replace(" ", ""))


class ControlTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name)
        env = patch.dict(os.environ, T3CODE_THREAD_ID="example")
        env.start()
        self.addCleanup(env.stop)

    @patch.object(cli, "queue")
    def test_only_t3_final_replies(self, queue):
        event = {"hook_event_name": "Stop", "last_assistant_message": "All done."}
        for payload in [
            None,
            {},
            dict(event, hook_event_name="SubagentStop"),
            dict(event, last_assistant_message=None),
            dict(event, last_assistant_message="  "),
        ]:
            cli.on_event(self.home, payload)
        with patch.dict(os.environ, T3CODE_THREAD_ID=""):
            cli.on_event(self.home, event)
        queue.assert_not_called()
        cli.on_event(self.home, event)
        (self.home / "muted").touch()
        cli.on_event(self.home, event)
        queue.assert_called_once_with(self.home, "All done.")

    def test_latest_playback_wins_and_prompt_stops_it(self):
        for event in ("UserPromptSubmit", "Interrupt"):
            old = playback.claim(self.home)
            new = playback.claim(self.home)
            self.assertFalse(playback.current(self.home, old))
            self.assertTrue(playback.current(self.home, new))
            cli.on_event(self.home, {"hook_event_name": event})
            self.assertFalse(playback.current(self.home, new))

    def test_cancel_during_inference(self):
        token = playback.claim(self.home)

        def generate(*args):
            playback.stop(self.home)
            yield 22050, bytes(80)

        with (
            patch.object(playback, "synthesize", generate),
            patch.object(subprocess, "Popen") as player,
        ):
            playback.play(self.home, token, "Hello.")
            player.assert_not_called()

    def test_next_prompt_stops_player_and_removes_audio(self):
        token = playback.claim(self.home)
        with (
            patch.object(playback, "synthesize", return_value=[(22050, bytes(64))] * 2),
            patch.object(playback, "player_command", return_value=["player"]),
            patch.object(subprocess, "Popen") as player,
        ):

            def cancel(timeout):
                cli.on_event(self.home, {"hook_event_name": "UserPromptSubmit"})
                raise subprocess.TimeoutExpired("player", timeout)

            child = player.return_value
            child.wait.side_effect = lambda timeout=None: (
                cancel(timeout) if timeout else 0
            )
            child.poll.return_value = None
            playback.play(self.home, token, "Testing.")
            player.assert_called_once()
            child.kill.assert_called_once()
            self.assertEqual(list(self.home.iterdir()), [])

    def test_t3_final_message_only(self):
        self.assertEqual(cli.latest_reply(turn()), "The build passed.")
        for state in ("interrupted", "running", "cancelled", "failed", "waiting"):
            self.assertIsNone(cli.latest_reply(turn(state=state)))
        for key, value in (("role", "user"), ("runId", "previous")):
            snapshot = turn()
            snapshot["messages"][-1][key] = value
            self.assertIsNone(cli.latest_reply(snapshot))
        self.assertIsNone(cli.latest_reply(dict(turn(), error="failed")))

    @patch.object(cli, "queue")
    def test_watch_ignores_history_and_repeats(self, queue):
        snapshots = [
            turn(),
            turn(),
            turn("next", "running"),
            turn("next"),
            turn("next"),
            KeyboardInterrupt(),
        ]
        with (
            patch.object(cli, "snapshot", side_effect=snapshots),
            patch("time.sleep"),
            patch("sys.stdout", new=io.StringIO()),
        ):
            cli.watch(self.home, "thread")
        queue.assert_called_once_with(self.home, "The build passed.")

    def test_thread_link(self):
        with patch.object(
            subprocess, "run", return_value=subprocess.CompletedProcess([], 0, b"{}")
        ) as run:
            cli.snapshot("https://app.t3.codes/threads/environment/abc?item=2")
            self.assertEqual(run.call_args.args[0][3], "abc")
            with self.assertRaises(ValueError):
                cli.snapshot("--help")

    def test_wav_join(self):
        path = self.home / "file.wav"
        speech.write_wav(path, iter([(22050, bytes(200)), (22050, bytes(400))]))
        with wave.open(str(path)) as audio:
            self.assertEqual(audio.getnframes(), 300)
            self.assertEqual(audio.getframerate(), 22050)
            self.assertEqual(audio.getsampwidth(), 2)


if __name__ == "__main__":
    unittest.main()
