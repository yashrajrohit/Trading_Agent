"""
Post-Audit Defect Remediation Regression Tests (Fixes 1–6).
Covers database health check, unique CLI task dispatch, Windows-safe log rollover,
TATAMOTORS.NS missing-data honesty, incomplete Stock.sector constraints/warnings,
and requirements.txt dependency reconciliation.
"""

import concurrent.futures
import json
import re
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from backend.dashboard.adapters.platform_reader import PlatformReadOnlyReader
from backend.dashboard.services.dashboard_service import DashboardService
from backend.database import connection as db_conn
from backend.portfolio_construction.constraints.portfolio_constraints import PortfolioConstraintEngine
from backend.portfolio_construction.enums import MissingSectorBehavior
from backend.portfolio_construction.schemas import PortfolioCandidate
from backend.utils.logger import WindowsSafeRotatingFileHandler, setup_logger, shutdown_logging


def test_fix1_check_db_health_operational_and_failure_paths(monkeypatch):
    # Canonical healthy database must return True without NameError
    assert db_conn.check_db_health() is True

    # Failure path: unreachable or broken engine raises exception -> logs & returns False
    broken_engine = MagicMock()
    broken_engine.connect.side_effect = RuntimeError("simulated connection failure")
    monkeypatch.setattr(db_conn, "engine", broken_engine)
    assert db_conn.check_db_health() is False


def test_fix2_cli_task_uniqueness_and_ps05_ps09_separation():
    root = Path(__file__).resolve().parent.parent
    src = (root / "main.py").read_text(encoding="utf-8")
    m = re.search(r"choices=\[(.*?)\]", src, re.S)
    assert m is not None
    choices = re.findall(r'"([a-z0-9\-]+)"', m.group(1))
    assert len(choices) == len(set(choices)), "Duplicate CLI choices remain in main.py"
    assert "portfolio-report" in choices
    assert "portfolio-monitoring-report" in choices
    assert "portfolio-construction-report" in choices
    assert 'elif args.task == "portfolio-construction-report":' in src
    assert src.count('args.task == "portfolio-report"') == 0  # replaced cleanly with tuple membership


def test_fix3_windows_safe_single_handler_and_concurrent_rollover(tmp_path: Path):
    shutdown_logging()
    log_p = tmp_path / "isolated_roll.log"
    try:
        l1 = setup_logger("remed_mod_one", log_file=log_p)
        l2 = setup_logger("remed_mod_two", log_file=log_p)
        l1_dup = setup_logger("remed_mod_one", log_file=log_p)

        assert l1 is l1_dup
        f_handlers_1 = [h for h in l1.handlers if isinstance(h, WindowsSafeRotatingFileHandler)]
        f_handlers_2 = [h for h in l2.handlers if isinstance(h, WindowsSafeRotatingFileHandler)]
        assert len(f_handlers_1) == 1
        assert len(f_handlers_2) == 1
        assert f_handlers_1[0] is f_handlers_2[0]

        shared_h = f_handlers_1[0]
        shared_h.maxBytes = 400
        with concurrent.futures.ThreadPoolExecutor(max_workers=4) as ex:
            futs = [
                ex.submit((l1 if idx % 2 == 0 else l2).info, f"Record {idx} " + ("A" * 60))
                for idx in range(36)
            ]
            for fut in futs:
                fut.result()

        rotated = sorted(tmp_path.glob("isolated_roll.log*"))
        assert len(rotated) >= 2
    finally:
        shutdown_logging()


def test_fix4_and_fix5_tatamotors_gap_and_incomplete_sector_honesty():
    root = Path(__file__).resolve().parent.parent
    gap_rec = json.loads((root / "reports" / "data_quality" / "TATAMOTORS_DATA_GAP_RECORD.json").read_text(encoding="utf-8"))
    sec_rec = json.loads((root / "reports" / "data_quality" / "SECTOR_METADATA_AUDIT_RECORD.json").read_text(encoding="utf-8"))
    assert gap_rec["symbol"] == "TATAMOTORS.NS"
    assert sec_rec["stocks_with_authoritative_sector"] == 0

    reader = PlatformReadOnlyReader()
    mkt = reader.get_market_overview(limit_bars=10)
    assert "TATAMOTORS.NS" in mkt.missing_or_inactive_symbols
    assert mkt.available_constituents == 49
    assert mkt.sector_coverage.get("UNKNOWN_MISSING", 0) == 50

    ov, _ = DashboardService().get_overview(force_refresh=True)
    assert any("TATAMOTORS.NS" in w for w in ov.key_findings_warnings)
    assert any("Stock.sector" in w for w in ov.key_findings_warnings)

    # PS-09 constraint validator must never claim complete sector validation when sector_is_missing=True
    cands = [
        PortfolioCandidate(
            candidate_id="C1",
            symbol="RELIANCE.NS",
            nse_symbol="RELIANCE",
            strategy_id="trend_following",
            signal_id="S1",
            decision_date="2026-10-30",
            decision_timestamp_utc="2026-10-30T10:30:00+00:00",
            entry_price=1300.0,
            stop_loss=1240.0,
            target_price=1420.0,
            adv_shares_20d=5_000_000.0,
            sector=None,
            sector_is_missing=True,
            industry="Oil, Gas & Consumable Fuels",
            industry_is_missing=False,
        )
    ]
    eng = PortfolioConstraintEngine()
    assert eng.config.constraints.missing_sector_behavior == MissingSectorBehavior.ALLOW_WITH_WARNING
    rep = eng.validate({"RELIANCE.NS": 0.10}, cands)
    sec_chk = next(c for c in rep.checks if c.constraint_name == "max_sector_weight_pct")
    assert sec_chk.passed is False
    assert sec_chk.severity == "SOFT"
    assert "INCOMPLETE_SECTOR_VALIDATION" in sec_chk.details
    assert rep.is_feasible is True
    assert rep.soft_warnings >= 1


def test_fix6_requirements_txt_covers_runtime_and_dashboard_packages():
    root = Path(__file__).resolve().parent.parent
    reqs = (root / "requirements.txt").read_text(encoding="utf-8").lower()
    for needed in [
        "yfinance",
        "pandas",
        "numpy",
        "sqlalchemy",
        "pyarrow",
        "pydantic",
        "scipy",
        "scikit-learn",
        "beautifulsoup4",
        "fastapi",
        "uvicorn",
        "httpx",
        "pytest",
    ]:
        assert needed in reqs, f"Missing '{needed}' in requirements.txt"
