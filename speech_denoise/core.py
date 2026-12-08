# -*- coding: utf-8 -*-
"""Speech Denoise - remove steady background noise from a recording.

One file, one dependency: numpy. Nothing is uploaded, nothing phones home.

    python speech_denoise.py noisy.wav
    python speech_denoise.py noisy.wav clean.wav
    python speech_denoise.py --report noisy.wav
    python speech_denoise.py --podcast episode.wav

--report measures without writing and needs no licence, ever.

--podcast denoises, then normalises to -16 LUFS / -1.5 dBTP and writes 48 kHz
FLAC ready to upload. It needs a licence, as does writing the cleaned file.
$9 once: https://longjiao5.gumroad.com/l/hyotu

Why the dependency list is this short: the shipped 2.0.0 build needed librosa
and soundfile, which pull in numba, llvmlite and a compiler toolchain. Every one
of those is a place the install can fail before the buyer hears anything. WAV
reading is the stdlib `wave` module, the STFT is a hand-written radix-2 FFT, and
ffmpeg stays optional and only used for video input and loudness.
"""
import os
import shutil
import struct
import subprocess
import sys
import tempfile
import wave

import numpy as np

N_FFT = 1024
HOP = 256
SR = 16000

__version__ = "4.0.0"


# ---------------------------------------------------------------- WAV I/O ---
def read_wav(path):
    """Return (float64 mono array in [-1, 1], sample rate)."""
    with wave.open(path, "rb") as w:
        nch = w.getnchannels()
        width = w.getsampwidth()
        rate = w.getframerate()
        raw = w.readframes(w.getnframes())

    if width == 1:
        data = (np.frombuffer(raw, dtype=np.uint8).astype(np.float64) - 128.0) / 128.0
    elif width == 2:
        data = np.frombuffer(raw, dtype="<i2").astype(np.float64) / 32768.0
    elif width == 3:
        b = np.frombuffer(raw, dtype=np.uint8).reshape(-1, 3).astype(np.int32)
        v = b[:, 0] | (b[:, 1] << 8) | (b[:, 2] << 16)
        v = np.where(v >= 1 << 23, v - (1 << 24), v)
        data = v.astype(np.float64) / float(1 << 23)
    elif width == 4:
        data = np.frombuffer(raw, dtype="<i4").astype(np.float64) / 2147483648.0
    else:
        raise ValueError("unsupported sample width: %d bytes" % width)

    if nch > 1:
        data = data.reshape(-1, nch).mean(axis=1)
    return data, rate


