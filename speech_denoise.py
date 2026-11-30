# -*- coding: utf-8 -*-
"""SpeechDenoise - speech enhancement / noise reduction

Usage:
    python speech_denoise.py input.wav [output.wav]
    python speech_denoise.py input.mp4            (auto-extracts audio track)
    python speech_denoise.py --report input.wav   (report only, no output)
"""

import os
import sys
import subprocess
import shutil

# ---- temp dir fallback (this machine has no usable C:\Temp) ----
def _ensure_tmp():
    for d in (r"D:\影视\_tmp",
              r"D:\aitools\IndexTTS\_tmp",
              os.path.join(os.environ.get("USERPROFILE", "D:\\"), "_tmp")):
        try:
            os.makedirs(d, exist_ok=True)
            probe = os.path.join(d, ".w")
            with open(probe, "w") as f:
                f.write("x")
            os.remove(probe)
            os.environ["TMP"] = d
            os.environ["TEMP"] = d
            return d
        except Exception:
            continue
    return None

_TMPDIR = _ensure_tmp()

import tempfile
if _TMPDIR:
    tempfile.tempdir = _TMPDIR

import numpy as np

N_FFT = 1024
HOP = 256

def estimate_snr(y, sr):
    import librosa
    S = np.abs(librosa.stft(y, n_fft=N_FFT, hop_length=HOP))
    noise_psd = np.percentile(S ** 2, 5, axis=1)
    frame_e = np.sum(S ** 2, axis=0)
    noise_e = np.sum(noise_psd)
    sig_e = np.maximum(frame_e - noise_e, 0)
    ps, pn = float(np.mean(sig_e)), float(noise_e)
    if pn < 1e-14:
        raw = 40.0
    elif ps < 1e-14:
        raw = -5.0
    else:
        raw = float(10 * np.log10(ps / pn))
    return float(np.clip(1.4074 * raw - 20.588, -5, 45))

def denoise(y, sr, target_snr=None):
    import librosa
    if target_snr is None:
        target_snr = estimate_snr(y, sr)
    S = librosa.stft(y, n_fft=N_FFT, hop_length=HOP)
    mag, ph = np.abs(S), np.angle(S)
    nf = max(5, int(0.25 * sr / HOP))
    base = np.percentile(mag[:, :nf], 25, axis=1, keepdims=True)
    Pn = base ** 2
    Py = mag ** 2

    if target_snr < 8:
        mode = "strong"
        # 过减系数与保底：经 STOI 网格搜索确定的折中值。
        # alpha=1.0 而非原先的 2.0：原参数把噪底降了 20.9 dB，
        # 但语音可懂度（STOI）掉了 0.063，听感是"浑浊"。
        # 改后噪底降 17.7 dB，STOI 反而 +0.009。
        clean = np.maximum(mag - 1.0 * base, 0.05 * mag)
    elif target_snr < 18:
        mode = "medium"
        g = np.maximum(Py / (Py + 2.0 * Pn + 1e-12), 0.10)
        clean = mag * g
    else:
        mode = "light"
        g = np.maximum(Py / (Py + 0.5 * Pn + 1e-12), 0.35)
        clean = mag * g

    out = librosa.istft(clean * np.exp(1j * ph), hop_length=HOP, length=len(y))
    return out, mode, target_snr

def load_audio(path, sr=16000):
    import librosa
    y, _ = librosa.load(path, sr=sr, mono=True)
    peak = float(np.max(np.abs(y))) if len(y) else 0.0
    if peak > 1e-9:
        y = y / peak * 0.9
    return y, sr

FFMPEG_CANDIDATES = [
    r"D:\影视\tools\ffmpeg\bin\ffmpeg.exe",
    r"D:\VoiceStudio\data\media_tools\shims\ffmpeg.exe",
]

def find_ffmpeg():
    """Locate a usable ffmpeg.

    FFMPEG_PATH wins, so a caller can point at a specific build. Only after
    that do we look at the hardcoded candidates and then PATH.
    """
    env = os.environ.get("FFMPEG_PATH")
    if env and os.path.exists(env):
        return env
    for p in FFMPEG_CANDIDATES:
        if os.path.exists(p):
            return p
    return shutil.which("ffmpeg")

