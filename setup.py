"""
Build script.

Two paths:
  1. core.c present  -> compile C directly. End users installed from sdist
                        never need Cython, just a C compiler.
  2. only core.pyx   -> cythonize locally.

The package is a single module inside the speech_denoise/ directory.
"""

import os
from setuptools import setup, Extension
import numpy

HERE = os.path.dirname(os.path.abspath(__file__))

HAVE_C = os.path.exists(os.path.join(HERE, "core.c"))
HAVE_PYX = os.path.exists(os.path.join(HERE, "core.pyx"))

if HAVE_C:
    ext_modules = [
        Extension(
            "speech_denoise.core",
            sources=[os.path.join(HERE, "core.c")],
            include_dirs=[numpy.get_include()],
        )
    ]
elif HAVE_PYX:
    from Cython.Build import cythonize
    ext_modules = cythonize(
        [Extension("speech_denoise.core",
                   sources=[os.path.join(HERE, "core.pyx")],
                   include_dirs=[numpy.get_include()])],
        compiler_directives={
            "language_level": "3",
            "boundscheck": False,
            "wraparound": False,
        },
    )
else:
    raise SystemExit("Neither core.c nor core.pyx found next to setup.py.")

README = os.path.join(HERE, "README.md")
long_desc = ""
if os.path.exists(README):
    with open(README, encoding="utf-8") as f:
        long_desc = f.read()

setup(
    name="speech-denoise",
    version="2.0.0",
    description=(
        "Remove background noise from audio, or clean up a whole podcast "
        "episode to -16 LUFS / -1.5 dBTP in one command."
    ),
    long_description=long_desc,
    long_description_content_type="text/markdown",
    author="Chengjiao Long",
    license="Free for personal use; commercial licence USD 9",
    python_requires=">=3.9",
    py_modules=["speech_denoise"],
    ext_modules=ext_modules,
    install_requires=[
        "numpy>=1.21",
        "scipy>=1.9",
        "librosa>=0.10",
        "soundfile>=0.12",
    ],
    entry_points={
        "console_scripts": [
            "speech-denoise=speech_denoise:main",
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