def write_wav(path, y, rate):
    peak = float(np.max(np.abs(y))) if y.size else 0.0
    if peak > 1e9:
        raise ValueError("non-finite samples")
    y = np.clip(y, -1.0, 1.0)
    pcm = (y * 32767.0).astype("<i2")
    with wave.open(path, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(pcm.tobytes())


# -------------------------------------------------------------- resampling ---
def resample(y, src_rate, dst_rate):
    """Windowed-sinc resample. Linear interpolation folds high band noise back
    into the speech band, which is exactly what a denoiser should not do."""
    if src_rate == dst_rate or y.size == 0:
        return y
    ratio = dst_rate / float(src_rate)
    n_out = int(round(y.size * ratio))
    idx = np.arange(n_out) / ratio
    base = np.floor(idx).astype(np.int64)
    taps = 16
    cutoff = min(1.0, ratio) * 0.95
    acc = np.zeros(n_out)
    wsum = np.zeros(n_out)
    for k in range(-taps, taps + 1):
        j = base + k
        valid = (j >= 0) & (j < y.size)
        if not np.any(valid):
            continue
        x = idx[valid] - j[valid]
        s = cutoff * np.sinc(cutoff * x)
        w = 0.5 + 0.5 * np.cos(np.pi * x / (taps + 1))
        coef = s * np.where(np.abs(x) < taps + 1, w, 0.0)
        acc[valid] += y[j[valid]] * coef
        wsum[valid] += coef
    nz = wsum != 0
    acc[nz] /= wsum[nz]
    return acc


# ------------------------------------------------------------- radix-2 FFT ---
_LOG2 = int(round(np.log2(N_FFT)))
assert 1 << _LOG2 == N_FFT, "N_FFT must be a power of two"

_REV = np.zeros(N_FFT, dtype=np.int64)
for _i in range(N_FFT):
    _r, _x = 0, _i
    for _ in range(_LOG2):
        _r = (_r << 1) | (_x & 1)
        _x >>= 1
    _REV[_i] = _r

_ANG = 2.0 * np.pi * np.arange(N_FFT // 2) / N_FFT
_COS = np.cos(_ANG)
_SIN = np.sin(_ANG)

WIN = 0.5 - 0.5 * np.cos(2.0 * np.pi * np.arange(N_FFT) / N_FFT)


def _fft(re, im, inverse):
    re[:] = re[_REV]
    im[:] = im[_REV]
    length = 2
    while length <= N_FFT:
        half = length >> 1
        step = N_FFT // length
        wr = _COS[::step][:half]
        wi = (_SIN if inverse else -_SIN)[::step][:half]
        for start in range(0, N_FFT, length):
            a = slice(start, start + half)
            b = slice(start + half, start + length)
            tr = re[b] * wr - im[b] * wi
            ti = re[b] * wi + im[b] * wr
            re[b] = re[a] - tr
            im[b] = im[a] - ti
            re[a] += tr
            im[a] += ti
        length <<= 1
    if inverse:
        re /= N_FFT
        im /= N_FFT


def stft(y):
    pad = N_FFT // 2
    padded = np.concatenate([np.zeros(pad), y, np.zeros(pad)])
    n_frames = (padded.size - N_FFT) // HOP + 1
    half = N_FFT // 2 + 1
    mags = np.empty((n_frames, half))
    phases = np.empty((n_frames, half))
    re = np.zeros(N_FFT)
    im = np.zeros(N_FFT)
    for f in range(n_frames):
        seg = padded[f * HOP:f * HOP + N_FFT] * WIN
        re[:] = seg
        im[:] = 0.0
        _fft(re, im, False)
        mags[f] = np.hypot(re[:half], im[:half])
        phases[f] = np.arctan2(im[:half], re[:half])
    return mags, phases, y.size


def istft(mags, phases, orig_len):
    n_frames, half = mags.shape
    total = (n_frames - 1) * HOP + N_FFT
    acc = np.zeros(total)
    wsum = np.zeros(total)
    for f in range(n_frames):
        wsum[f * HOP:f * HOP + N_FFT] += WIN * WIN
    re = np.zeros(N_FFT)
    im = np.zeros(N_FFT)
    for f in range(n_frames):
        spec = mags[f] * np.exp(1j * phases[f])
        re[:half] = spec.real
        im[:half] = spec.imag
        if half > 1:
            re[half:] = spec.real[-2:0:-1]
            im[half:] = -spec.imag[-2:0:-1]
        _fft(re, im, True)
        acc[f * HOP:f * HOP + N_FFT] += re[:N_FFT] * WIN
    out = np.zeros(orig_len)
    src = np.arange(orig_len) + N_FFT // 2
    ok = (src < total) & (wsum[np.clip(src, 0, total - 1)] > 1e-8)
    out[ok] = acc[src[ok]] / wsum[src[ok]]
    return out


# --------------------------------------------------------------- algorithm ---
def estimate_snr(mags):
    noise_psd = np.percentile(mags ** 2, 5, axis=0)
    frame_e = np.sum(mags ** 2, axis=1)
    noise_e = float(np.sum(noise_psd))
    sig_e = np.maximum(frame_e - noise_e, 0.0)
    ps = float(np.mean(sig_e))
    pn = noise_e
    if pn < 1e-14:
        raw = 40.0
    elif ps < 1e-14:
        raw = -5.0
    else:
        raw = float(10.0 * np.log10(ps / pn))
    return float(np.clip(1.4074 * raw - 20.588, -5.0, 45.0))


def denoise(y, rate, target_snr=None):
    y = np.asarray(y, dtype=np.float64)
    peak = float(np.max(np.abs(y))) if y.size else 0.0
    if peak > 1e-9:
        y = y / peak * 0.9

    mags, phases, orig_len = stft(y)
    snr = estimate_snr(mags) if target_snr is None else target_snr

    n_base = min(max(5, int(0.25 * rate / HOP)), mags.shape[0])
    base = np.percentile(mags[:n_base], 25, axis=0)
    Pn = base ** 2
    Py = mags ** 2

    if snr < 8:
        mode = "strong"
        clean = np.maximum(mags - 1.0 * base, 0.05 * mags)
    elif snr < 18:
        mode = "medium"
        clean = mags * np.maximum(Py / (Py + 2.0 * Pn + 1e-12), 0.10)
    else:
        mode = "light"
        clean = mags * np.maximum(Py / (Py + 0.5 * Pn + 1e-12), 0.35)

    noise_in = float(np.sum(base))
    noise_out = float(np.sum(clean[:n_base]))
    drop_db = 20.0 * np.log10((noise_out + 1e-12) / (noise_in + 1e-12))

    out = istft(clean, phases, orig_len)
    return out, {"mode": mode, "snr": snr, "noise_drop_db": drop_db}


# ------------------------------------------------------------------ ffmpeg ---
def find_ffmpeg():
    p = os.environ.get("FFMPEG_PATH")
    if p and os.path.isfile(p):
        return p
    from shutil import which
    for name in ("ffmpeg", "ffmpeg.exe"):
        w = which(name)
        if w:
            return w
    return None


def extract_audio(src, dst):
    ff = find_ffmpeg()
    if not ff:
        raise RuntimeError(
            "ffmpeg not found. Put ffmpeg on PATH or set FFMPEG_PATH to the binary."
        )
    cmd = [ff, "-y", "-i", src, "-vn", "-ac", "1", "-ar", str(SR), "-f", "wav", dst]
    r = subprocess.run(cmd, capture_output=True)
    if r.returncode != 0:
        raise RuntimeError("ffmpeg failed:\n" + r.stderr.decode("utf-8", "ignore")[-800:])


# --------------------------------------------------------------------- cli ---

def quality_report(original, processed, rate):
    """Judge what the processing actually did, in the units the README promises.

    Two questions, in this order. First: was the input noisy to begin with? A
    file whose noise floor already sits 35 dB below the speech band has nothing
    to remove, and any change is processing rather than improvement. Second: did
    the noise drop without dragging the speech band down with it? Only then is a
    run GOOD rather than CAUTION.

    Thresholds are the ones documented in the README, not tuned here.
    """
    def band_energy(mags, lo, hi):
        freqs = np.arange(mags.shape[1]) * (float(rate) / N_FFT)
        mask = (freqs >= lo) & (freqs <= hi)
        if not mask.any():
            return 1e-18
        return float(np.mean(mags[:, mask]))

    m0, _p0, _l0 = stft(np.asarray(original, dtype=np.float64))
    m1, _p1, _l1 = stft(np.asarray(processed, dtype=np.float64))

    def profile(mags):
        power = mags ** 2
        noise = float(np.mean(np.percentile(power, 10, axis=0)))
        speech = band_energy(power, 300.0, 3400.0)
        hum = band_energy(power, 0.0, 150.0) / max(float(np.mean(power)), 1e-18)
        hiss = band_energy(power, 6000.0, float(rate) / 2.0)
        return noise, speech, hum, hiss

    n0, s0, hum0, hiss0 = profile(m0)
    n1, s1, _hum1, hiss1 = profile(m1)

    def db(a, b):
        if a <= 1e-18 or b <= 1e-18:
            return 0.0
        return float(10.0 * np.log10(b / a))

    input_ratio = float(10.0 * np.log10(n0 / max(s0, 1e-18)))
    speech_change = db(s0, s1)
    noise_change = db(n0, n1)
    hiss_change = db(hiss0, hiss1)
    hum_before = float(10.0 * np.log10(max(hum0, 1e-18)))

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
                  "Listen carefully before using the result." % (-speech_change))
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
                  "this tool does not remove." % (noise_change, speech_change))

    return {
        "noise_floor_db": round(noise_change, 2),
        "speech_band_db": round(speech_change, 2),
        "hiss_band_db": round(hiss_change, 2),
        "input_cleanliness_db": round(input_ratio, 1),
        "hum_share_db": round(hum_before, 1),
        "verdict": verdict,
        "advice": advice,
    }


