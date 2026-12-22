import hashlib
import json
import os
import subprocess
import sys
import tempfile
import unittest
import wave
import zipfile
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src" / "aperture"))
import cli
import controls
import launch
import playback
import speech
import voices


def turn(run="abc", state="completed", text="The build passed.", streaming=False):
    return {
        "thread": {"latestRunId": run, "status": state, "activeRunId": None},
        "messages": [
            {"role": "assistant", "runId": run, "text": text, "streaming": streaming}
        ],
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


class PlaybackAndPlatformTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name)

    def test_toggle_cancels_then_resumes_automatic_speech(self):
        token = playback.claim(self.home)
        self.assertFalse(playback.automatic_playback(self.home, "toggle"))
        self.assertFalse(playback.current(self.home, token))
        self.assertTrue((self.home / "muted").exists())
        self.assertTrue(playback.automatic_playback(self.home, "toggle"))
        self.assertFalse((self.home / "muted").exists())

    def test_explicit_controls_are_idempotent(self):
        for command in ["off", "mute", "off", "status"]:
            self.assertFalse(playback.automatic_playback(self.home, command))
        for command in ["on", "unmute", "on", "status"]:
            self.assertTrue(playback.automatic_playback(self.home, command))

    def test_latest_playback_wins_and_stop_clears_it(self):
        old = playback.claim(self.home)
        new = playback.claim(self.home)
        self.assertFalse(playback.current(self.home, old))
        self.assertTrue(playback.current(self.home, new))
        playback.stop(self.home)
        self.assertFalse(playback.current(self.home, new))

    def test_cancel_during_inference(self):
        token = playback.claim(self.home)

        def generate(*args, **kwargs):
            playback.stop(self.home)
            yield 22050, bytes(80)

        with (
            patch.object(playback, "synthesize", generate),
            patch.object(subprocess, "Popen") as player,
        ):
            playback.play(self.home, token, "Hello.")
            player.assert_not_called()

    def test_stop_kills_player_and_removes_temp_audio(self):
        token = playback.claim(self.home)
        with (
            patch.object(playback, "synthesize", return_value=[(22050, bytes(64))] * 2),
            patch.object(playback, "player_command", return_value=["player"]),
            patch.object(subprocess, "Popen") as player,
        ):

            def cancel(timeout):
                playback.stop(self.home)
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

    def test_player_command_per_platform(self):
        sample = self.home / "clip.wav"
        with patch.object(sys, "platform", "darwin"):
            self.assertEqual(playback.player_command(sample), ["/usr/bin/afplay", str(sample)])
        with patch.object(sys, "platform", "win32"):
            cmd = playback.player_command(sample)
            self.assertEqual(cmd[0], sys.executable)
            self.assertIn("winsound.PlaySound", cmd[3])
            self.assertEqual(cmd[-1], str(sample))
        with patch.object(sys, "platform", "linux"):
            with patch("shutil.which", side_effect=lambda name: "/usr/bin/paplay" if name == "paplay" else None):
                self.assertEqual(playback.player_command(sample), ["/usr/bin/paplay", str(sample)])
            with patch("shutil.which", return_value=None), self.assertRaises(RuntimeError):
                playback.player_command(sample)

    def test_data_dir_per_platform(self):
        with patch.dict(os.environ, {"APERTURE_HOME": str(self.home)}, clear=False):
            self.assertEqual(launch.data_dir(), self.home.resolve())
        with patch.dict(os.environ, {"APERTURE_HOME": ""}, clear=False):
            with patch.object(sys, "platform", "darwin"):
                self.assertEqual(
                    launch.data_dir().parts[-3:],
                    ("Library", "Application Support", "Aperture"),
                )
            with patch.object(sys, "platform", "win32"), patch.dict(
                os.environ, {"LOCALAPPDATA": str(self.home)}, clear=False
            ):
                self.assertEqual(launch.data_dir(), self.home / "Aperture")
            with patch.object(sys, "platform", "linux"), patch.dict(
                os.environ, {"XDG_DATA_HOME": str(self.home)}, clear=False
            ):
                self.assertEqual(launch.data_dir(), self.home / "aperture")

    def test_t3_final_message_only(self):
        self.assertEqual(cli.latest_reply(turn()), "The build passed.")
        self.assertIsNone(cli.latest_reply(turn(streaming=True)))
        for state in ("interrupted", "running", "cancelled", "failed", "waiting"):
            self.assertIsNone(cli.latest_reply(turn(state=state)))
        for key, value in (("role", "user"), ("runId", "previous")):
            snapshot = turn()
            snapshot["messages"][-1][key] = value
            self.assertIsNone(cli.latest_reply(snapshot))
        self.assertIsNone(cli.latest_reply(dict(turn(), error="failed")))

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

    def test_tray_shutter_icon_renders_when_pillow_present(self):
        try:
            import PIL  # noqa: F401
        except ImportError:
            self.skipTest("Pillow is only installed on Linux and Windows")
        on_icon = controls.shutter(True)
        off_icon = controls.shutter(False)
        self.assertEqual(on_icon.size, (64, 64))
        self.assertEqual(off_icon.size, (64, 64))
        self.assertNotEqual(on_icon.tobytes(), off_icon.tobytes())

    def test_voice_conversion_and_selection(self):
        cfg = {
            "audio": {"sample_rate": 22050},
            "espeak": {"voice": "en-gb-x-rp"},
            "num_speakers": 1,
            "inference": {"noise_scale": 0.35, "length_scale": 1.1, "noise_w": 0.5},
            "phoneme_id_map": {" ": [3], "a": [14], "$": [2]},
        }
        tokens = voices.piper_tokens(cfg)
        self.assertEqual(tokens, "  3\n$ 2\na 14\n")
        meta = voices.piper_metadata(cfg)
        self.assertEqual(meta["voice"], "en-gb-x-rp")
        self.assertEqual(meta["sample_rate"], "22050")
        encoded = voices.encode_onnx_metadata(meta)
        self.assertIn(b"en-gb-x-rp", encoded)
        self.assertIn(b"model_type", encoded)

        # Default voice when no file exists.
        self.assertEqual(voices.active_voice(self.home), "glados")
        with self.assertRaises(ValueError):
            voices.set_voice(self.home, "unknown-voice")

        # Switching persists active voice and reads Piper inference scales.
        jarvis_dir = self.home / voices.VOICES["jarvis"]["folder"]
        jarvis_dir.mkdir()
        (jarvis_dir / (".verified-" + voices.VOICES["jarvis"]["onnx_sha256"])).touch()
        (jarvis_dir / "en_GB-jarvis-high.onnx.json").write_text(
            '{"inference": {"noise_scale": 0.35, "length_scale": 1.1, "noise_w": 0.5}}',
            encoding="utf-8",
        )
        self.assertEqual(voices.set_voice(self.home, "jarvis"), "jarvis")
        self.assertEqual(voices.active_voice(self.home), "jarvis")
        resolved = voices.voice_config(self.home)
        self.assertEqual(resolved["name"], "jarvis")
        self.assertAlmostEqual(resolved["noise_scale"], 0.35)
        self.assertAlmostEqual(resolved["length_scale"], 1.1)
        self.assertAlmostEqual(resolved["noise_scale_w"], 0.5)

    def test_piper_zip_voice_installation_and_checksum(self):
        # Provide shared espeak-ng-data as installed by default voice.
        voices.espeak_data_dir(self.home).mkdir(parents=True)
        archive = self.home / "cortana.zip"
        cfg = {
            "audio": {"sample_rate": 22050},
            "espeak": {"voice": "en-us"},
            "num_speakers": 1,
            "inference": {"noise_scale": 0.667, "length_scale": 1.0, "noise_w": 0.8},
            "phoneme_id_map": {" ": [3], "a": [14]},
        }
        with zipfile.ZipFile(archive, "w") as bundle:
            bundle.writestr("en_US-cortana-medium/cortana.onnx", b"FAKEONNX")
            bundle.writestr("en_US-cortana-medium/cortana.onnx.json", json.dumps(cfg))
        with archive.open("rb") as handle:
            digest = hashlib.file_digest(handle, "sha256").hexdigest()

        patched = dict(voices.VOICES["cortana"], sha256=digest)
        with patch.dict(voices.VOICES, {"cortana": patched}):
            self.assertEqual(
                voices.set_voice(self.home, "cortana", archive_path=archive), "cortana"
            )
            self.assertTrue(voices.voice_installed(self.home, "cortana"))
            resolved = voices.voice_config(self.home)
            self.assertEqual(resolved["name"], "cortana")
            self.assertIn(b"en-us", resolved["model"].read_bytes())
            self.assertEqual(resolved["tokens"].read_text(encoding="utf-8"), "  3\na 14\n")


if __name__ == "__main__":
    unittest.main()
