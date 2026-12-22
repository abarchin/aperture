# Aperture

Aperture reads T3 Code progress updates and final answers in a GLaDOS-style English voice. On macOS, click the Aperture Science logo or the switch beside it in the menu bar. Switching off immediately stops the current audio and silences both types of messages across local threads.

## How it works

1. **Prompt.** The [launcher](plugins/aperture/launch.py) checks for T3. The UserPromptSubmit hook cancels previous speech and starts a [progress reader](plugins/aperture/progress.py) at the current end of the local Codex transcript. It reads only new, completed assistant commentary aloud. It skips tool output, user prompts and prior messages.
2. **Completion.** The reader exits on the final answer, a turn boundary, cancellation or inactivity. The Stop hook handles the final message separately. If Codex supplies no transcript path, only the final answer is available. The [Codex transcript format](https://developers.openai.com/codex/hooks/#common-input-fields) can change between versions.
3. **Speech.** A short-lived [worker](plugins/aperture/playback.py) receives the text through a pipe. It [removes formatting](plugins/aperture/speech.py), code blocks, tables and URLs. Sherpa-ONNX runs the Piper model on two CPU threads. The system player reads temporary WAV chunks, which the worker removes after playback or cancellation.
4. **Control.** The newest message takes priority. The Interrupt hook stops speech. The menu and CLI share a local mute flag. macOS uses file notifications during the turn. Other platforms check the local transcript file during the turn.

Speech runs offline after setup. Aperture keeps no transcript copies and needs no screen recording or Accessibility access. T3 and the coding provider keep their normal network connections.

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

## Mac menu bar switch

After installing the runtime, run `./macos/install-menu.sh` from the checkout with the Xcode command line tools installed. The [menu control](macos/ApertureMenu.swift) uses the [Aperture Science shutter](https://commons.wikimedia.org/wiki/File:Aperture_Science.svg). The switch is on the right when enabled and on the left when muted. Click either the logo or the switch.

The helper watches the mute setting, never the chat. It has no window or Dock icon, exits with T3 Code and starts again on the next T3 hook. The setting persists across launches. To remove the visual control, quit T3 and remove `ApertureMenu` from the runtime directory.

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

The dedicated runtime folder shown by `./aperture status` contains the voice model and Python environment. Remove it separately if you no longer need local speech.
