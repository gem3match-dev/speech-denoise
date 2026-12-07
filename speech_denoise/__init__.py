"""Remove steady background noise from a recording.

Pure Python, one dependency (numpy). Installs on any platform with any pip:

    pip install speech-denoise

Command line:

    speech-denoise noisy.wav
    speech-denoise noisy.wav clean.wav
    speech-denoise --report noisy.wav

As a library. denoise() returns both the cleaned samples and a dict
describing what it did, so you can decide whether to keep the result:

    from speech_denoise import denoise, read_wav, write_wav
    y, rate = read_wav("noisy.wav")
    out, info = denoise(y, rate)
    print(info["mode"], info["snr"], info["noise_drop_db"])
    write_wav("clean.wav", out, rate)
"""

from .core import (  # noqa: F401
    N_FFT,
    HOP,
    SR,
    denoise,
    estimate_snr,
    extract_audio,
    find_ffmpeg,
    read_wav,
    resample,
    stft,
    istft,
    write_wav,
    quality_report,
)

__version__ = "2.2.2"


def cli():
    """Console-script entry point. setuptools calls this with no arguments."""
    import sys

    from .core import main

    return main(sys.argv)


__all__ = [
    "denoise", "read_wav", "write_wav", "resample",
    "stft", "istft", "estimate_snr",
    "find_ffmpeg", "extract_audio",
    "N_FFT", "HOP", "SR", "__version__", "cli", "quality_report",
]
