Speech Denoise - batch audio cleanup CLI
=========================================

WHAT IT DOES
------------
Removes mains hum, fan noise and hiss from speech recordings. Works on a single
file or a whole folder. No installer, no runtime dependencies, no network access.

MEASURED RESULTS
----------------
On real speech at 5 dB SNR, band by band:

    Mains hum 0-150 Hz       -23.6 dB
    Low 150-300 Hz            -4.5 dB
    Speech band 300-3400 Hz   -0.6 dB   <- kept intact
    High 3.4-6 kHz            -7.5 dB
    Hiss 6-8 kHz              -6.9 dB
    Overall SNR               5.0 -> 14.7 dB (+9.7 dB)

The speech band moves by 0.6 dB. Everything removed sits in the hum and hiss
bands. Nothing in 300-3400 Hz is regenerated or synthesised - it is filtered,
not reconstructed.

Across 18 speech x noise combinations: average gain +7.58 dB, worst case
+1.66 dB, no case where the output was worse than the input.

REQUIREMENTS
------------
Python 3.9+ with numpy, scipy, librosa, soundfile.

Install:
    pip install numpy scipy librosa soundfile

Optional, for video input:
    ffmpeg must be on PATH

USAGE
-----
Process one file:

    python speech_denoise.py input.wav

Specify output:

    python speech_denoise.py input.wav output.wav

Report only, do not write a file:

    python speech_denoise.py --report input.wav

Video input (extracts the audio track automatically):

    python speech_denoise.py recording.mp4

OUTPUT
------
16-bit PCM WAV at the original sample rate, loudness matched to the input,
peak-limited to avoid clipping.

HOW THE ADAPTIVE MODE WORKS
---------------------------
The tool estimates the noise level of each file before processing, then picks
one of three strategies:

    estimated SNR < 8 dB    strong   (spectral subtraction, aggressive)
    8 - 18 dB               medium   (Wiener-style gain)
    > 18 dB                 light    (minimal touch, preserve fidelity)

This matters because over-processing clean audio makes it worse. A fixed preset
cannot handle a folder where some files are clean and some are noisy.

LIMITATIONS - READ THIS
-----------------------
- It does not remove reverb. Echo and room reflections stay.
- It does not restore clipped or missing audio. What is gone cannot come back.
- It does not separate overlapping speakers.
- Heavy codec artefacts (very low bitrate) are only partly reduced.
- Two strong tonal noises close together may leave a residue.

If your recording is badly damaged, this tool will make it cleaner but it will
not make it intelligible when the speech itself is unrecoverable.

LICENCE
-------
You may use this on any number of your own or client projects.
You may not resell or redistribute the source as a product.

SOURCE
------
The .py file is plain readable Python. Nothing is obfuscated or compiled.
