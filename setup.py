"""Build script for the pure-Python package.

The 2.0.0 line shipped a Cython extension (core.pyx). That meant buyers needed a
compiler toolchain before they could hear anything, and the file they paid for
was not the file PyPI installed. 2.2 dropped the extension: WAV reading is the
stdlib `wave` module and the STFT is a hand-written radix-2 FFT, so numpy is the
only dependency.

core.pyx is kept in the repository for history only and is not built.
"""

import os

from setuptools import setup

HERE = os.path.dirname(os.path.abspath(__file__))

README = os.path.join(HERE, "README.md")
long_desc = ""
if os.path.exists(README):
    with open(README, encoding="utf-8") as f:
        long_desc = f.read()

setup(
    name="speech-denoise",
    version="2.2.4",
    description=(
        "Remove background noise from audio, or clean up a whole podcast "
        "episode to -16 LUFS / -1.5 dBTP in one command."
    ),
    long_description=long_desc,
    long_description_content_type="text/markdown",
    author="Chengjiao Long",
    license="Free for personal use; commercial licence USD 9",
    python_requires=">=3.9",
    packages=["speech_denoise"],
    install_requires=["numpy>=1.21"],
    entry_points={
        "console_scripts": [
            "speech-denoise=speech_denoise:cli",
        ],
    },
    classifiers=[
        "Programming Language :: Python :: 3",
        "Operating System :: OS Independent",
        "Topic :: Multimedia :: Sound/Audio :: Analysis",
    ],
    keywords=[
        "denoise", "noise reduction", "background noise",
        "remove background noise from audio", "podcast", "podcast editing",
        "loudness normalization", "lufs", "true peak", "hiss", "hum",
    ],
)
