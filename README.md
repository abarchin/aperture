# Aperture

```text
           .,-:;//;:=,
       . :H@@@MM@M#H/.,+%;,
    ,/X+ +M@@M@MM%=,-%HMMM@X/,
  -+@MM; $M@@MH+-,;XMMMM@MMMM@+-           _    ____  _____ ____ _____ _   _ ____  _____
 ;@M@@M- XM@X;. -+XXXXXHHH@M@M#@/.        / \  |  _ \| ____|  _ \_   _| | | |  _ \| ____|
,%MM@@MH ,@%=            .---=-=:=,.     / _ \ | |_) |  _| | |_) || | | | | | |_) |  _|
=@#@@@MX .,              -%HX$$%%%+;    / ___ \|  __/| |___|  _ < | | | |_| |  _ <| |___
=-./@M@M$                 .;@MMMM@MM:  /_/   \_\_|   |_____|_| \_\|_|  \___/|_| \_\_____|
X@/ -$MM/                   .+MM@@@M$
,@M@H: :@:                   . =X#@@@@-  Offline T3 Code Voice - GLaDOS & Halo Cortana
,@@@MMX, .                    /H- ;@M@M= We do what we must because we can.
.H@@@@M@+,                    %MM+..%#$.
 /MMMM@MMH/.                  XM@MH; =;
  /%+%$XHH@$=              , .H@@@@MX,
   .=--------.           -%H.,@@@@@MX,
   .%MM@@@HHHXX$$$%+- .:$MMX =M@@MM%.
     =XMMM@MM@MM#H;,-+HMM@M+ /MMMX=
       =%@M@M#@$-.=$@MM@@@M; %M%=
         ,:+$+-,/H#MMMMMMM@= =,
               =++%%%%+/:-.
```

Aperture automatically reads your **T3 Code** progress updates and final replies aloud in local, offline **GLaDOS** or **Halo: Combat Evolved Cortana** voices on **macOS, Windows, and Linux**.

It works with **every AI provider** in T3 Code — Codex, Claude, Antigravity, Copilot, or any provider added in the future — with no provider-specific hooks, no cloud TTS APIs, and no special OS permissions.

## Quick install

