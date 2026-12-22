# Aperture

Aperture is a local Codex plugin that reads completed T3 Code replies in a GLaDOS-style English voice. It uses the CPU and the operating system’s audio player. It runs only when a hook fires or you invoke a command.

## Architecture

1. **Codex** supplies the final assistant message to the [Stop hook](plugins/aperture/hooks/hooks.json). The [launcher](plugins/aperture/launch.py) recognizes a T3 session by its thread ID or the T3 Code host and CLI environment variables. It exits quietly for other hosts.
2. **Aperture** passes the text to a short-lived [playback worker](plugins/aperture/playback.py) through a pipe. The hook returns immediately. The [text processor](plugins/aperture/speech.py) skips code blocks, tables and URLs, keeps link labels and inline code, and breaks long answers into chunks.
3. **Sherpa-ONNX** runs the English Piper voice on two CPU threads. The bundled eSpeak data supplies the phonemes. The player reads temporary WAV chunks, which the worker removes after playback or cancellation.
4. **Playback controls** apply across local threads. A newer reply replaces the previous one. The UserPromptSubmit and Interrupt hooks cancel speech. The runtime stores a playback token and a mute flag, never a transcript.

Automatic playback requires no T3 polling, persistent listener, desktop app, Accessibility permission or Screen Recording permission. Speech synthesis works offline after setup. T3 and the coding provider keep their normal network connections.

## Install

From the checkout, use [uv](https://docs.astral.sh/uv/getting-started/installation/) to install the pinned Python dependencies and [voice model](https://k2-fsa.github.io/sherpa/onnx/tts/pretrained_models/vits.html#vits-piper-en-us-glados-english-1-speaker). The installer checks the downloaded archive against a pinned digest.

```sh
uv run --no-project --python 3.12 install.py
echo 'The build passed.' | ./aperture speak
```

For automatic reading, run these commands using the same Codex installation and profile that T3 uses.

```sh
codex plugin marketplace add "$PWD"
codex plugin add aperture@aperture-local
codex
```

In Codex, open `/hooks` to [review the three plugin hooks](https://developers.openai.com/codex/hooks/#review-and-trust-hooks). Once trusted, restart the agent session from T3’s command palette. Ask for a short response, check that it plays once, then submit another prompt during speech to check cancellation.

## Quick toggle

Run `./aperture toggle` to switch automatic reading off or on. Turning it off immediately stops current speech. The setting persists across sessions and applies to all local T3 threads that use the plugin. Use `./aperture off` or `./aperture on` when you want a specific state.

On macOS, the optional keyboard shortcut uses a T3-only Quick Action. To install it from the checkout, keep the checkout at its current path and run the following. Skip the link command if it already points to this checkout.

```sh
mkdir -p "$HOME/.local/bin"
ln -s "$PWD/aperture" "$HOME/.local/bin/aperture"
python3 scripts/install_shortcut.py
```

With T3 Code focused, press **Control + Option + Command + A** or choose **T3 Code → Services → Toggle Aperture Speech**. A soft pop indicates that automatic reading is back on. If your shell includes `~/.local/bin` in its PATH, `aperture toggle` and `aperture status` work from any folder.

## Manual commands

| Command | Effect |
| --- | --- |
| `./aperture stop` | Cancel speech. |
| `./aperture toggle` | Switch automatic reading off or on. |
| `./aperture off` or `./aperture on` | Silence or restore automatic reading. The previous mute and unmute commands also work. |
| `./aperture status` | Show the local mute setting and runtime directory. |
| `./aperture speak < answer.md` | Read supplied Markdown. |
| `./aperture read '<thread link or ID>'` | Fetch the latest completed reply once using the local T3 CLI. |

Only `read` needs the T3 CLI. It uses the local server and accepts `T3CODE_THREAD_ID` as the default. Add `--output reply.wav` to either manual reading command to save audio. Explicit exports stay on disk.

## Platforms

| System | Player | Default runtime directory |
| --- | --- | --- |
| macOS | afplay | `~/Library/Application Support/Aperture` |
| Linux | pw-play, paplay or aplay | `$XDG_DATA_HOME/aperture` or `~/.local/share/aperture` |
| Windows | Python winsound | `%LOCALAPPDATA%\Aperture` |

Set `APERTURE_HOME` consistently for installation, the CLI and the T3 host to override the runtime directory. Windows and Linux playback remain untested. The hook command needs a shell that can launch `python3` and expand the plugin root.

## Tests and removal

```sh
uv run --no-project --python 3.12 --with-requirements requirements.txt python -m unittest discover -s tests -v
```

To remove the plugin, run the following and restart the agent session.

```sh
./aperture stop
codex plugin remove aperture@aperture-local
codex plugin marketplace remove aperture-local
```

If installed, remove the Quick Action at `~/Library/Services/Toggle Aperture Speech.workflow` and the `~/.local/bin/aperture` symlink to remove the keyboard shortcut and shell command.

The dedicated runtime folder shown by `./aperture status` contains the voice model and Python environment. Remove it separately if you no longer need local speech.
