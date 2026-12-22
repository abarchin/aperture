"""Built-in voice catalog, checksum-verified downloads, and Piper-to-Sherpa conversion."""

import hashlib
import json
import shutil
import tarfile
import tempfile
import urllib.request
import zipfile
from pathlib import Path

DEFAULT_VOICE = "glados"

VOICES = {
    "glados": {
        "kind": "sherpa_tar",
        "folder": "vits-piper-en_US-glados",
        "model": "en_US-glados.onnx",
        "url": "https://github.com/k2-fsa/sherpa-onnx/releases/download/tts-models/vits-piper-en_US-glados.tar.bz2",
        "sha256": "fa2b82a4984468081db8cebbaa7c0b1e008492ac2b4276d7f628d6141b6a2d1c",
        "description": "GLaDOS (Portal, US English)",
    },
    "jarvis": {
        "kind": "piper",
        "folder": "vits-piper-en_GB-jarvis-high",
        "model": "en_GB-jarvis-high.onnx",
        "onnx_url": "https://huggingface.co/vishalrao8/piper-jarvis-high/resolve/main/en_GB-jarvis-high.onnx",
        "onnx_sha256": "6cc4ace257f80b04e222ee669f7cd8285e3edbee3c31d40ae7a75f2b8a2a970a",
        "json_url": "https://huggingface.co/vishalrao8/piper-jarvis-high/resolve/main/en_GB-jarvis-high.onnx.json",
        "json_sha256": "8a9d54e6f67a4ee433bf35025d5ad50197ca459fcb4ec3a5b8f140492884dce0",
        "description": "J.A.R.V.I.S. (Iron Man, British English)",
    },
    "cortana": {
        "kind": "piper_zip",
        "folder": "vits-piper-en_US-cortana-medium",
        "model": "cortana.onnx",
        "url": "https://grace-central.net/Projects/piper/en_US-cortana-medium.zip",
        "sha256": "28df936123fa24f1dc67715815a9723dcdcbb81462ad99f75c4c61f7f101db2e",
        "onnx_member": "en_US-cortana-medium/cortana.onnx",
        "json_member": "en_US-cortana-medium/cortana.onnx.json",
        "description": "Cortana (Halo / Windows, US English)",
    },
}


def _encode_varint(value: int) -> bytes:
    out = bytearray()
    while value > 0x7F:
        out.append((value & 0x7F) | 0x80)
        value >>= 7
    out.append(value)
    return bytes(out)


def _encode_string_field(field_number: int, text: str) -> bytes:
    data = text.encode("utf-8")
    return _encode_varint((field_number << 3) | 2) + _encode_varint(len(data)) + data


def encode_onnx_metadata(metadata: dict[str, str]) -> bytes:
    """Encode ONNX ModelProto.metadata_props (repeated field 14) without external deps."""
    chunks = []
    for key, value in metadata.items():
        entry = _encode_string_field(1, str(key)) + _encode_string_field(2, str(value))
        chunks.append(_encode_varint((14 << 3) | 2) + _encode_varint(len(entry)) + entry)
    return b"".join(chunks)


def piper_tokens(config: dict) -> str:
    """Convert Piper phoneme_id_map into Sherpa-ONNX tokens.txt format."""
    mapping = config.get("phoneme_id_map") or {}
    lines = []
    for symbol, ids in sorted(mapping.items()):
        if ids:
            lines.append(f"{symbol} {ids[0]}")
    return "\n".join(lines) + "\n"


def piper_metadata(config: dict) -> dict[str, str]:
    espeak_voice = (config.get("espeak") or {}).get("voice") or "en-us"
    sample_rate = (config.get("audio") or {}).get("sample_rate") or 22050
    return {
        "model_type": "vits",
        "comment": "piper",
        "language": "English",
        "voice": str(espeak_voice),
        "has_espeak": "1",
        "n_speakers": str(config.get("num_speakers", 1)),
        "sample_rate": str(sample_rate),
    }


def _verify_sha256(path: Path, expected_sha256: str):
    with path.open("rb") as handle:
        digest = hashlib.file_digest(handle, "sha256").hexdigest()
    if digest != expected_sha256:
        path.unlink(missing_ok=True)
        raise RuntimeError(f"Checksum mismatch for {path.name}. The download was discarded.")


def _download_verified(url: str, dest: Path, expected_sha256: str):
    with (
        urllib.request.urlopen(url, timeout=180) as response,
        dest.open("wb") as handle,
    ):
        shutil.copyfileobj(response, handle)
    _verify_sha256(dest, expected_sha256)


def _finalize_piper_stage(stage: Path, onnx_path: Path, json_path: Path, marker: str):
    config = json.loads(json_path.read_text(encoding="utf-8"))
    # Append Sherpa-ONNX metadata directly to the ONNX protobuf wire stream.
    with onnx_path.open("ab") as handle:
        handle.write(encode_onnx_metadata(piper_metadata(config)))
    (stage / "tokens.txt").write_text(piper_tokens(config), encoding="utf-8")
    (stage / marker).touch()


