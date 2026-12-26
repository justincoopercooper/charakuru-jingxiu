"""Pass 1 fixed entry point: thin wrapper delegating to multiview_batch.py.

Kept for backwards compatibility with skill commands referencing pass1_shape.py.
"""
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import multiview_batch

if __name__ == "__main__":
    multiview_batch.main()
