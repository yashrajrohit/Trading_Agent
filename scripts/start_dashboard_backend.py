"""
Safe Local-Only FastAPI Launcher for PS-12 Quant Research Dashboard.
Binds strictly to 127.0.0.1 and never starts duplicate market-data collectors or trading loops.
"""

import argparse
import sys
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

import uvicorn

from backend.dashboard.api.app import create_dashboard_app
from backend.dashboard.config import DashboardConfig
from backend.database.connection import init_db


def main() -> None:
    parser = argparse.ArgumentParser(description="Start PS-12 Quant Research Dashboard Backend (RESEARCH_ONLY)")
    parser.add_argument("--host", default="127.0.0.1", help="Bind address (restricted to localhost)")
    parser.add_argument("--port", type=int, default=8000, help="HTTP port (default: 8000)")
    args = parser.parse_args()

    if args.host not in {"127.0.0.1", "localhost"}:
        raise ValueError("PS-12 Dashboard strictly forbids non-localhost binding for security.")

    init_db()
    cfg = DashboardConfig(host=args.host, port=args.port)
    app = create_dashboard_app(cfg)
    uvicorn.run(app, host=cfg.host, port=cfg.port, log_level="info")


if __name__ == "__main__":
    main()

