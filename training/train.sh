#!/usr/bin/env bash
set -euo pipefail

# Fine-tune a Piper VITS Halo: CE Cortana voice on a Linux NVIDIA GPU (tuned for RTX 4090).
# Usage:
#   ./training/train.sh
#   EPOCHS=500 BATCH_SIZE=32 ./training/train.sh

TRAIN_DIR="$(cd "$(dirname "$0")" && pwd)"
DATASET_TAR="$TRAIN_DIR/cortana-dataset.tar.gz"
DATASET_DIR="$TRAIN_DIR/cortana-dataset"
WORK_DIR="${WORK_DIR:-$TRAIN_DIR/work}"
OUT_DIR="${OUT_DIR:-$TRAIN_DIR/out}"

EPOCHS="${EPOCHS:-1000}"
BATCH_SIZE="${BATCH_SIZE:-32}"
TORCH_VERSION="${TORCH_VERSION:-2.10.0}"
BASE_CKPT_URL="https://huggingface.co/datasets/rhasspy/piper-checkpoints/resolve/main/en/en_US/lessac/medium/epoch%3D2164-step%3D1355540.ckpt"

echo "==> Checking prerequisites"
missing=()
for bin in git curl cmake ninja gcc; do
  command -v "$bin" >/dev/null 2>&1 || missing+=("$bin")
done
if [ "${#missing[@]}" -gt 0 ]; then
  echo "Missing required tools: ${missing[*]}"
  echo "Install build tools (gcc, cmake, ninja, git, curl) first."
  exit 1
fi

if command -v nvidia-smi >/dev/null 2>&1; then
  nvidia-smi --query-gpu=name,memory.total --format=csv,noheader
else
  echo "Warning: nvidia-smi not found. Training without a CUDA GPU will be very slow."
fi

mkdir -p "$WORK_DIR/cache" "$OUT_DIR"

if [ ! -f "$DATASET_DIR/metadata.csv" ]; then
  echo "==> Extracting dataset archive"
  mkdir -p "$DATASET_DIR"
  tar --no-same-owner -xzf "$DATASET_TAR" -C "$DATASET_DIR"
  find "$DATASET_DIR" -name '._*' -delete
fi

echo "==> Dataset ready: $(wc -l < "$DATASET_DIR/metadata.csv") utterances"

cd "$WORK_DIR"
if [ ! -d piper1-gpl ]; then
  echo "==> Cloning OHF-Voice/piper1-gpl"
  git clone https://github.com/OHF-Voice/piper1-gpl.git
fi

cd piper1-gpl
if [ ! -d .venv ]; then
  echo "==> Creating Python 3.12 training venv"
  if command -v uv >/dev/null 2>&1; then
    uv venv --python 3.12 --seed .venv
  else
    python3 -m venv .venv
  fi
fi
# shellcheck disable=SC1091
source .venv/bin/activate

echo "==> Installing training dependencies and building monotonic_align + espeakbridge"
if command -v uv >/dev/null 2>&1; then
  uv pip install -e '.[train]'
  uv pip install "torch==$TORCH_VERSION"
else
  python3 -m pip install --upgrade pip
  python3 -m pip install -e '.[train]'
  python3 -m pip install "torch==$TORCH_VERSION"
fi
./build_monotonic_align.sh
python3 setup.py build_ext --inplace

if [ ! -f "$WORK_DIR/base.ckpt" ]; then
  echo "==> Downloading base English checkpoint (en_US-lessac-medium, ~845 MB)"
  curl -fL --progress-bar -o "$WORK_DIR/base.ckpt" "$BASE_CKPT_URL"
fi

echo "==> Starting fine-tuning (epochs=$EPOCHS, batch_size=$BATCH_SIZE)"
echo "    Tip: monitor progress in another terminal with:"
echo "      source $WORK_DIR/piper1-gpl/.venv/bin/activate && tensorboard --logdir $WORK_DIR/piper1-gpl/lightning_logs"

python3 -u -m piper_tts.train fit \
  --data.voice_name "en_US-cortana-halo" \
  --data.csv_path "$DATASET_DIR/metadata.csv" \
  --data.audio_dir "$DATASET_DIR/wavs" \
  --model.sample_rate 22050 \
  --data.espeak_voice "en-us" \
  --data.cache_dir "$WORK_DIR/cache" \
  --data.config_path "$OUT_DIR/en_US-cortana-halo-medium.onnx.json" \
  --data.batch_size "$BATCH_SIZE" \
  --data.validation_split 0.05 \
  --data.num_test_examples 8 \
  --data.num_workers 4 \
  --data.trim_silence false \
  --data.length_bucketing true \
  --model.warmstart_ckpt "$WORK_DIR/base.ckpt" \
  --trainer.max_epochs "$EPOCHS" \
  --trainer.check_val_every_n_epoch 5 \
  --trainer.log_every_n_steps 10

LATEST_CKPT=$(ls -t lightning_logs/version_*/checkpoints/last.ckpt lightning_logs/version_*/checkpoints/*.ckpt 2>/dev/null | head -1)
echo "==> Exporting ONNX model from $LATEST_CKPT"
python3 -m piper_tts.train.export_onnx \
  --checkpoint "$LATEST_CKPT" \
  --output-file "$OUT_DIR/en_US-cortana-halo-medium.onnx"

echo "==> Rendering quick test sample"
echo "Chief, all systems are nominal. Forty-seven tests passed and we are ready for deployment." \
  | python3 -m piper \
      --model "$OUT_DIR/en_US-cortana-halo-medium.onnx" \
      --config "$OUT_DIR/en_US-cortana-halo-medium.onnx.json" \
      --output_file "$OUT_DIR/cortana_sample.wav" || true

echo ""
echo "================================================================"
echo "Training complete! Output files:"
ls -lh "$OUT_DIR"
echo "================================================================"
