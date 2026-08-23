"""Shared setup for the test suite: put the project root on the import path.

Every test module starts by importing this. Without it, `import config` only
works when the tests happen to be run from the project root, which makes the
suite fail for reasons that have nothing to do with the code under test.
"""
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
STUB_DIR = Path(__file__).resolve().parent / "stubs"

if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))


def use_stubs() -> None:
    """Make `import streamlit` and `import plotly` resolve to the test stubs.

    Inserted at the FRONT of sys.path, which means the stubs win even when the
    real libraries are installed. That is deliberate: the suite must behave the
    same on a laptop with Streamlit installed and in CI without it, and what is
    being tested is app.py's logic rather than Streamlit's rendering.
    """
    if str(STUB_DIR) not in sys.path:
        sys.path.insert(0, str(STUB_DIR))
