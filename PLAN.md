# Aperture development plan

The first target is a Mac running T3 Code with the Codex provider. After a reply finishes, the user should hear the answer in a GLaDOS-style voice. Speech should never delay the next prompt or require a cloud speech account.

## Progress

The first three milestones have a working prototype. Offline rendering, Codex hook discovery, simulated playback and interruption, and the local T3 watcher connection passed on Apple Silicon. The remaining integration check is a real reply through trusted hooks. The [README](README.md) includes a short listening test.

## 1. Prove the voice works locally

- Pin the Python dependencies and verify the downloaded Sherpa-ONNX English voice archive.
- Generate a WAV from a short original line, then repeat with networking disabled for the speech process.
- Keep the model, generated audio and personal configuration outside version control.

## 2. Connect completed replies

- Package a Codex plugin with a Stop hook for the final message. Ignore progress, tool calls and empty messages.
- Remove code blocks, link targets and formatting from the spoken text. Keep useful labels and short inline identifiers.
- Hand playback to a background process and cancel it on the next prompt or interruption.
- Provide a manual way to read a T3 reply if the host does not run hooks.

## 3. Make the first version usable

- Add stop and mute controls. Keep the feature opt-in and prevent overlapping voices.
- Test Markdown, event filtering, cancellation, packaging and local rendering. Check installation in an isolated Codex home.
- Document setup, trust, removal and how to verify audio in a real T3 session.

## 4. Validate in daily use

- Confirm one spoken reply per turn, interruption during synthesis and playback, and behavior when switching between two T3 threads.
- Tune pronunciation and long-reply pacing after listening. Evaluate a keyboard shortcut for replay and a native T3 voice option if the host exposes an extension point.

The first version leaves written replies unchanged. No personality prompt, voice training, cloud synthesis or application patching is required.