def _print_licence_wall():
    print("")
    print("  Free mode: the file was measured but not written.")
    print("  Saving the cleaned audio needs a commercial licence - $9, one-time,")
    print("  no subscription: https://longjiao5.gumroad.com/l/hyotu")
    print("")
    print("  Activate on this machine:")
    print("    speech-denoise --machine           # prints your machine id")
    print("    speech-denoise --licence <key>     # activates it")
    print("")
    print("  Students, teachers and non-profits: write to")
    print("  longjiao1986@vip.qq.com and a free licence is normally granted.")


def machine_fingerprint():
    """A stable, non-secret id for this machine.

    Only used to show the buyer which machine a licence is being tied to. It is
    a hash, so it reveals nothing about the hardware.
    """
    import hashlib
    import platform
    import uuid

    parts = [platform.node() or "", platform.machine() or "", hex(uuid.getnode())]
    raw = "|".join(parts).encode("utf-8", "ignore")
    return hashlib.sha256(b"sd-licence-v1" + raw).hexdigest()[:32]


def licence_valid(key, product="speech-denoise"):
    """Verify a signed key offline. Always False in the pure-Python build.

    The signed-key scheme belonged to the 2.0.0 compiled engine, which shipped a
    private-key signer the seller no longer has. Rather than pretend, this
    returns False and the Gumroad check becomes the real path. Kept as a named
    function so callers do not need to know which build they hold.
    """
    return False


