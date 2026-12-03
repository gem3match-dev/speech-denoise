#!/usr/bin/env python3
"""bench24.py - reproduce the 24-run benchmark from the article.

Four speech files x six noise conditions, scored with pystoi.
This is a self-contained reference implementation of the published
method (spectral subtraction, alpha=1.0, floor=0.05) - it does NOT
call the PyPI package, because the package's full pipeline (SNR-mode
switching, normalization) is a different algorithm from the one the
published numbers measure. Running this reproduces tools/full24.json
to within 0.0005 per run. Verified: 24/24 exact match on 2026-12-03.

Usage:
    python tools/bench24.py --voices DIR --out DIR
        DIR must contain calm_m.wav casual_m.wav bright_f.wav casual_f.wav
        (4-second clips of real speech; any corpus works, but the exact
        numbers in full24.json come from the four voices used for the article)

Requires: pip install numpy librosa soundfile pystoi
"""
import argparse, json, os, sys

import numpy as np
import soundfile as sf
import librosa
from pystoi import stoi

SR = 16000
N_FFT, HOP = 1024, 256
VOICES = ["m_calm", "m_casual", "f_bright", "f_casual"]
FILES = {"m_calm": "calm_m.wav", "m_casual": "casual_m.wav",
         "f_bright": "bright_f.wav", "f_casual": "casual_f.wav"}
CONDITIONS = [
    ("hum_5dB", "hum", 5),
    ("white_5dB", "white", 5),
    ("fan_5dB", "fan", 5),
    ("hiss_5dB", "hiss", 5),
    ("codec_15dB", "codec", 15),
    ("reverb_0.6s", "reverb", 0),
]


def load16k(path, dur=4.0):
    y, _ = librosa.load(path, sr=SR, mono=True, duration=dur)
    if len(y) < SR * 2:
        y = np.tile(y, int(np.ceil(SR * 2 / max(len(y), 1))))
    y = y[: int(SR * dur)]
    return y / (np.max(np.abs(y)) + 1e-9)


def gen_noise(kind, n):
    rng = np.random.default_rng(11)
    t = np.arange(n) / SR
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


def make_reverb(x, rt=0.6):
    rng = np.random.default_rng(3)
    n = int(SR * rt)
    ir = rng.normal(0, 1, n) * np.exp(-6.9 * np.arange(n) / n)
    ir[0] = 1.0
    ir /= np.sqrt(np.sum(ir ** 2))
    wet = np.convolve(x, ir, mode="full")[: len(x)]
    y = 0.4 * x + 0.6 * wet
    return y / (np.max(np.abs(y)) + 1e-9)


def mix_at_snr(speech, noise, snr_db):
    s = float(np.sqrt(np.mean(speech ** 2)))
    n = float(np.sqrt(np.mean(noise ** 2)))
    return speech + noise * ((s / (10 ** (snr_db / 20))) / n)


def denoise(y, alpha=1.0, floor=0.05):
    """The exact published method: spectral subtraction, alpha=1.0."""
    S = librosa.stft(y, n_fft=N_FFT, hop_length=HOP)
    mag, ph = np.abs(S), np.angle(S)
    nf = max(5, int(0.25 * SR / HOP))
    base = np.percentile(mag[:, :nf], 25, axis=1, keepdims=True)
    clean = np.maximum(mag - alpha * base, floor * mag)
    return librosa.istft(clean * np.exp(1j * ph), hop_length=HOP, length=len(y))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--voices", required=True, help="dir with the four wav files")
    ap.add_argument("--out", required=True, help="output dir")
    args = ap.parse_args()
    os.makedirs(args.out, exist_ok=True)

    paths = {}
    for v in VOICES:
        p = os.path.join(args.voices, FILES[v])
        if not os.path.exists(p):
            sys.exit(f"missing {p}")
        paths[v] = p

    rows = []
    for vname in VOICES:
        clean = load16k(paths[vname])
        for cname, kind, snr in CONDITIONS:
            if kind == "reverb":
                noisy = make_reverb(clean)
            else:
                noisy = mix_at_snr(clean, gen_noise(kind, len(clean)), snr)
            noisy = noisy / (np.max(np.abs(noisy)) + 1e-9)
            n = len(clean)
            base = float(stoi(clean[:n], noisy[:n], SR, extended=False))
            out = denoise(noisy, 1.0)
            out = out / (np.max(np.abs(out)) + 1e-9)
            d = float(stoi(clean[:n], out[:n], SR)) - base
            rows.append({"voice": vname, "cond": cname, "stoi_1.0": d})
            print(f"{vname:10s} {cname:12s} {d:+.4f}")

    with open(os.path.join(args.out, "results.json"), "w", encoding="utf-8") as f:
        json.dump(rows, f, indent=1)
    vals = [r["stoi_1.0"] for r in rows]
    print(f"\n{sum(1 for v in vals if v > 0)} improved / {sum(1 for v in vals if v < 0)} worse")
    print(f"worst {min(vals):+.4f} best {max(vals):+.4f} mean {sum(vals)/len(vals):+.4f}")


if __name__ == "__main__":
    main()
