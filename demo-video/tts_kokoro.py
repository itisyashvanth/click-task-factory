"""Speak narration lines with Kokoro (open-source neural TTS, runs locally).

Usage: .tts/bin/python tts_kokoro.py VOICE SPEED IN.json OUT_DIR
IN.json is a list of {"id": ..., "text": ...}; writes OUT_DIR/<id>.raw.wav (mono, 44.1 kHz, 16-bit).
"""
import json
import sys
from pathlib import Path

import numpy as np
import soundfile as sf
from kokoro_onnx import Kokoro

HERE = Path(__file__).resolve().parent
voice, speed, src, out = sys.argv[1], float(sys.argv[2]), Path(sys.argv[3]), Path(sys.argv[4])
out.mkdir(parents=True, exist_ok=True)
tts = Kokoro(str(HERE / "tts-models/kokoro-v1.0.int8.onnx"), str(HERE / "tts-models/voices-v1.0.bin"))

for item in json.loads(src.read_text()):
    samples, sr = tts.create(item["text"], voice=voice, speed=speed, lang=item.get("lang", "en-us"))
    x = np.asarray(samples, dtype=np.float64)
    # resample to 44.1 kHz (band-limited enough for speech at 24 kHz source)
    n = int(round(len(x) * 44100 / sr))
    y = np.interp(np.linspace(0, len(x) - 1, n), np.arange(len(x)), x)
    sf.write(out / f"{item['id']}.raw.wav", y.astype(np.float32), 44100, subtype="PCM_16")
    print(item["id"], f"{n / 44100:.2f}s", flush=True)