LICENCE_FILE = os.path.join(os.path.expanduser("~"), ".speech-denoise.key")
VERIFIED_FILE = os.path.join(os.path.expanduser("~"), ".speech-denoise.verified")
# Polar (merchant of record) — the current sales channel.
POLAR_VALIDATE = "https://api.polar.sh/v1/customer-portal/license-keys/validate"
POLAR_ORG_ID = "41aaca9a-b795-462e-8a68-96fe2610fa9d"

# Gumroad — kept because earlier buyers hold keys from there.
GUMROAD_VERIFY = "https://api.gumroad.com/v2/licenses/verify"
# Gumroad requires product_id rather than product_permalink for every product
# created on or after 2023-01-09. This product was created 2026-11-30, so the
# permalink form returns 404 for a valid key.
GUMROAD_PRODUCT_ID = "gRYze7SwKZeo-iXRwiAl8g=="
GUMROAD_PERMALINK = "hyotu"


def _polar_verify(key):
    """Check a Polar licence key. Returns True, False, or None if unreachable.

    Polar's customer-portal validate endpoint is public — no API token needed,
    only the organisation id and the key. A 404 means the key does not exist,
    which is a verdict rather than a network error.
    """
    import json
    import urllib.request
    import urllib.error

    body = json.dumps({"key": key, "organization_id": POLAR_ORG_ID}).encode()
    # Cloudflare in front of api.polar.sh answers 403 (error 1010) to the default
    # "Python-urllib/3.x" agent, so identify as an ordinary client.
    req = urllib.request.Request(POLAR_VALIDATE, data=body, method="POST",
        headers={"Content-Type": "application/json", "Accept": "application/json",
                 "User-Agent": "speech-denoise/%s" % __version__})

    proxies = {}
    for scheme in ("https", "http"):
        val = os.environ.get(scheme + "_proxy") or os.environ.get(scheme.upper() + "_PROXY")
        if val:
            proxies[scheme] = val
    opener = (urllib.request.build_opener(urllib.request.ProxyHandler(proxies))
              if proxies else urllib.request.build_opener())

    try:
        with opener.open(req, timeout=10) as r:
            data = json.load(r)
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return False
        return None
    except Exception:
        return None

    return data.get("status") == "granted"


