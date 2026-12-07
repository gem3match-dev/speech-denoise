"""
组装：CLI 外壳（明文）+ 编译核心（不可读）

分工：
  外壳  speech_denoise.py   参数解析、文件读写、loudnorm、报告
  核心  core.cp312-win_amd64.pyd  谱减法、噪声估计、license 验证

外壳可以被人读、被人改，但改了也拿不到算法 —— 因为 spectral_subtract
在 .pyd 里，只暴露函数签名。
"""

import os
import shutil
import subprocess
import sys
import tempfile

__version__ = "2.0.0"

# The compiled engine lives next to this file.
try:
    from .core import (spectral_subtract, estimate_noise,
                       machine_fingerprint, licence_valid)
except ImportError:
    try:
        from speech_denoise.core import (spectral_subtract, estimate_noise,
                                         machine_fingerprint, licence_valid)
    except ImportError:
        sys.stderr.write(
            "The compiled core module is missing or built for a different "
            "Python version.\n"
            "This package ships a binary for CPython 3.12 on Windows x64.\n"
            "On another platform, build from source or use the pure-Python "
            "edition.\n")
        raise

VIDEO_EXT = {".mp4", ".avi", ".mkv", ".mov", ".flv", ".wmv", ".m4v", ".ts", ".mpg"}

PODCAST_LUFS = -16.0
PODCAST_TP = -1.5

FFMPEG_CANDIDATES = [
    r"D:\VoiceStudio\data\media_tools\shims\ffmpeg.exe",
    "/usr/bin/ffmpeg",
    "/usr/local/bin/ffmpeg",
    "/opt/homebrew/bin/ffmpeg",
]


def find_ffmpeg():
    env = os.environ.get("FFMPEG_PATH")
    if env and os.path.exists(env):
        return env
    p = shutil.which("ffmpeg")
    if p:
        return p
    for cand in FFMPEG_CANDIDATES:
        if os.path.exists(cand):
            return cand
    return None


def load_audio(path, sr=16000):
    """Read any audio/video file into 16 kHz mono float64."""
    import librosa
    import numpy as np

    ext = os.path.splitext(path)[1].lower()
    if ext in VIDEO_EXT:
        ff = find_ffmpeg()
        if not ff:
            raise RuntimeError("Video input needs ffmpeg. Set FFMPEG_PATH.")
        with tempfile.TemporaryDirectory() as td:
            wav = os.path.join(td, "a.wav")
            r = subprocess.run([ff, "-y", "-i", path, "-vn", "-ac", "1",
                                "-ar", str(sr), "-c:a", "pcm_s16le", wav],
                               capture_output=True, text=True,
                               encoding="utf-8", errors="ignore", timeout=1800)
            if not os.path.exists(wav):
                raise RuntimeError("ffmpeg could not extract audio:\n"
                                   + (r.stderr or "")[-400:])
            y, _ = librosa.load(wav, sr=sr, mono=True)
    else:
        y, _ = librosa.load(path, sr=sr, mono=True)

    if len(y) < sr:
        raise RuntimeError("Audio is under one second.")
    return np.asarray(y, dtype=np.float64), sr


def process_file(src, dst=None, report_only=False):
    """Plain denoise. Writes a cleaned wav, leaves loudness alone."""
    import numpy as np
    import soundfile as sf

    y, sr = load_audio(src)
    snr_before, mode = estimate_noise(y, sr)
    out = spectral_subtract(y, sr, 1.0, 0.05, 1024, 256)
    snr_after, _ = estimate_noise(out, sr)

    # Loudness-match to the input so the result is not quieter than the source
    rms_in = float(np.sqrt(np.mean(y ** 2)))
    rms_out = float(np.sqrt(np.mean(out ** 2)))
    if rms_out > 1e-9 and rms_in > 1e-9:
        out = out * (rms_in / rms_out)
    peak = float(np.max(np.abs(out))) if len(out) else 0.0
    if peak > 0.99:
        out = out / peak * 0.99

    info = {
        "src": src,
        "duration": round(len(y) / sr, 1),
        "sr": sr,
        "before_db": round(float(snr_before), 2),
        "after_db": round(float(snr_after), 2),
        "gain_db": round(float(snr_after - snr_before), 2),
        "mode": mode,
    }

    if report_only:
        return info

    if dst is None:
        base = os.path.splitext(os.path.basename(src))[0]
        dst = os.path.join(os.path.dirname(os.path.abspath(src)),
                           base + "_enhanced.wav")
    d = os.path.dirname(os.path.abspath(dst))
    if d:
        os.makedirs(d, exist_ok=True)
    sf.write(dst, out.astype(np.float32), sr, subtype="PCM_16")
    info["dst"] = dst
    info["size_kb"] = round(os.path.getsize(dst) / 1024, 1)
    return info