Requires [uv](https://docs.astral.sh/uv/getting-started/installation/) (or Python 3.12). Run the exact same command on **macOS**, **Linux**, or **Windows (PowerShell)**:

```sh
git clone https://github.com/abarchin/aperture.git
cd aperture
uv run --no-project --python 3.12 install.py
```

To install and activate **Halo: CE Cortana** right away:

```sh
uv run --no-project --python 3.12 install.py --voice cortana
```

That single command:
1. Creates an isolated Python 3.12 environment with SHA-256 verified binary wheels.
2. Downloads and checksum-verifies the local Sherpa-ONNX voice model(s) (~60 MB each).
3. Installs the `aperture` CLI command on your `PATH`.
4. Builds the **Aperture Science** menu bar switch on macOS (or enables the native system tray icon on Linux and Windows).
5. Registers auto-start on login and starts listening right away.

> **Linux note:** Make sure a system audio player is available (`pw-play`, `paplay`, or `aplay` — usually preinstalled via PipeWire, PulseAudio, or ALSA). On Wayland/KDE/GNOME desktops, Aperture uses a native StatusNotifierItem tray (`PyQt6` or `AyatanaAppIndicator3`) with automatic `pystray` fallback.
>
> **macOS note:** The native menu bar switch uses `swiftc` from Xcode Command Line Tools (`xcode-select --install`). Without it, Aperture still installs and works via the CLI.

## Voices

Switch between built-in voices anytime — models are downloaded once, SHA-256 verified, and cached locally:

| Voice | Description | Activate |
| --- | --- | --- |
| **`glados`** | GLaDOS (Portal, US English) | `aperture voice glados` |
| **`cortana`** | Halo: CE Cortana (custom fine-tuned Piper VITS, US English) | `aperture voice cortana` |

You can also override the voice for a single command or import a custom local Piper `.onnx` + `.onnx.json` pair:

```sh
echo "Chief, all systems are nominal." | aperture speak --voice cortana
echo "All 47 tests passed." | aperture speak --voice glados
aperture voice cortana --from /path/to/en_US-cortana-halo-medium.onnx
```

## Architecture

Aperture never hooks into a specific AI CLI or parses provider-private transcript files. Instead, it watches T3 Code's own local SQLite state database (`statev2.sqlite`) in read-only mode. Because T3 Code normalizes replies from every AI provider into the same tables, Aperture is completely provider-agnostic.

```mermaid
flowchart TD
    subgraph T3["T3 Code (Any AI Provider)"]
        Providers["Codex · Claude · Antigravity · Copilot · Any Future Provider"]
        DB[("Local SQLite Store<br/>~/.t3/userdata/statev2.sqlite")]
        Providers -->|"Normalized messages"| DB
    end

    subgraph Listener["Aperture Background Listener (src/aperture/listener.py)"]
        Watch["OS File Notifications<br/>macOS: kqueue + FSEvents<br/>Linux: inotify<br/>Windows: ReadDirectoryChangesW"]
        Feed["Read-Only Feed<br/>src/aperture/feed.py<br/>Skips history, subagents & tool logs"]
        Watch -->|"Wakes on DB commit"| Feed
    end

    subgraph Controls["Instant Toggle & CLI"]
        UI["Visual Toggle<br/>macOS Menu Bar Shutter + Switch<br/>Linux StatusNotifierItem / Windows Tray"]
        CLI["aperture CLI<br/>voice · toggle · on · off · stop · status"]
        State[("Shared State Files<br/>muted · active · voice")]
        UI <--> State
        CLI <--> State
    end

    subgraph Speech["Offline Speech Worker (src/aperture/playback.py & speech.py)"]
        Clean["Markdown Filter<br/>Strips code blocks, tables & URLs"]
        TTS["Sherpa-ONNX + GLaDOS / Cortana Models<br/>100% Local CPU Inference"]
        Player["Native OS Audio Player<br/>macOS: afplay<br/>Linux: pw-play / paplay / aplay<br/>Windows: winsound"]
        Clean --> TTS --> Player
    end

    DB -.->|"Read-only snapshot"| Feed
    DB -.->|"WAL write event"| Watch
    Feed -->|"New reply (pipe) or cancel"| State
    State -->|"Newest reply wins"| Clean
```

## How everything works

1. **Provider-agnostic watching (`src/aperture/feed.py`)**
   T3 Code writes every assistant message — both working progress updates and final answers — to `~/.t3/userdata/statev2.sqlite` (`$T3CODE_HOME/userdata/statev2.sqlite` if customized). Aperture opens the database **read-only**, starts from the current end of history (so it never replays old chats), and reads only newly completed public assistant messages. Subagents, side chats, workflow steps, archived threads, and user prompt text are never read aloud.

2. **Instant wakeups, no busy polling (`src/aperture/listener.py`)**
   Instead of polling every second, a single lightweight per-user background listener sleeps until the OS notifies it that T3's SQLite database changed (macOS `kqueue` + FSEvents, Linux `inotify`, Windows `ReadDirectoryChangesW`).

3. **Clean, offline speech (`src/aperture/speech.py`, `src/aperture/voices.py`, `src/aperture/playback.py`)**
   When a reply finishes, a short-lived worker receives the text over an in-memory pipe, strips Markdown syntax, fenced code blocks, tables, and URLs, splits long replies into short chunks for low latency, and synthesizes audio locally on 2 CPU threads with [Sherpa-ONNX](https://k2-fsa.github.io/sherpa/onnx/tts/pretrained_models/vits.html). Temporary WAV chunks are deleted immediately after playback or cancellation.

4. **Instant interruption & visual toggle (`macos/ApertureMenu.swift`, `src/aperture/controls.py`, `src/aperture/linux_tray.py`)**
   - **Newest message wins:** Sending a new prompt, cancelling a run, or receiving a newer reply immediately cancels previous audio (within ~75 ms).
   - **macOS:** Click the Aperture Science shutter logo or toggle switch in the menu bar.
   - **Linux:** Left-click the white Aperture shutter icon in the system tray to mute/unmute, middle-click to stop speaking, or right-click to switch voices (`GLaDOS` / `Cortana`) and manage playback.
   - **Windows:** Click the Aperture Science shutter icon in the notification area to toggle automatic playback, switch voices, or stop current speech.
   - Turning playback off immediately stops any speech in progress and persists across restarts.

5. **Privacy by design**
   - Runs **100% offline** after the initial voice download.
   - Never writes to T3 Code's database and never reads your prompt text.
   - Requires **no** Screen Recording, Accessibility, or admin permissions.
   - All Python wheels and voice archives are pinned with SHA-256 checksums.

## Platforms

| OS | Audio player | Visual toggle | Auto-start | Default runtime directory |
| --- | --- | --- | --- | --- |
| **macOS** | `afplay` | Native menu bar Aperture shutter + switch | LaunchAgent (`com.aperture.listener`) | `~/Library/Application Support/Aperture` |
| **Linux** | `pw-play`, `paplay`, or `aplay` | Native StatusNotifierItem tray (`PyQt6` / `AyatanaAppIndicator3`, fallback `pystray`) | `systemd --user` service (or XDG autostart) | `$XDG_DATA_HOME/aperture` or `~/.local/share/aperture` |
| **Windows** | Python `winsound` (windowless) | Notification area Aperture shutter (`pystray`) | `HKCU\...\Run` (`pythonw.exe`) | `%LOCALAPPDATA%\Aperture` |

Set `APERTURE_HOME` to override the runtime directory or `T3CODE_HOME` if your T3 Code data lives outside `~/.t3`.

## CLI commands

| Command | Effect |
| --- | --- |
| `aperture voice [name] [--from path]` | List voices or switch between `glados` and `cortana` (optionally importing a local `.onnx` model or archive) |
| `aperture toggle` | Switch automatic playback on or off |
| `aperture on` / `aperture off` | Enable or silence automatic playback (`unmute` / `mute` also work) |
| `aperture stop` | Cancel the currently playing reply |
| `aperture status` | Show playback state, active voice, listener status, runtime path, and T3 database path |
| `aperture start` / `aperture quit` | Start or stop the background listener and visual toggle |
| `aperture listen` | Run the listener in the foreground (useful for debugging) |
| `aperture speak [--voice name] [--output file.wav]` | Read Markdown from stdin (or save to WAV) |
| `aperture read [thread] [--voice name] [--output file.wav]` | Read the latest completed reply from a T3 thread link or ID |

## Training custom voices

The Halo: CE Cortana dataset and Linux NVIDIA GPU training pipeline (tested on an RTX 4090) live in [training/README.md](training/README.md).

## Tests

Cross-platform unit and integration tests run automatically on macOS, Ubuntu Linux, and Windows via [GitHub Actions](.github/workflows/ci.yml). Run them locally with:

```sh
uv run --no-project --python 3.12 --with-requirements requirements.txt python -m unittest discover -s tests -v
```

## Uninstall

Stop Aperture and remove auto-start + CLI command (keeping cached voice models):

```sh
uv run --no-project --python 3.12 install.py --uninstall
```

To also delete the downloaded voice models and Python environment:

```sh
uv run --no-project --python 3.12 install.py --uninstall --purge
```