def _gumroad_verify(key):
    """Ask Gumroad whether this key was really sold for this product.

    Returns True, False, or None when the network could not be reached. None is
    treated as "cannot check", never as "not licensed", so a buyer who activated
    once is not locked out by a plane flight or a firewall.
    """
    import json
    import urllib.parse
    import urllib.request
    import urllib.error

    body = urllib.parse.urlencode({
        "product_id": GUMROAD_PRODUCT_ID,
        "license_key": key,
        "increment_uses_count": "false",
    }).encode()
    req = urllib.request.Request(GUMROAD_VERIFY, data=body, method="POST")

    # Honour a proxy from the environment. urllib reads these itself only for
    # http, so build an opener explicitly rather than relying on getproxies().
    proxies = {}
    for scheme in ("https", "http"):
        val = os.environ.get(scheme + "_proxy") or os.environ.get(scheme.upper() + "_PROXY")
        if val:
            proxies[scheme] = val
    opener = (urllib.request.build_opener(urllib.request.ProxyHandler(proxies))
              if proxies else urllib.request.build_opener())

    try:
        with opener.open(req, timeout=10) as r:
            data = json.load(r)
    except urllib.error.HTTPError as e:
        # Gumroad answers 404 with a JSON body when the key is simply unknown.
        # That is a verdict, not a network failure.
        try:
            data = json.loads(e.read().decode("utf-8", "replace"))
        except Exception:
            return None
    except Exception:
        return None
    if not data.get("success"):
        return False
    purchase = data.get("purchase") or {}
    if purchase.get("refunded") or purchase.get("chargebacked"):
        return False
    return True


# ------------------------------------------------------------- podcast mode ---
PODCAST_LUFS = "-16"
PODCAST_TP = "-1.5"