def active_voice(home: Path) -> str:
    choice = home / "voice"
    if choice.is_file():
        name = choice.read_text(encoding="utf-8").strip().lower()
        if name in VOICES:
            return name
    return DEFAULT_VOICE


def set_voice(home: Path, name: str, archive_path: Path | None = None) -> str:
    name = name.strip().lower()
    if name not in VOICES:
        available = ", ".join(sorted(VOICES))
        raise ValueError(f"Unknown voice {name!r}. Available voices: {available}.")
    ensure_voice(home, name, archive_path=archive_path)
    (home / "voice").write_text(name + "\n", encoding="utf-8")
    return name


def voice_installed(home: Path, name: str) -> bool:
    spec = VOICES[name]
    digest = spec.get("sha256") or spec["onnx_sha256"]
    return (home / spec["folder"] / (".verified-" + digest)).is_file()


def espeak_data_dir(home: Path) -> Path:
    return home / VOICES[DEFAULT_VOICE]["folder"] / "espeak-ng-data"


def ensure_voice(
    home: Path, name: str = DEFAULT_VOICE, archive_path: Path | None = None
) -> Path:
    if name not in VOICES:
        available = ", ".join(sorted(VOICES))
        raise ValueError(f"Unknown voice {name!r}. Available voices: {available}.")
    spec = VOICES[name]
    target = home / spec["folder"]
    digest = spec.get("sha256") or spec["onnx_sha256"]
    marker = ".verified-" + digest
    if (target / marker).is_file():
        return target
    if target.exists():
        raise RuntimeError(f"Unverified voice files at {target}. Move them aside and retry.")

    if spec["kind"] == "sherpa_tar":
        with tempfile.TemporaryDirectory(dir=home) as temp:
            archive = Path(temp) / "voice.tar.bz2"
            if archive_path:
                shutil.copy2(archive_path, archive)
                _verify_sha256(archive, spec["sha256"])
            else:
                print(f"Downloading {spec['description']}…", flush=True)
                _download_verified(spec["url"], archive, spec["sha256"])
            with tarfile.open(archive, "r:bz2") as bundle:
                bundle.extractall(temp, filter="data")
            (Path(temp) / spec["folder"] / marker).touch()
            (Path(temp) / spec["folder"]).rename(target)
        return target

    # Piper voices reuse the shared espeak-ng-data installed with the default voice.
    if not espeak_data_dir(home).is_dir():
        ensure_voice(home, DEFAULT_VOICE)

    if spec["kind"] == "piper_zip":
        with tempfile.TemporaryDirectory(dir=home) as temp:
            archive = Path(temp) / "voice.zip"
            if archive_path:
                shutil.copy2(archive_path, archive)
                _verify_sha256(archive, spec["sha256"])
            else:
                print(f"Downloading {spec['description']}…", flush=True)
                _download_verified(spec["url"], archive, spec["sha256"])
            stage = Path(temp) / spec["folder"]
            stage.mkdir()
            onnx_path = stage / spec["model"]
            json_path = stage / (spec["model"] + ".json")
            with zipfile.ZipFile(archive) as bundle:
                with bundle.open(spec["onnx_member"]) as src, onnx_path.open("wb") as dst:
                    shutil.copyfileobj(src, dst)
                with bundle.open(spec["json_member"]) as src, json_path.open("wb") as dst:
                    shutil.copyfileobj(src, dst)
            _finalize_piper_stage(stage, onnx_path, json_path, marker)
            stage.rename(target)
        return target

    with tempfile.TemporaryDirectory(dir=home) as temp:
        stage = Path(temp) / spec["folder"]
        stage.mkdir()
        onnx_path = stage / spec["model"]
        json_path = stage / (spec["model"] + ".json")
        print(f"Downloading {spec['description']} (63 MB)…", flush=True)
        _download_verified(spec["json_url"], json_path, spec["json_sha256"])
        _download_verified(spec["onnx_url"], onnx_path, spec["onnx_sha256"])
        _finalize_piper_stage(stage, onnx_path, json_path, marker)
        stage.rename(target)
    return target


def voice_config(home: Path, name: str | None = None) -> dict:
    selected = name or active_voice(home)
    if selected not in VOICES:
        available = ", ".join(sorted(VOICES))
        raise ValueError(f"Unknown voice {selected!r}. Available voices: {available}.")
    spec = VOICES[selected]
    folder = home / spec["folder"]
    data_dir = folder / "espeak-ng-data"
    if not data_dir.is_dir():
        data_dir = espeak_data_dir(home)
    inference = {}
    json_path = folder / (spec["model"] + ".json")
    if json_path.is_file():
        inference = (json.loads(json_path.read_text(encoding="utf-8"))).get("inference") or {}
    return {
        "name": selected,
        "model": folder / spec["model"],
        "tokens": folder / "tokens.txt",
        "data_dir": data_dir,
        "noise_scale": float(inference.get("noise_scale", 0.667)),
        "noise_scale_w": float(inference.get("noise_w", 0.8)),
        "length_scale": float(inference.get("length_scale", 1.0)),
    }
