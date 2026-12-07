"""Entry point for `python -m speech_denoise`."""
import sys

from .core import main

if __name__ == "__main__":
    sys.exit(main(sys.argv))
