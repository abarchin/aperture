# Aperture

Hear finished T3 Code replies in a GLaDOS-style English voice. Aperture runs the speech model on your CPU. It leaves the written answer alone, skips code blocks, tables and URLs, and keeps link labels and inline code.

## Try it on a Mac

Open **Aperture** from Spotlight or your home folder’s **Applications** directory. Paste a local T3 thread link and press **Listen**. When the app shows **Listening for new replies**, the next completed answer will play. Press **Stop** or quit Aperture to disconnect. The app remembers the last successfully connected thread ID on this Mac.

To build the app after installing the speech runtime, run `./macos/install.sh` from the checkout on macOS 13 or later with the Xcode command line tools. This installs a locally signed app in `~/Applications`. To upgrade, quit Aperture, move the previous app aside, and rerun the installer. To uninstall the app, quit it and move it to the Trash.

You can also double-click **Listen.command** in Finder and paste the link in Terminal. Press **Control-C** to stop. T3’s file viewer opens the script as text when you click its link in chat.

Both launchers check a single local thread every two seconds and skip replies that were already complete at startup. To hear the most recent completed answer immediately, use `./aperture read '<thread link>'` while that thread is idle.

## Install the speech runtime

Install [uv](https://docs.astral.sh/uv/getting-started/installation/) and run these commands from the checkout.

```sh
uv run --no-project --python 3.12 install.py
echo 'The build passed. I double checked.' | ./aperture speak --output test.wav
```

Open `test.wav` to listen. Omit `--output test.wav` to play directly. The installer fetches locked Python wheels and the [Sherpa-ONNX GLaDOS voice](https://k2-fsa.github.io/sherpa/onnx/tts/pretrained_models/vits.html#vits-piper-en-us-glados-english-1-speaker). It checks the archive against the SHA-256 digest in [install.py](install.py) before extracting it. Version 1.13.8 uses the voice's bundled eSpeak data to turn text into phonemes.

## Choose one way to read replies

### Follow a single thread

This works with the T3 CLI and requires no Codex plugin installation. Run these commands separately as needed. Quote links so the shell treats the entire URL as one argument.

```sh
./aperture watch '<thread link or ID>'
./aperture read '<thread link or ID>' --output reply.wav
```

Use a thread on the local T3 server. The CLI extracts the thread ID from a link and queries the configured local server. It never opens the URL. The ID is optional if T3 already set `T3CODE_THREAD_ID` in your shell.

### Enable automatic playback with Codex

The plugin targets local T3 sessions using Codex. It adds [Codex hooks](https://developers.openai.com/codex/hooks/) and runs separately from T3's built-in voice picker. Run the following in the repository using the same Codex installation and profile as T3.

```sh
codex plugin marketplace add "$PWD"
codex plugin add aperture@aperture-local
codex
```

1. In Codex, open `/hooks` and review the three commands from `aperture@aperture-local`. Trust them only after inspecting [the hook definitions](plugins/aperture/hooks/hooks.json) and [launcher](plugins/aperture/launch.py).
2. In T3, use **Restart agent session** from the command palette. Ask for a short answer in a local Codex thread.
3. Check that the final reply plays once. Start another prompt to stop it. If the hooks are missing or the host omits `T3CODE_THREAD_ID`, use the single-thread launcher instead.

The Stop hook sends the final text to a detached worker over a pipe. UserPromptSubmit and Interrupt cancel playback. The latest reply takes priority across all enabled threads. Use either hooks or the watcher for a thread to avoid playing it twice.

## Controls

| Command | Effect |
| --- | --- |
| `./aperture stop` | Cancel the current utterance. |
| `./aperture mute` | Stop playback and silence future automatic replies. |
| `./aperture unmute` | Resume automatic playback for new replies. |
| `./aperture status` | Show the mute setting and runtime directory. |
| `./aperture speak < answer.md` | Read Markdown on demand, even while automatic playback is muted. |

## Portability and privacy

The speech engine uses two CPU threads. It needs no GPU, hosted speech API or persistent speech server. After setup, synthesis runs offline. T3 and your coding provider still use their normal connections. Reply text goes through memory. Temporary audio chunks live under the runtime directory during playback and are removed on normal completion or cancellation. Explicit WAV exports stay where you saved them.

| System | Player | Runtime directory |
| --- | --- | --- |
| macOS | afplay | `~/Library/Application Support/Aperture` |
| Linux | pw-play, paplay or aplay | `$XDG_DATA_HOME/aperture` or `~/.local/share/aperture` |
| Windows | Python winsound | `%LOCALAPPDATA%\Aperture` |

Set `APERTURE_HOME` consistently for setup, the CLI and the T3 host to override the directory. On Windows run `py aperture` in place of `./aperture`. The plugin command also needs a shell that can launch `python3` and expand the plugin root. Use the CLI if your shell does not support this.

Tested on Apple Silicon with T3 Code 0.1.15. The Python 3.12 dependency resolver found binary wheels for x86-64 and ARM64 macOS, Linux and Windows. Playback on the other platforms remains untested. Codex 0.177.4 discovered all three hooks in an isolated profile. Version 0.171.0 on the same machine listed the plugin but returned no hooks. Live delivery from a trusted T3 session remains to be verified.

## Test and remove

```sh
uv run --no-project --python 3.12 --with-requirements requirements.txt python -m unittest discover -s tests -v
```

Stop the watcher with Control-C. If you installed the plugin, remove it and its local marketplace with the following commands, then restart the agent session.

```sh
./aperture stop
codex plugin remove aperture@aperture-local
codex plugin marketplace remove aperture-local
```

To reclaim the model and environment space, remove only the dedicated runtime folder shown by `./aperture status`. The model and generated audio are excluded from Git. See [the development plan](PLAN.md) for remaining work.