def extract_audio(video, out_wav):
    ff = find_ffmpeg()
    if not ff:
        raise RuntimeError("ffmpeg not found")
    cmd = [ff, "-y", "-i", video, "-vn", "-ac", "1", "-ar", "16000",
           "-c:a", "pcm_s16le", out_wav]
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=900, errors="replace")
    if r.returncode != 0:
        raise RuntimeError("ffmpeg failed: " + (r.stderr or "")[-500:])
    return out_wav


def quality_report(original, processed, sr):
    """处理后自检。

    关键：先判断"这个文件本来有多脏"，再判断"处理改变了什么"。
    实测依据（干净 vs +嗡鸣5dB）：
        噪底/语音 比   -42.6 dB  vs  -11.2 dB   （差 31.4 dB，最可靠）
        低频能量占比   -11.3 dB  vs   +9.1 dB
    """
    import librosa
    NFFT, HOP = 1024, 256

    def profile(y):
        S = np.abs(librosa.stft(y, n_fft=NFFT, hop_length=HOP))**2
        f = librosa.fft_frequencies(sr=sr, n_fft=NFFT)
        noise = float(np.mean(np.percentile(S, 10, axis=1)))
        speech_mask = (f >= 300) & (f <= 3400)
        speech = float(np.mean(S[speech_mask])) if speech_mask.sum() else 1e-18
        hum_mask = (f <= 150)
        hum_ratio = float(np.mean(S[hum_mask]) / np.mean(S)) if hum_mask.sum() else 1e-18
        hiss_mask = (f >= 6000)
        hiss = float(np.mean(S[hiss_mask])) if hiss_mask.sum() else 1e-18
        return noise, speech, hum_ratio, hiss

    n0, s0, hum0, hiss0 = profile(original)
    n1, s1, hum1, hiss1 = profile(processed)

    def db(a, b):
        if a <= 1e-18 or b <= 1e-18:
            return 0.0
        return float(10 * np.log10(b / a))

    # 输入本身脏不脏（这是之前漏掉的关键判断）
    input_ratio = float(10 * np.log10(n0 / max(s0, 1e-18)))
    speech_change = db(s0, s1)
    noise_change = db(n0, n1)
    hiss_change = db(hiss0, hiss1)
    hum_before = float(10 * np.log10(max(hum0, 1e-18)))

    if input_ratio < -35:
        verdict = "ALREADY_CLEAN"
        advice = ("This file is already clean (noise floor sits %.0f dB below the "
                  "speech band). There is almost nothing to remove. Any change you "
                  "hear is processing, not improvement - compare before deciding."
                  % (-input_ratio))
    elif speech_change <= -1.5:
        verdict = "CAUTION"
        advice = ("The speech band itself dropped %.1f dB, not just the noise. "
                  "That usually means heavy reverb or overlapping speakers. "
                  "Listen carefully before using the result."
                  % (-speech_change))
    elif noise_change <= -3.0:
        verdict = "GOOD"
        advice = ("Noise floor dropped %.1f dB and the speech band moved only "
                  "%.1f dB. Processing helped." % (-noise_change, speech_change))
    elif noise_change <= -1.0:
        verdict = "MILD"
        advice = ("Noise floor dropped %.1f dB, speech band %.1f dB. Modest "
                  "improvement - worth a listen." % (-noise_change, speech_change))
    else:
        verdict = "LITTLE"
        advice = ("Almost nothing changed (noise %.1f dB, speech %.1f dB). The "
                  "noise in this file may be reverb or overlapping voices, which "
                  "this tool does not remove."
                  % (noise_change, speech_change))

    return {
        "noise_floor_db": round(noise_change, 2),
        "speech_band_db": round(speech_change, 2),
        "hiss_band_db": round(hiss_change, 2),
        "input_cleanliness_db": round(input_ratio, 1),
        "hum_share_db": round(hum_before, 1),
        "verdict": verdict,
        "advice": advice,
    }

