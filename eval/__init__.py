"""Evaluation harness for photo-calorie-range.

Importing this package puts the repository's ``src/`` folder on ``sys.path`` so the
core package (``calorie_range``) resolves without being installed.
"""
import os
import sys

_SRC = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src")
if os.path.isdir(_SRC) and _SRC not in sys.path:
    sys.path.insert(0, _SRC)