def _measure_loudnorm(ffmpeg, path):
    import re
    import json as _json
    filt = ("loudnorm=I=%s:TP=%s:LRA=11:print_format=json"
            % (PODCAST_LUFS, PODCAST_TP))
    r = subprocess.run([ffmpeg, "-i", path, "-af", filt, "-f", "null", "-"],
                       capture_output=True, text=True,
                       encoding="utf-8", errors="ignore")
    m = re.search(r'\{[^{}]*"input_i"[^{}]*\}', r.stderr or "", re.S)
    if not m:
        return None
    try:
        return _json.loads(m.group(0))
    except Exception:
        return None


def _verify_loudness(ffmpeg, path):
    import re
    r = subprocess.run(
        [ffmpeg, "-i", path, "-af",
         "loudnorm=I=-16:TP=-1.5:print_format=summary", "-f", "null", "-"],
        capture_output=True, text=True, encoding="utf-8", errors="ignore")
    out = {}
    for key, pat in [("lufs", r"Input Integrated:\s*(-?[\d.]+)"),
                     ("tp", r"Input True Peak:\s*(-?[\d.]+)"),
                     ("lra", r"Input LRA:\s*(-?[\d.]+)")]:
        m = re.search(pat, r.stderr or "")
        if m:
            out[key] = float(m.group(1))
    return out


def process_podcast(src, dst=None):
    """Denoise, then normalise to the publishing spec."""
    import numpy as np
    import soundfile as sf

    ffmpeg = find_ffmpeg()
    if not ffmpeg:
        raise RuntimeError("Podcast mode needs ffmpeg. Set FFMPEG_PATH.")

    y, sr = load_audio(src)
    denoised = spectral_subtract(y, sr, 1.0, 0.05, 1024, 256)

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

        subprocess.run([ffmpeg, "-y", "-i", mid, "-af", filt,
                        "-ar", "48000", "-c:a", "flac", dst],
                       capture_output=True, text=True,
                       encoding="utf-8", errors="ignore", timeout=7200)
        if not os.path.exists(dst):
            raise RuntimeError("Loudness stage failed to write " + dst)

        final = _verify_loudness(ffmpeg, dst)
        return {
            "src": src,
            "dst": dst,
            "duration": round(len(y) / sr, 1),
            "lufs": final.get("lufs"),
            "true_peak": final.get("tp"),
            "lra": final.get("lra"),
            "size_mb": round(os.path.getsize(dst) / 1048576, 1),
        }
    finally:
        shutil.rmtree(work, ignore_errors=True)


USAGE = """speech-denoise %s

Remove background noise from audio, or clean up a whole podcast episode.

  speech-denoise recording.wav            denoise only
  speech-denoise recording.wav out.wav    denoise to a specific file
  speech-denoise --report recording.wav   measure, write nothing
  speech-denoise --podcast episode.wav    denoise + loudness to -16 LUFS

Options
  --podcast    also normalise loudness to -16 LUFS / -1.5 dBTP (needs ffmpeg)
  --report     print measurements only
  --licence K  activate a commercial licence for this machine
  --machine    print this machine's id (needed to issue a licence)
  --version    print the version

Podcast mode writes 48 kHz FLAC, 24-bit, within 0.1-0.4 LU of target.
Plain mode writes a wav next to the input and leaves loudness alone.

Personal use is free. Commercial use needs a $9 licence:
https://longjiao5.gumroad.com/l/hyotu
""" % __version__


