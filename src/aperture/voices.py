"""Built-in voice catalog, checksum-verified downloads, and Piper-to-Sherpa conversion."""

import hashlib
import json
import os
import shutil
import subprocess
import tarfile
import tempfile
import urllib.error
import urllib.request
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
    "cortana": {
        "kind": "piper_tar",
        "folder": "vits-piper-en_US-cortana-halo",
        "model": "en_US-cortana-halo-medium.onnx",
        "url": "https://github.com/abarchin/aperture/releases/download/voices-v1/vits-piper-en_US-cortana-halo.tar.bz2",
        "gh_repo": "abarchin/aperture",
        "gh_tag": "voices-v1",
        "gh_asset": "vits-piper-en_US-cortana-halo.tar.bz2",
        "sha256": "5c07f99c07f0c6f71c3923f271dfbe200da450694836b63e80f366bf4b794bfb",
        "description": "Cortana (Halo: Combat Evolved, US English)",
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
    """Convert Piper phoneme_id_map into Sherpa-ONNX tokens.txt format.

    Sherpa-ONNX's Piper lexicon reader expects single-codepoint IPA symbols;
    multi-codepoint vowel clusters emitted by newer piper1-gpl configs are skipped.
    """
    mapping = config.get("phoneme_id_map") or {}
    lines = []
    for symbol, ids in sorted(mapping.items()):
        if ids and len(symbol) == 1:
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


def _file_sha256(path: Path) -> str:
    with path.open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


def _verify_sha256(path: Path, expected_sha256: str):
    if _file_sha256(path) != expected_sha256:
        path.unlink(missing_ok=True)
        raise RuntimeError(f"Checksum mismatch for {path.name}. The download was discarded.")


def _download_verified(url: str, dest: Path, expected_sha256: str, spec: dict | None = None):
    try:
        with (
            urllib.request.urlopen(url, timeout=180) as response,
            dest.open("wb") as handle,
        ):
            shutil.copyfileobj(response, handle)
    except urllib.error.HTTPError as error:
        if error.code not in (401, 403, 404) or not spec or not spec.get("gh_repo"):
            raise
        gh = shutil.which("gh")
        if not gh:
            raise RuntimeError(
                f"Cannot download {spec['description']} (HTTP {error.code}; private release). "
                "Install and authenticate `gh` (`gh auth login`), or pass `--from /path/to/model.onnx`."
            ) from error
        result = subprocess.run(
            [
                gh,
                "release",
                "download",
                spec["gh_tag"],
                "-R",
                spec["gh_repo"],
                "-p",
                spec["gh_asset"],
                "-O",
                str(dest),
            ],
            capture_output=True,
            text=True,
            timeout=180,
            check=False,
        )
        if result.returncode != 0:
            detail = (result.stderr or result.stdout).strip()
            raise RuntimeError(
                f"Failed to download {spec['description']} via gh: {detail or 'unknown error'}"
            ) from error
    _verify_sha256(dest, expected_sha256)


def _has_sherpa_metadata(onnx_path: Path) -> bool:
    size = onnx_path.stat().st_size
    with onnx_path.open("rb") as handle:
        handle.seek(max(0, size - 8192))
        tail = handle.read()
    return b"model_type" in tail and b"has_espeak" in tail


def _finalize_piper_stage(stage: Path, onnx_path: Path, json_path: Path, marker: str):
    config = json.loads(json_path.read_text(encoding="utf-8"))
    if not _has_sherpa_metadata(onnx_path):
        # Append Sherpa-ONNX metadata directly to the ONNX protobuf wire stream.
        with onnx_path.open("ab") as handle:
            handle.write(encode_onnx_metadata(piper_metadata(config)))
    (stage / "tokens.txt").write_text(piper_tokens(config), encoding="utf-8")
    (stage / marker).touch()


def _swap_dir(stage: Path, target: Path):
    if not target.exists():
        stage.rename(target)
        return
    backup = target.with_name(f".{target.name}.old")
    if backup.exists():
        shutil.rmtree(backup)
    target.rename(backup)
    try:
        stage.rename(target)
    except Exception:
        if not target.exists() and backup.exists():
            backup.rename(target)
        raise
    shutil.rmtree(backup, ignore_errors=True)


def _resolve_local_piper_files(spec: dict, source_path: Path) -> tuple[Path, Path]:
    source = Path(source_path).expanduser().resolve()
    if source.is_dir():
        candidate = source / spec["model"]
        if candidate.is_file():
            onnx_src = candidate
        else:
            matches = sorted(source.glob("*.onnx"))
            if len(matches) != 1:
                raise RuntimeError(
                    f"Expected {spec['model']} (or a single .onnx file) inside {source}."
                )
            onnx_src = matches[0]
    elif source.is_file() and source.suffix == ".onnx":
        onnx_src = source
    else:
        raise RuntimeError(f"Expected a Piper .onnx model file or directory, got: {source}")

    json_src = Path(str(onnx_src) + ".json")
    if not json_src.is_file():
        raise RuntimeError(f"Missing Piper config JSON alongside model: {json_src}")
    return onnx_src, json_src


def discover_local_model(name: str) -> Path | None:
    """Locate a locally trained voice model in env override, repo checkout, or CWD."""
    spec = VOICES.get(name)
    if not spec or spec["kind"] != "piper_tar":
        return None
    env_key = f"APERTURE_{name.upper()}_MODEL"
    if os.environ.get(env_key):
        candidate = Path(os.environ[env_key]).expanduser().resolve()
        if candidate.exists():
            return candidate
    model_name = spec["model"]
    candidates = [
        Path(__file__).resolve().parents[2] / "training" / "out" / model_name,
        Path.cwd() / "training" / "out" / model_name,
    ]
    for candidate in candidates:
        if candidate.is_file() and Path(str(candidate) + ".json").is_file():
            return candidate
    return None


def active_voice(home: Path) -> str:
    choice = home / "voice"
    if choice.is_file():
        name = choice.read_text(encoding="utf-8").strip().lower()
        if name in VOICES and voice_installed(home, name):
            return name
    return DEFAULT_VOICE


def set_voice(home: Path, name: str, source_path: Path | None = None) -> str:
    name = name.strip().lower()
    if name not in VOICES:
        available = ", ".join(sorted(VOICES))
        raise ValueError(f"Unknown voice {name!r}. Available voices: {available}.")
    ensure_voice(home, name, source_path=source_path)
    (home / "voice").write_text(name + "\n", encoding="utf-8")
    return name


def voice_installed(home: Path, name: str) -> bool:
    if name not in VOICES:
        return False
    spec = VOICES[name]
    folder = home / spec["folder"]
    if spec["kind"] == "sherpa_tar":
        return (folder / (".verified-" + spec["sha256"])).is_file()
    return (
        (folder / spec["model"]).is_file()
        and (folder / "tokens.txt").is_file()
        and any(folder.glob(".verified-*"))
    )


def espeak_data_dir(home: Path) -> Path:
    return home / VOICES[DEFAULT_VOICE]["folder"] / "espeak-ng-data"


def ensure_voice(
    home: Path, name: str = DEFAULT_VOICE, source_path: Path | None = None
) -> Path:
    if name not in VOICES:
        available = ", ".join(sorted(VOICES))
        raise ValueError(f"Unknown voice {name!r}. Available voices: {available}.")
    spec = VOICES[name]
    target = home / spec["folder"]

    if source_path is None and voice_installed(home, name):
        return target

    if spec["kind"] == "sherpa_tar":
        marker = ".verified-" + spec["sha256"]
        if target.exists() and source_path is None:
            raise RuntimeError(
                f"Unverified voice files at {target}. Move them aside and retry."
            )
        with tempfile.TemporaryDirectory(dir=home) as temp:
            archive = Path(temp) / "voice.tar.bz2"
            if source_path:
                shutil.copy2(source_path, archive)
                _verify_sha256(archive, spec["sha256"])
            else:
                print(f"Downloading {spec['description']}…", flush=True)
                _download_verified(spec["url"], archive, spec["sha256"])
            with tarfile.open(archive, "r:bz2") as bundle:
                bundle.extractall(temp, filter="data")
            stage = Path(temp) / spec["folder"]
            (stage / marker).touch()
            _swap_dir(stage, target)
        return target

    # Piper voices reuse the shared espeak-ng-data installed with the default voice.
    if not espeak_data_dir(home).is_dir():
        ensure_voice(home, DEFAULT_VOICE)

    if source_path is not None:
        resolved = Path(source_path).expanduser().resolve()
        if resolved.is_file() and resolved.name.endswith((".tar.bz2", ".tar.gz", ".tgz")):
            return _install_piper_tar(home, spec, target, resolved, verify_release=False)
        return _install_piper_local(home, spec, target, resolved)

    return _install_piper_tar(home, spec, target, None, verify_release=True)


def _install_piper_local(home: Path, spec: dict, target: Path, source_path: Path) -> Path:
    onnx_src, json_src = _resolve_local_piper_files(spec, source_path)
    marker = ".verified-" + _file_sha256(onnx_src)
    with tempfile.TemporaryDirectory(dir=home) as temp:
        stage = Path(temp) / spec["folder"]
        stage.mkdir()
        onnx_dst = stage / spec["model"]
        json_dst = stage / (spec["model"] + ".json")
        shutil.copy2(onnx_src, onnx_dst)
        shutil.copy2(json_src, json_dst)
        _finalize_piper_stage(stage, onnx_dst, json_dst, marker)
        _swap_dir(stage, target)
    return target


def _install_piper_tar(
    home: Path,
    spec: dict,
    target: Path,
    source_path: Path | None,
    *,
    verify_release: bool,
) -> Path:
    with tempfile.TemporaryDirectory(dir=home) as temp:
        archive = Path(temp) / "voice.tar.bz2"
        if source_path is not None:
            shutil.copy2(source_path, archive)
            if verify_release and spec.get("sha256"):
                _verify_sha256(archive, spec["sha256"])
        else:
            print(f"Downloading {spec['description']}…", flush=True)
            _download_verified(spec["url"], archive, spec["sha256"], spec=spec)
        archive_digest = spec["sha256"] if verify_release else _file_sha256(archive)
        marker = ".verified-" + archive_digest
        extract_dir = Path(temp) / "extracted"
        extract_dir.mkdir()
        with tarfile.open(archive, "r:*") as bundle:
            bundle.extractall(extract_dir, filter="data")
        onnx_matches = sorted(extract_dir.rglob("*.onnx"))
        if not onnx_matches:
            raise RuntimeError("Archive is missing a .onnx voice model.")
        onnx_src = onnx_matches[0]
        json_src = Path(str(onnx_src) + ".json")
        if not json_src.is_file():
            raise RuntimeError(f"Archive is missing {json_src.name}.")
        stage = Path(temp) / spec["folder"]
        stage.mkdir()
        onnx_dst = stage / spec["model"]
        json_dst = stage / (spec["model"] + ".json")
        shutil.copy2(onnx_src, onnx_dst)
        shutil.copy2(json_src, json_dst)
        _finalize_piper_stage(stage, onnx_dst, json_dst, marker)
        _swap_dir(stage, target)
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
