#!/usr/bin/env python3
"""bench24.py - reproduce the 24-run benchmark from the article.

Four speech files x six noise conditions, scored with pystoi.
Writes results.json with per-run dSTOI (alpha=1.0).

Usage:
    python tools/bench24.py --voices DIR --out DIR
        DIR must contain calm_m.wav casual_m.wav bright_f.wav casual_f.wav
        (or pass --mapping name=path name=path to override)

Requires: pip install speech-denoise pystoi librosa soundfile numpy
The denoiser is the PyPI package, not a local copy - same algorithm as v2.2.1.
"""
import argparse, json, os, subprocess, sys, tempfile

import numpy as np
import soundfile as sf
import librosa
from pystoi import stoi

SR = 16000
VOICES = ["calm_m", "casual_m", "bright_f", "casual_f"]

CONDITIONS = [
    ("hum_5dB", "hum", 5),
    ("white_5dB", "white", 5),
    ("fan_5dB", "fan", 5),
    ("hiss_5dB", "hiss", 5),
    ("codec_15dB", "codec", 15),
    ("reverb_0.6s", "reverb", 0),
]


def load16k(path, dur=4.0):
    y, sr = librosa.load(path, sr=SR, mono=True, duration=dur)
    if len(y) < SR * 2:
        y = np.tile(y, int(np.ceil(SR * 2 / max(len(y), 1))))
    y = y[: int(SR * dur)]
    return y / (np.max(np.abs(y)) + 1e-9)


def rms(x):
    return float(np.sqrt(np.mean(x ** 2)))


def mix_at_snr(speech, noise, snr_db):
    s, n = rms(speech), rms(noise)
    if n < 1e-9:
        return speech.copy()
    target_n = s / (10 ** (snr_db / 20))
    return speech + noise * (target_n / n)


def gen_noise(kind, n, sr=SR):
    rng = np.random.default_rng(11)
    t = np.arange(n) / sr
    if kind == "hum":
        return (0.6 * np.sin(2 * np.pi * 50 * t)
                + 0.3 * np.sin(2 * np.pi * 150 * t)
                + 0.15 * np.sin(2 * np.pi * 250 * t)
                + rng.normal(0, 0.05, n))
    if kind == "white":
        return rng.normal(0, 1, n)
    if kind == "fan":
        w = rng.normal(0, 1, n)
        lo = np.convolve(w, np.ones(64) / 64, mode="same")
        return lo * (1 + 0.3 * np.sin(2 * np.pi * 12 * t))
    if kind == "hiss":
        w = rng.normal(0, 1, n)
        return np.diff(np.concatenate([[0], w])) * 0.5
    if kind == "codec":
        w = rng.normal(0, 0.3, n)
        return np.round(w * 12) / 12
    return rng.normal(0, 1, n)


def make_reverb(x, sr=SR, rt=0.6):
    rng = np.random.default_rng(3)
    n = int(sr * rt)
    ir = rng.normal(0, 1, n) * np.exp(-6.9 * np.arange(n) / n)
    ir[0] = 1.0
    ir /= np.sqrt(np.sum(ir ** 2))
    wet = np.convolve(x, ir, mode="full")[: len(x)]
    y = 0.4 * x + 0.6 * wet
    return y / (np.max(np.abs(y)) + 1e-9)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--voices", required=True, help="dir with the four wav files")
    ap.add_argument("--out", required=True, help="output dir for results.json and wavs")
    args = ap.parse_args()
    os.makedirs(args.out, exist_ok=True)

    paths = {}
    for v in VOICES:
        p = os.path.join(args.voices, v + ".wav")
        if not os.path.exists(p):
            sys.exit(f"missing {p}")
        paths[v] = p

    # denoise via the installed package CLI (same algorithm as PyPI v2.2.1)
    from speech_denoise.core import denoise

    rows = []
    for vname in VOICES:
        clean = load16k(paths[vname])
        for cname, kind, snr in CONDITIONS:
            if kind == "reverb":
                noisy = make_reverb(clean)
            else:
                noisy = mix_at_snr(clean, gen_noise(kind, len(clean)), snr)
            noisy = noisy / (np.max(np.abs(noisy)) + 1e-9)

            tag = f"{vname}_{cname}"
            src = os.path.join(args.out, tag + "_in.wav")
            dst = os.path.join(args.out, tag + "_out.wav")
            sf.write(src, noisy.astype(np.float32), SR)

            ya, _ = sf.read(src)
            y, _info = denoise(np.array(ya, dtype=np.float64), SR)
            sf.write(dst, np.asarray(y, dtype=np.float32), SR)

            n = min(len(clean), len(noisy), len(y))
            s0 = float(stoi(clean[:n], noisy[:n], SR, extended=False))
            s1 = float(stoi(clean[:n], np.asarray(y[:n], dtype=np.float64), SR, extended=False))
            d = s1 - s0
            rows.append({"voice": vname, "cond": cname, "stoi_1.0": d})
            print(f"{vname:10s} {cname:12s} {d:+.4f}")

    out = os.path.join(args.out, "results.json")
    with open(out, "w", encoding="utf-8") as f:
        json.dump(rows, f, indent=1)
    vals = [r["stoi_1.0"] for r in rows]
    print(f"\n{sum(1 for v in vals if v>0)} improved / {sum(1 for v in vals if v<0)} worse")
    print(f"worst {min(vals):+.4f} best {max(vals):+.4f} mean {sum(vals)/len(vals):+.4f}")
    print("written:", out)


if __name__ == "__main__":
    main()
