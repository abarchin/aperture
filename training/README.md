# Training Halo: CE Cortana on Linux (RTX 4090)

Everything needed to fine-tune a custom **Halo: Combat Evolved Cortana** Piper VITS voice is bundled in this folder.

## What's already prepared

- `cortana-dataset.tar.gz` (45 MB) contains:
  - **386 studio-clean clips** (`wavs/cortana_0001.wav` – `cortana_0386.wav`, 21.7 minutes total) extracted from *Over 300 Cortana Quotes from Halo: Combat Evolved* (`00:00–23:50`, excluding the noisy last 4 minutes).
  - **22,050 Hz, 16-bit mono PCM**, RMS-normalized (`-18 dBFS`, `-1.5 dBFS` peak ceiling) with clean 120 ms edge padding.
  - **`metadata.csv`** — all 386 clips transcribed with Whisper Large v3 Turbo, audited (zero flagged clips), numbers spelled out, pipe-delimited (`filename|transcript`).
  - **`best_reference_clips/`** — 3 clean 7–9 s calm clips in case you also want to test zero-shot voice cloning later.
- `train.sh` — automated fine-tuning + ONNX export script tuned for an **RTX 4090** (`batch_size=32`, `epochs=800`).

---

## Step-by-step on your Linux RTX 4090 PC

### 1. Clone the repo

```bash
git clone git@github.com:abarchin/aperture.git
cd aperture
```

### 2. Install build prerequisites (Ubuntu / Debian)

```bash
sudo apt-get update
sudo apt-get install -y build-essential cmake ninja-build espeak-ng python3-venv python3-dev curl git
```

Verify your GPU is visible:

```bash
nvidia-smi
```

### 3. Run training

```bash
./training/train.sh
```

What this does automatically:
1. Extracts `training/cortana-dataset.tar.gz` into `training/cortana-dataset/` (gitignored).
2. Clones `OHF-Voice/piper1-gpl`, installs training deps, and builds `monotonic_align` inside `training/work/` (gitignored).
3. Downloads the official English base checkpoint (`en_US-lessac-medium`, ~845 MB) so you warm-start instead of training from scratch.
4. Fine-tunes for **800 epochs** (~45 to 75 minutes on an RTX 4090).
5. Exports the final ONNX voice to:
   - `training/out/en_US-cortana-halo-medium.onnx`
   - `training/out/en_US-cortana-halo-medium.onnx.json`
   - `training/out/cortana_sample.wav` (test sample)

### 4. Tuning / testing earlier checkpoints (optional)

With a warm-start on 21.7 minutes of audio, Cortana's voice usually locks in around **300–600 epochs** and can start to overfit if pushed too far past 800–1,000 epochs.

- Override epochs or batch size anytime:
  ```bash
  EPOCHS=500 BATCH_SIZE=32 ./training/train.sh
  ```
- Export and listen to any intermediate checkpoint from `training/work/piper1-gpl/lightning_logs/version_*/checkpoints/`:
  ```bash
  source training/work/piper1-gpl/.venv/bin/activate
  python3 -m piper_tts.train.export_onnx \
    --checkpoint training/work/piper1-gpl/lightning_logs/version_0/checkpoints/epoch=400-step=....ckpt \
    --output-file training/out/cortana-e400.onnx

  echo "Chief, all systems are green." | python3 -m piper \
    --model training/out/cortana-e400.onnx \
    --config training/out/en_US-cortana-halo-medium.onnx.json \
    --output_file training/out/e400.wav
  ```

### 5. Bring the trained voice back into Aperture

Once you have an `.onnx` + `.onnx.json` pair that sounds great:
- Either copy both files back to your Mac (or upload them to a GitHub Release / Hugging Face repo),
- And tell your agent on either machine to wire `en_US-cortana-halo-medium.onnx` + `.onnx.json` into Aperture!
- Note: `training/work/`, `training/cortana-dataset/`, and `training/out/` are gitignored so temporary checkpoints won't bloat git history.
