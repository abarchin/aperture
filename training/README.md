# Training Halo: CE Cortana on Linux (RTX 4090)

Everything needed to reproduce or further fine-tune the custom **Halo: Combat Evolved Cortana** Piper VITS voice is bundled in this folder.

> **Pre-trained model ready:** You do **not** need to retrain to use Cortana in Aperture — the trained model (`epoch=909`, `val_mel=0.3884`, UTMOS22 `4.241`, Calm inference preset `noise_scale=0.38`, `noise_w=0.48`) is published on the [`voices-v1` GitHub Release](https://github.com/abarchin/aperture/releases/tag/voices-v1) and installs automatically via `aperture voice cortana`.

## What's bundled here

- `cortana-dataset.tar.gz` (45 MB):
  - **386 studio-clean clips** (`wavs/cortana_0001.wav` – `cortana_0386.wav`, 21.7 minutes total) extracted from *Over 300 Cortana Quotes from Halo: Combat Evolved* (`00:00–23:50`, excluding the noisy last 4 minutes).
  - **22,050 Hz, 16-bit mono PCM**, RMS-normalized (`-18 dBFS`, `-1.5 dBFS` peak ceiling) with clean 120 ms edge padding.
  - **`metadata.csv`** — all 386 clips transcribed with Whisper Large v3 Turbo, audited, numbers spelled out, pipe-delimited (`filename|transcript`).
  - **`best_reference_clips/`** — 3 clean 7–9 s calm clips for reference or zero-shot experiments.
- `train.sh` — automated fine-tuning + ONNX export script tuned for an **RTX 4090** (`batch_size=32`, `epochs=1000`, `torch==2.10.0`, length bucketing enabled).

## Retraining on a Linux NVIDIA GPU

### 1. Build prerequisites

Only `git`, `curl`, `gcc`, `cmake`, `ninja`, and `uv` (or Python 3.12) are required — `OHF-Voice/piper1-gpl` builds `espeak-ng` from source via CMake automatically.

```bash
# Ubuntu / Debian
sudo apt-get update && sudo apt-get install -y build-essential cmake ninja-build curl git

# Arch / CachyOS
sudo pacman -S --needed base-devel cmake ninja curl git
```

### 2. Run training

```bash
./training/train.sh
```

What `train.sh` does:
1. Extracts `training/cortana-dataset.tar.gz` into `training/cortana-dataset/` (gitignored).
2. Clones `OHF-Voice/piper1-gpl`, creates a Python 3.12 venv (`torch==2.10.0` to retain TorchScript support required by VITS and `export_onnx`), and compiles `monotonic_align` + `espeakbridge` inside `training/work/` (gitignored).
3. Downloads the official English base checkpoint (`en_US-lessac-medium`, ~807 MB) for warm-start fine-tuning.
4. Fine-tunes for **1,000 epochs** (~45 minutes on an RTX 4090) with cosine/exponential LR annealing to `0.05x`.
5. Exports the ONNX model to `training/out/en_US-cortana-halo-medium.onnx` + `.onnx.json`.

Override hyperparameters anytime:

```bash
EPOCHS=800 BATCH_SIZE=32 ./training/train.sh
```

### 3. Test your locally trained model in Aperture

```bash
aperture voice cortana --from training/out/en_US-cortana-halo-medium.onnx
```
