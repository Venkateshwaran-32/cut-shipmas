"""Offline tests. Puts ``src/`` on ``sys.path`` so nothing needs installing.

Run from the repository root:

    python -m unittest discover -s tests -t .
"""
import os
import sys

SRC = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src")
if SRC not in sys.path:
    sys.path.insert(0, SRC)