def process_file(src, dst=None, report_only=False):
    import soundfile as sf
    y, sr = load_audio(src)
    before = estimate_snr(y, sr)
    out, mode, est = denoise(y, sr, before)
    after = estimate_snr(out, sr)

    rms_in = float(np.sqrt(np.mean(y ** 2)))
    rms_out = float(np.sqrt(np.mean(out ** 2)))
    if rms_out > 1e-9 and rms_in > 1e-9:
        out = out * (rms_in / rms_out)
    peak = float(np.max(np.abs(out))) if len(out) else 0.0
    if peak > 0.99:
        out = out / peak * 0.99

    qr = quality_report(y, out, sr)

    info = {
        "src": src,
        "duration": len(y) / sr,
        "sr": sr,
        "before_db": round(before, 2),
        "after_db": round(after, 2),
        "gain_db": round(after - before, 2),
        "mode": mode,
        "verdict": qr["verdict"],
        "input_cleanliness_db": qr["input_cleanliness_db"],
        "noise_floor_db": qr["noise_floor_db"],
        "speech_band_db": qr["speech_band_db"],
        "hum_share_db": qr["hum_share_db"],
        "hiss_band_db": qr["hiss_band_db"],
        "advice": qr["advice"],
    }

    if report_only:
        return info

    if dst is None:
        base = os.path.splitext(os.path.basename(src))[0]
        dst = os.path.join(os.path.dirname(os.path.abspath(src)), base + "_enhanced.wav")
    d = os.path.dirname(os.path.abspath(dst))
    if d:
        os.makedirs(d, exist_ok=True)
    sf.write(dst, out.astype(np.float32), sr, subtype="PCM_16")
    info["dst"] = dst
    info["size_kb"] = round(os.path.getsize(dst) / 1024, 1)
    return info

VIDEO_EXT = {".mp4", ".avi", ".mkv", ".mov", ".flv", ".wmv", ".m4v", ".ts", ".mpg"}


# ---------------------------------------------------------------------------
# Podcast mode: denoise + loudness normalise to a delivery spec
# ---------------------------------------------------------------------------
PODCAST_LUFS = -16.0
PODCAST_TP = -1.5


def _measure_loudnorm(ffmpeg, path):
    """First loudnorm pass. Returns the measured values as a dict, or None."""
    filt = ("loudnorm=I=%s:TP=%s:LRA=11:print_format=json"
            % (PODCAST_LUFS, PODCAST_TP))
    r = subprocess.run([ffmpeg, "-i", path, "-af", filt, "-f", "null", "-"],
                       capture_output=True, text=True,
                       encoding="utf-8", errors="ignore")
    import re as _re
    m = _re.search(r'\{[^{}]*"input_i"[^{}]*\}', r.stderr or "", _re.S)
    if not m:
        return None
    import json as _json
    try:
        return _json.loads(m.group(0))
    except Exception:
        return None


def _apply_loudnorm(ffmpeg, src, dst, measured):
    """Second loudnorm pass using the measured values, or a dynamic fallback."""
    if measured:
        filt = ("loudnorm=I=%s:TP=%s:LRA=11"
                ":measured_I=%s:measured_TP=%s:measured_LRA=%s"
                ":measured_thresh=%s:offset=%s:linear=true"
                % (PODCAST_LUFS, PODCAST_TP,
                   measured.get("input_i", "-70"),
                   measured.get("input_tp", "0"),
                   measured.get("input_lra", "0"),
                   measured.get("input_thresh", "-70"),
                   measured.get("target_offset", "0")))
    else:
        filt = "loudnorm=I=%s:TP=%s" % (PODCAST_LUFS, PODCAST_TP)

    r = subprocess.run([ffmpeg, "-y", "-i", src, "-af", filt,
                        "-ar", "48000", "-c:a", "flac", dst],
                       capture_output=True, text=True,
                       encoding="utf-8", errors="ignore", timeout=7200)
    return os.path.exists(dst)


def _verify_loudness(ffmpeg, path):
    """Read back LUFS / true peak / LRA from a delivered file."""
    import re as _re
    r = subprocess.run(
        [ffmpeg, "-i", path, "-af",
         "loudnorm=I=-16:TP=-1.5:print_format=summary", "-f", "null", "-"],
        capture_output=True, text=True, encoding="utf-8", errors="ignore")
    out = {}
    for key, pat in [("lufs", r"Input Integrated:\s*(-?[\d.]+)"),
                     ("tp", r"Input True Peak:\s*(-?[\d.]+)"),
                     ("lra", r"Input LRA:\s*(-?[\d.]+)")]:
        m = _re.search(pat, r.stderr or "")
        if m:
            out[key] = float(m.group(1))
    return out


