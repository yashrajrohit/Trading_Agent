"""Forwarder to root scripts/fetch_all_data.py."""
import sys
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent.parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from scripts.fetch_all_data import main

if __name__ == "__main__":
    main()

