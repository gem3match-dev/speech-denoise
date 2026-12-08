# speech-denoise

> Other tools I sell, each with its measurement table: https://gem3match-dev.github.io/store/

Remove background noise from audio recordings — static, mains hum, fan noise, hiss, air-conditioning rumble. Tuned so the speech stays intelligible instead of going muddy. One command, no server, nothing uploaded — the audio never leaves your machine.

```bash
pip install speech-denoise
speech-denoise recording.wav
```

Video input works too — drop in an `.mp4` and the audio track is extracted automatically (needs `ffmpeg` on PATH).

**If you searched for** "how to remove background noise from audio", "get rid of static in a recording", "remove hiss from a voice memo", "clean up noisy interview audio", or "remove fan noise" — this is the tool for that. It handles steady noise: hums, hiss, fans, air conditioning, codec artefacts. It does not remove reverb, and it cannot separate two people talking over each other.

---

## Free for personal use. $9 if it earns you money.

Every build does the same thing. There is one version of the code: no file
limit, no watermark, no account, nothing switched off. What the $9 buys is
permission, not features.

| | Personal use | Commercial use |
|---|---|---|
| Measure a file (`--report`) | yes | yes |
| Save the cleaned audio | yes | yes |
| Podcast loudness mode (`--podcast`) | yes | yes |
| Your own recordings, study, teaching, hobby | yes | — |
| Client work, paid podcasts, audio in a product you sell | — | yes |
| Price | free | $9 once |

Run `--report` on anything, as often as you like. You get the full SNR table
for your own recording, including the case where the tool makes it worse.
The measurement is free so you can decide on your own audio rather than my
sample.

**Where the line is.** If the audio ends up in something you were paid for -
a client video, a monetised podcast, an app you sell - that is commercial use
and it needs a licence. If it is your own recording, a class, a hobby project,
or you are evaluating the tool, it does not. Client work is the case people
usually ask about; that one is commercial.

**A note on the current PyPI build.** Version 2.2.1 on PyPI predates the key
check, so `pip install speech-denoise` will not ask you for anything. Do not
read that as permission to use it commercially. The licence is permission, not
a lock, and the absence of a lock is not the absence of the agreement.

[Licence — $9](https://longjiao5.gumroad.com/l/hyotu) · 30-day refund · no subscription, no expiry

Buy it, then activate on the machine you use:

```
speech-denoise --licence <key from your Gumroad receipt>
```

Students, teachers and non-profits: write to longjiao1986@vip.qq.com and a free
licence is normally granted.

Full terms: [LICENSE](https://github.com/gem3match-dev/speech-denoise/blob/main/LICENSE)

---

## Podcast mode

One command from raw recording to a file you can upload.

```bash
speech-denoise --podcast episode.wav
```

That removes the noise, then runs a two-pass loudness normalisation to
**−16 LUFS integrated / −1.5 dBTP true peak** — the delivery spec Spotify,
Apple Podcasts and YouTube all accept. Output is 48 kHz FLAC, 24-bit.

Measured on this machine:

| Input | Time | Output |
|---|---|---|
| 12 s | 3.1 s | −16.4 LUFS, −1.5 dBTP |
| 5 min | 10.9 s | −16.1 LUFS, −1.5 dBTP |
| 30 min | 44 s | −16.1 LUFS, −1.5 dBTP |

Loudness lands within 0.1–0.4 LU of target. Needs `ffmpeg` on PATH, or set
`FFMPEG_PATH` to a specific binary.

The normal mode (no flag) is unchanged — it denoises and writes a wav,
leaving loudness alone.

## The thing most denoisers get wrong

Spectral subtraction removes noise by subtracting a noise estimate from every time-frequency bin. Push it hard and it also removes the quiet parts of speech — the consonants, the breath before a word. The noise is gone, the words are mushy. People call it *muddy*, and it is the single most common complaint about free denoisers.

This one is tuned not to do that. The cost is that it removes a little less noise than an aggressive setting would.

## Measured on real voices, 24 combinations

Four real recordings (two male, two female), six noise conditions, measured with **STOI** — an intelligibility score where higher means the words are easier to follow.

| Noise condition | ΔSTOI | Noise floor |
|---|---|---|
| Mains hum, 5 dB SNR | **+0.0228** | −22.9 dB |
| White noise, 5 dB SNR | **+0.0227** | −9.1 dB |
| Fan / air conditioning, 5 dB SNR | +0.0086 | −8.8 dB |
| Hiss, 5 dB SNR | +0.0084 | −8.9 dB |
| Codec artefacts, 15 dB SNR | +0.0034 | −7.7 dB |
| Reverb, 0.6 s | −0.0028 | −5.5 dB |

**Across all 24: average ΔSTOI +0.0105, worst case −0.0138, best +0.0432.**
**19 improved / 5 worse.** All 5 regressions are reverb or codec artefacts.

That last number is the point. A denoiser that raises the noise reduction by 6 dB but drops STOI by 0.06 is making your recording harder to understand. This one does not.

---

## What it does not do

- **Reverb.** It barely touches it (-0.0028 STOI, −5.5 dB noise floor). Reflections are not noise. The verdict says `ALREADY_CLEAN` or `MILD` rather than claiming success.
- **Two people talking at once.** It cannot separate speakers and will sometimes suppress one.
- **Badly clipped recordings.** What's gone cannot come back.
- **Very low bitrate codecs.** Only partly reduced.

---

## It tells you what happened

Every run ends with a verdict computed from the noise-floor drop and how far the speech band moved:

| Verdict | Meaning |
|---|---|
| `ALREADY_CLEAN` | Noise floor already 35+ dB below the speech band. Nothing to remove. |
| `GOOD` | Noise floor dropped ≥3 dB, speech band moved <1.5 dB. |
| `MILD` | Noise floor dropped 1–3 dB. Listen first. |
| `CAUTION` | The speech band itself moved down >1.5 dB — listen before using. |
| `LITTLE` | Almost nothing changed. Probably a noise type it does not handle. |

On the 24-combination set above, the two reverb cases report `ALREADY_CLEAN`/`MILD` rather than `GOOD`, which matches what the measurement says.

---

## Usage

```bash
# process one file
speech-denoise recording.wav

# write to a specific output
speech-denoise recording.wav cleaned.wav

# report only, no output file
speech-denoise --report recording.wav

# video input
speech-denoise interview.mp4
```

Or as a module:

```bash
python -m speech_denoise recording.wav
```

---

## How the adaptive mode works

The tool estimates the noise level before processing, then picks a strategy:

| Estimated SNR | Strategy |
|---|---|
| < 8 dB | strong — spectral subtraction |
| 8–18 dB | medium — Wiener-style gain |
| > 18 dB | light — minimal touch, preserve fidelity |

A fixed preset cannot handle a folder where some files are clean and some are noisy. This can.

## Output

16-bit PCM WAV at the original sample rate, loudness-matched to the input, peak-limited to avoid clipping.

## Requirements

Python 3.9+, `numpy`, `scipy`, `librosa`, `soundfile`. `ffmpeg` optional for video input.

Everything runs locally. No account, no API key, no upload.

## Licence

Free for personal use. A one-time $9 licence is required for commercial use —
client work, paid podcasts and channels, audio for a product you sell, anything
done as part of a job.

You may read, modify and use the code in your own projects. You may not resell
or redistribute the source as a product, or publish it under your own name.

Full terms: [LICENSE](https://github.com/gem3match-dev/speech-denoise/blob/main/LICENSE)