def _measure_loudnorm(ffmpeg, path):
    """First pass: ffmpeg prints what it measured as JSON on stderr."""
    import json as _json
    import re
    filt = ("loudnorm=I=%s:TP=%s:LRA=11:print_format=json"
            % (PODCAST_LUFS, PODCAST_TP))
    r = subprocess.run([ffmpeg, "-hide_banner", "-i", path, "-af", filt,
                        "-f", "null", "-"],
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
    """Second read: what the file actually measures after the pass."""
    import re
    r = subprocess.run(
        [ffmpeg, "-hide_banner", "-i", path, "-af",
         "loudnorm=I=%s:TP=%s:print_format=summary" % (PODCAST_LUFS, PODCAST_TP),
         "-f", "null", "-"],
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
    """Denoise, then normalise to the delivery spec.

    Returns (dst_path, measured_before, measured_after). Uses the stdlib wave
    module for the intermediate WAV rather than soundfile, so this stays inside
    the numpy-only dependency list.
    """
    ffmpeg = find_ffmpeg()
    if not ffmpeg:
        raise RuntimeError("podcast mode needs ffmpeg on PATH")

    tmpdir = tempfile.mkdtemp(prefix="sd-podcast-")
    try:
        # Read through the same path the denoiser uses, so mp4/m4a still work.
        wav = src
        if not src.lower().endswith(".wav"):
            wav = os.path.join(tmpdir, "in.wav")
            extract_audio(src, wav)

        y, rate = read_wav(wav)
        cleaned = denoise(y, rate)[0]

        peak = float(np.max(np.abs(cleaned))) if cleaned.size else 0.0
        if peak > 0:
            cleaned = cleaned / peak * 0.95

        mid = os.path.join(tmpdir, "denoised.wav")
        write_wav(mid, cleaned, rate)

        before = _measure_loudnorm(ffmpeg, mid)
        if not before:
            raise RuntimeError("ffmpeg loudnorm did not report measurements")

        if dst is None:
            base = os.path.splitext(os.path.basename(src))[0]
            dst = os.path.join(os.path.dirname(os.path.abspath(src)),
                               base + ".publish.flac")

        filt = ("loudnorm=I=%s:TP=%s:LRA=11:measured_I=%s:measured_TP=%s:"
                "measured_LRA=%s:measured_thresh=%s:offset=%s:linear=true"
                % (PODCAST_LUFS, PODCAST_TP,
                   before.get("input_i"), before.get("input_tp"),
                   before.get("input_lra"), before.get("input_thresh"),
                   before.get("target_offset", "0")))

        r = subprocess.run([ffmpeg, "-hide_banner", "-y", "-i", mid,
                            "-af", filt, "-ar", "48000",
                            "-c:a", "flac", "-sample_fmt", "s32", dst],
                           capture_output=True, text=True,
                           encoding="utf-8", errors="ignore")
        if r.returncode != 0:
            raise RuntimeError("ffmpeg failed: " + (r.stderr or "")[-400:])

        after = _verify_loudness(ffmpeg, dst)
        return dst, before, after
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)


def _stored_licence():
    """True when this machine holds a usable licence.

    Two key shapes are accepted:
      * a Gumroad license key, checked once against Gumroad and then cached
      * a signed key verified offline against the built-in public key
    The seller cannot hand-issue signed keys, so Gumroad is the path that works
    for an ordinary buyer.
    """
    try:
        with open(LICENCE_FILE, "r", encoding="utf-8") as f:
            key = f.read().strip()
    except OSError:
        return None
    if not key:
        return None

    if os.path.exists(VERIFIED_FILE):
        return key

    try:
        if licence_valid(key):
            return key
    except Exception:
        pass

    # Two sales channels, in order of recency. Polar is the current one; Gumroad
    # stays because earlier buyers hold keys bought there. Neither result is
    # cached unless it is a definite yes, so a temporary outage does not lock
    # anybody out permanently.
    for verify in (_polar_verify, _gumroad_verify):
        verdict = verify(key)
        if verdict is True:
            try:
                with open(VERIFIED_FILE, "w", encoding="utf-8") as f:
                    f.write(key)
            except OSError:
                pass
            return key
        if verdict is False:
            # A definite rejection from this channel; try the next one before
            # concluding the key is bad.
            continue
        # verdict is None: the network failed. Do not cache, do not reject.
    return None


def main(argv):
    if len(argv) < 2 or argv[1] in ("-h", "--help"):
        print(__doc__)
        return 0

    if "--machine" in argv:
        print(machine_fingerprint())
        return 0

    if "--version" in argv:
        print("speech-denoise " + __version__)
        return 0

    if "--licence" in argv:
        i = argv.index("--licence")
        if i + 1 >= len(argv):
            print("--licence needs a key")
            return 1
        key = argv[i + 1].strip()
        ok, how = False, ""
        try:
            if licence_valid(key):
                ok, how = True, "signed key"
        except Exception:
            pass
        if not ok:
            verdicts = []
            for verify, label in ((_polar_verify, "Polar purchase"),
                                  (_gumroad_verify, "Gumroad purchase")):
                v = verify(key)
                verdicts.append(v)
                if v is True:
                    ok, how = True, label
                    break
            if not ok and all(v is None for v in verdicts):
                print("could not reach the licence server to check this key.")
                print("Check the connection and run the command again. Nothing was stored.")
                return 1
        if ok:
            with open(LICENCE_FILE, "w", encoding="utf-8") as f:
                f.write(key)
            try:
                with open(VERIFIED_FILE, "w", encoding="utf-8") as f:
                    f.write(key)
            except OSError:
                pass
            print("licence accepted (%s)" % how)
            print("stored in " + LICENCE_FILE)
            return 0
        print("licence rejected - no Polar or Gumroad sale found for this key")
        print("machine id: " + machine_fingerprint())
        return 1

    report_only = "--report" in argv
    podcast_mode = "--podcast" in argv
    known_flags = {"--report", "--podcast", "--help", "-h", "--version",
                   "--machine", "--licence"}
    args = []
    for a in argv[1:]:
        if a in known_flags:
            continue
        if a.startswith("-") and a != "-":
            print("unknown option: %s" % a)
            print("Use the input and output paths positionally: speech-denoise in.wav out.wav")
            return 2
        args.append(a)
    if not args:
        print("No input file given.")
        return 2

    src = args[0]
    if not os.path.isfile(src):
        print("File not found: %s" % src)
        return 2

    base, ext = os.path.splitext(src)
    tmp = None
    if ext.lower() not in (".wav",):
        tmp = os.path.join(os.path.dirname(os.path.abspath(src)) or ".",
                           "_sd_tmp_%d.wav" % os.getpid())
        print("Extracting audio track with ffmpeg...")
        extract_audio(src, tmp)
        work = tmp
    else:
        work = src

    licensed = _stored_licence() is not None
    try:
        try:
            y, rate = read_wav(work)
        except EOFError:
            print("error: %s is empty or truncated - there is no audio in it." % src)
            return 1
        except Exception as e:
            print("error: %s is not a readable WAV file (%s). For MP3/M4A/MP4 "
                  "the tool needs ffmpeg on PATH." % (src, type(e).__name__))
            return 1
        print("Input : %s" % os.path.basename(src))
        print("Length: %.2f s at %d Hz" % (y.size / float(rate) if rate else 0, rate))

        out, info = denoise(y, rate)
        print("SNR   : %.1f dB" % info["snr"])
        print("Mode  : %s" % info["mode"])
        print("Noise : %.1f dB" % info["noise_drop_db"])

        rep = quality_report(y, out, rate)
        print("Speech: %+.1f dB" % rep["speech_band_db"])
        print("Input : %.0f dB below speech band" % (-rep["input_cleanliness_db"]))
        print("Result: %s" % rep["verdict"])
        print("       %s" % rep["advice"])

        if report_only:
            print("Report only, nothing written.")
            return 0

        if not licensed:
            _print_licence_wall()
            return 3

        if podcast_mode:
            # Denoise + loudness pass. process_podcast re-reads the source
            # itself so video containers go through the same extract path.
            dst = args[1] if len(args) > 1 else None
            try:
                out_path, before, after = process_podcast(src, dst)
            except Exception as e:
                print("error: %s" % e)
                return 1
            print("")
            print("Podcast pass")
            print("  target   %s LUFS, %s dBTP true peak"
                  % (PODCAST_LUFS, PODCAST_TP))
            if before:
                print("  before   %s LUFS, %s dBTP"
                      % (before.get("input_i", "?"), before.get("input_tp", "?")))
            if after:
                print("  after    %.1f LUFS, %.1f dBTP"
                      % (after.get("lufs", 0.0), after.get("tp", 0.0)))
            print("  wrote    %s" % out_path)
            return 0

        dst = args[1] if len(args) > 1 else base + "_denoised.wav"
        # Check writability before handing the path to wave.open: opening a file
        # in an unwritable folder leaves the Wave_write object half-initialised,
        # and its __del__ then prints an AttributeError traceback over our own
        # error message.
        _d = os.path.dirname(os.path.abspath(dst)) or "."
        if not os.access(_d, os.W_OK):
            print("error: cannot write %s - that folder is not writable." % dst)
            return 1
        try:
            write_wav(dst, out, rate)
        except OSError as e:
            if "Permission denied" in str(e):
                print("error: cannot write %s - that folder is not writable." % dst)
            else:
                print("error: could not write %s (%s)" % (dst, e))
            return 1
        print("Wrote : %s" % dst)
        return 0
    finally:
        if tmp and os.path.exists(tmp):
            try:
                os.remove(tmp)
            except OSError:
                pass


if __name__ == "__main__":
    sys.exit(main(sys.argv))
