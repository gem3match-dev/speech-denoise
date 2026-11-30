"""
发布用 setup.py

策略：
- sdist 里放 core.c（不是 core.pyx）—— 用户装的时候直接编译 C，不需要 Cython
- wheel 里放编译好的 .pyd / .so —— 有 wheel 的平台直接装，无需编译
- 源码 .pyx 不进 sdist（保留在本地）

这样：
  Windows Py3.12   用 wheel，秒装
  Linux / Mac / 其他 Python 版本  用 sdist，pip 自动编译 core.c
  三个平台都有产品，而 .pyx 不公开
"""

import os
import sys

from setuptools import setup, Extension
import numpy

# If core.c exists we compile C directly (no Cython needed at install time).
# Otherwise fall back to cythonize for local development.
HAVE_C = os.path.exists("core.c")
HAVE_PYX = os.path.exists("core.pyx")

if HAVE_C:
    ext_modules = [
        Extension(
            "speech_denoise.core",
            sources=["core.c"],
            include_dirs=[numpy.get_include()],
        )
    ]
elif HAVE_PYX:
    from Cython.Build import cythonize
    ext_modules = cythonize(
        [Extension("speech_denoise.core",
                   sources=["core.pyx"],
                   include_dirs=[numpy.get_include()])],
        compiler_directives={
            "language_level": "3",
            "boundscheck": False,
            "wraparound": False,
        },
    )
else:
    raise SystemExit("Neither core.c nor core.pyx found.")

setup(
    name="speech-denoise",
    version="2.0.0",
    description=(
        "Remove background noise from audio, or clean up a whole podcast "
        "episode to -16 LUFS / -1.5 dBTP in one command."
    ),
    long_description=open("README.md", encoding="utf-8").read()
        if os.path.exists("README.md") else "",
    long_description_content_type="text/markdown",
    author="Chengjiao Long",
    license="Free for personal use; commercial licence USD 9",
    python_requires=">=3.9",
    packages=["speech_denoise"],
    package_dir={"speech_denoise": "."},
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
        "License :: Other/Proprietary License",
        "Operating System :: OS Independent",
        "Topic :: Multimedia :: Sound/Audio :: Analysis",
        "Topic :: Multimedia :: Sound/Audio :: Conversion",
    ],
    keywords=[
        "denoise", "noise reduction", "background noise",
        "remove background noise from audio", "podcast", "podcast editing",
        "loudness normalization", "lufs", "true peak", "hiss", "hum",
        "audio restoration", "speech enhancement",
    ],
)
