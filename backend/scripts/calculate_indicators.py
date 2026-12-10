"""Forwarder to root scripts/calculate_indicators.py."""
import sys
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent.parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from scripts.calculate_indicators import main

if __name__ == "__main__":
    main()