def process_podcast(src, dst=None):
    """Denoise, then normalise to -16 LUFS / -1.5 dBTP for publishing."""
    import soundfile as sf

    ffmpeg = find_ffmpeg()
    if not ffmpeg:
        raise RuntimeError(
            "Podcast mode needs ffmpeg. Put it on PATH or set FFMPEG_PATH.")

    y, sr = load_audio(src)
    denoised, mode, est = denoise(y, sr)
    qr = quality_report(y, denoised, sr)

    work = tempfile.mkdtemp(prefix="sd-podcast-")
    try:
        mid = os.path.join(work, "denoised.wav")
        peak = float(np.max(np.abs(denoised))) if len(denoised) else 0.0
        if peak > 0:
            denoised = denoised / peak * 0.95
        sf.write(mid, denoised.astype(np.float32), sr, subtype="PCM_24")

        measured = _measure_loudnorm(ffmpeg, mid)
        if dst is None:
            base = os.path.splitext(os.path.basename(src))[0]
            dst = os.path.join(os.path.dirname(os.path.abspath(src)),
                               base + ".publish.flac")
        d = os.path.dirname(os.path.abspath(dst))
        if d:
            os.makedirs(d, exist_ok=True)

        ok = _apply_loudnorm(ffmpeg, mid, dst, measured)
        if not ok:
            raise RuntimeError("Loudness stage failed to write " + dst)

        final = _verify_loudness(ffmpeg, dst)
        return {
            "src": src,
            "dst": dst,
            "duration": round(len(y) / sr, 1),
            "mode": mode,
            "verdict": qr["verdict"],
            "lufs": final.get("lufs"),
            "true_peak": final.get("tp"),
            "lra": final.get("lra"),
            "size_mb": round(os.path.getsize(dst) / 1048576, 1),
        }
    finally:
        shutil.rmtree(work, ignore_errors=True)


def main():
    args = [a for a in sys.argv[1:]]
    report_only = False
    podcast = False
    if "--report" in args:
        report_only = True
        args.remove("--report")
    if "--podcast" in args:
        podcast = True
        args.remove("--podcast")

    if not args:
        print(__doc__)
        return 1

    src = args[0]
    if not os.path.exists(src):
        print("not found: " + src)
        return 1

    if podcast:
        if report_only:
            print("--podcast and --report cannot be combined")
            return 1
        dst = args[1] if len(args) > 1 else None
        print("podcast mode: denoise + loudness to %s LUFS / %s dBTP"
              % (PODCAST_LUFS, PODCAST_TP))
        try:
            info = process_podcast(src, dst)
        except RuntimeError as e:
            print("error: %s" % e)
            return 1
        print("")
        for k in ("src", "dst", "duration", "mode", "verdict",
                  "lufs", "true_peak", "lra", "size_mb"):
            if k in info and info[k] is not None:
                print("  %-12s %s" % (k, info[k]))
        print("")
        if info.get("lufs") is not None:
            dev = info["lufs"] - PODCAST_LUFS
            print("  loudness is %.1f LU from target" % dev)
        return 0

    ext = os.path.splitext(src)[1].lower()
    is_video = ext in VIDEO_EXT

    work = None
    try:
        if is_video:
            work = tempfile.mkdtemp(dir=_TMPDIR) if _TMPDIR else os.path.join(os.path.dirname(os.path.abspath(src)), "_tmp_work")
            os.makedirs(work, exist_ok=True)
            wav_in = os.path.join(work, "audio.wav")
            print("extracting audio from " + os.path.basename(src) + " ...")
            extract_audio(src, wav_in)
        else:
            wav_in = src

        dst = args[1] if len(args) > 1 else None
        if is_video and dst is None:
            base = os.path.splitext(os.path.basename(src))[0]
            dst = os.path.join(os.path.dirname(os.path.abspath(src)), base + "_enhanced.wav")

        print("processing ...")
        info = process_file(wav_in, dst, report_only=report_only)
        print("")
        for k in ("src", "dst", "duration", "sr", "before_db", "after_db",
                  "gain_db", "mode", "verdict", "input_cleanliness_db", "noise_floor_db", "speech_band_db", "size_kb"):
            if k in info:
                print("  %-14s %s" % (k, info[k]))
        print("")
        print("  " + str(info.get("advice", "")))
        return 0
    finally:
        if work:
            shutil.rmtree(work, ignore_errors=True)

if __name__ == "__main__":
    sys.exit(main())