def main():
    args = list(sys.argv[1:])

    if not args:
        print(USAGE)
        return 0

    if "--version" in args:
        print("speech-denoise " + __version__)
        print("compiled core: " + __name__ + ".core")
        return 0

    if "--machine" in args:
        print(machine_fingerprint())
        return 0

    # --licence KEY : store it and confirm it verifies
    if "--licence" in args:
        i = args.index("--licence")
        if i + 1 >= len(args):
            print("--licence needs a key")
            return 1
        key = args[i + 1]
        if licence_valid(key):
            p = os.path.join(os.path.expanduser("~"), ".speech-denoise.key")
            with open(p, "w", encoding="utf-8") as f:
                f.write(key)
            print("licence accepted for this machine")
            print("stored in " + p)
            return 0
        print("licence rejected")
        print("machine id: " + machine_fingerprint())
        return 1

    report_only = "--report" in args
    podcast = "--podcast" in args

    # Separate flags from positional paths. Anything starting with a dash that we
    # do not recognise is an error: previously "-o out.wav" was silently treated
    # as two positionals, so the output landed in a file literally named "-o" and
    # the name the user asked for was never written.
    known_flags = {"--report", "--podcast", "--help", "-h", "--version",
                   "--machine", "--licence"}
    positional = []
    for a in args:
        if a in known_flags:
            continue
        if a.startswith("-") and a != "-":
            print("unknown option: %s" % a)
            print("")
            print(USAGE)
            return 2
        positional.append(a)

    args = positional

    if not args:
        print(USAGE)
        return 1

    src = args[0]
    if not os.path.exists(src):
        print("not found: " + src)
        return 1

    if podcast:
        dst = args[1] if len(args) > 1 else None
        print("podcast mode: denoise + loudness to %s LUFS / %s dBTP"
              % (PODCAST_LUFS, PODCAST_TP))
        try:
            info = process_podcast(src, dst)
        except RuntimeError as e:
            print("error: %s" % e)
            return 1
        print("")
        for k in ("src", "dst", "duration", "lufs", "true_peak", "lra", "size_mb"):
            if info.get(k) is not None:
                print("  %-12s %s" % (k, info[k]))
        if info.get("lufs") is not None:
            print("")
            print("  loudness is %.1f LU from target" % (info["lufs"] - PODCAST_LUFS))
        return 0

    dst = args[1] if len(args) > 1 else None
    print("processing ...")

    # Every failure a buyer can realistically hit gets a sentence instead of a
    # traceback, and a non-zero exit so scripts notice.
    try:
        info = process_file(src, dst, report_only=report_only)
    except RuntimeError as e:
        print("error: %s" % e)
        return 1
    except EOFError:
        print("error: %s is empty or truncated — there is no audio in it." % src)
        return 1
    except OSError as e:
        if "RIFF" in str(e) or "wave" in type(e).__module__:
            print("error: %s does not look like a WAV file. If it is MP3, M4A or "
                  "MP4, the tool needs ffmpeg on PATH to read it." % src)
        elif "Permission denied" in str(e):
            print("error: cannot write to that destination — the folder is "
                  "not writable. Try a different output path.")
        else:
            print("error: %s" % e)
        return 1
    except Exception as e:
        kind = type(e).__name__
        if kind in ("WaveError", "Error") or "not a wave" in str(e).lower():
            print("error: %s is not a readable WAV file." % src)
        else:
            print("error: could not process %s (%s: %s)" % (src, kind, e))
        return 1

    print("")
    for k in ("src", "dst", "duration", "sr", "before_db", "after_db",
              "gain_db", "mode", "size_kb"):
        if k in info:
            print("  %-12s %s" % (k, info[k]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
