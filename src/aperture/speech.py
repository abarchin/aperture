"""Text preparation and CPU synthesis. No dependencies on a particular player."""

import re
import textwrap
import wave
from pathlib import Path

from voices import VOICES, voice_config

VOICE = VOICES["glados"]["folder"]
URL = re.compile(r"(?i)\b(?:https?://|www\.)[^\s<>]+")


def spoken_text(markdown: str) -> str:
    from markdown_it import MarkdownIt

    paragraphs = []
    table = False
    for block in (
        MarkdownIt("commonmark").enable(["table", "strikethrough"]).parse(markdown)
    ):
        if block.type in ("table_open", "table_close"):
            table = block.type == "table_open"
        if block.type != "inline" or table:
            continue
        words = []
        for token in block.children:
            if token.type in ("text", "code_inline"):
                words.append(token.content)
            elif token.type in ("softbreak", "hardbreak"):
                words.append(" ")
        text = URL.sub(" ", "".join(words))
        text = " ".join(text.split())
        if any(c.isalnum() for c in text):
            paragraphs.append(
                text if text.endswith((".", "!", "?", ":")) else text + "."
            )
    return " ".join(paragraphs)


def chunks(text: str, limit: int = 250):
    """Bound inference latency even for a long paragraph without punctuation."""
    current = ""
    for sentence in re.split(r"(?<=[.!?])\s+", text):
        for part in textwrap.wrap(sentence, width=limit, break_on_hyphens=False):
            if current and len(current) + len(part) >= limit:
                yield current
                current = ""
            current = f"{current} {part}".strip()
    if current:
        yield current


def synthesize(home: Path, text: str, voice: str | None = None):
    """Yield (sample rate, PCM16 bytes) for each part of the answer."""
    import numpy as np
    import sherpa_onnx as sh

    cfg = voice_config(home, voice)
    vits = sh.OfflineTtsVitsModelConfig(
        model=str(cfg["model"]),
        tokens=str(cfg["tokens"]),
        data_dir=str(cfg["data_dir"]),
        noise_scale=cfg["noise_scale"],
        noise_scale_w=cfg["noise_scale_w"],
        length_scale=cfg["length_scale"],
    )
    config = sh.OfflineTtsConfig(
        model=sh.OfflineTtsModelConfig(vits=vits, num_threads=2, provider="cpu")
    )
    if not config.validate():
        raise RuntimeError(
            f"Voice files for {cfg['name']!r} are missing or invalid. Run `aperture voice {cfg['name']}`."
        )
    engine = sh.OfflineTts(config)
    for part in chunks(text):
        audio = engine.generate(part, sid=0, speed=1.0)
        if len(audio.samples):
            pcm = (np.clip(audio.samples, -1, 1) * 32767).astype("<i2")
            yield audio.sample_rate, pcm.tobytes()


def write_wav(path: Path, parts):
    first = next(parts, None)
    if first is None:
        raise ValueError("No speakable audio")
    rate, pcm = first
    with wave.open(str(path), "wb") as out:
        out.setparams((1, 2, rate, 0, "NONE", "not compressed"))
        out.writeframesraw(pcm)
        for _, pcm in parts:
            out.writeframesraw(pcm)
