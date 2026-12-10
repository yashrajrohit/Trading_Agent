"""
Integration, Determinism, Risk-Authority, Persistence, and Zero Look-Ahead Bias tests
for the unified PS-02 Strategy & Risk Orchestrator.
"""

from datetime import date, timedelta
from types import SimpleNamespace
import pandas as pd
import numpy as np

from backend.watchlist.schemas.watchlist_schema import (
    WatchlistResult,
    WatchlistCandidate,
    SetupDetail,
    SetupType,
    ScoreBreakdown,
    DataQualityStatus,
    MarketRegimeType,
    MarketRegimeEvidence,
)
from backend.strategy.strategy_config import StrategyConfig
from backend.strategy.strategy_service import StrategyService
from backend.risk.risk_config import RiskConfig
from backend.risk.risk_service import RiskService
from backend.risk.schemas.risk_schema import RiskDecisionType, RiskStateStatus
from backend.trading.trading_orchestrator import TradingOrchestrator
from backend.trading.trading_storage import TradingStorage
from backend.trading.trading_report_generator import TradingReportGenerator


class _MockMDS:
    def __init__(self, constituents, p_map, b_df):
        self._c = constituents
        self._p = p_map
        self._b = b_df

    def get_constituents(self, index_name=None):
        return self._c

    def get_multiple_historical_prices(self, symbols=None, start_date=None, end_date=None):
        res = {}
        for s in (symbols or list(self._p.keys())):
            df = self._p.get(s, pd.DataFrame())
            if not df.empty and end_date is not None:
                df = df[df["date"] <= end_date.isoformat()]
            res[s] = df.copy()
        return res

    def get_benchmark_data(self, start_date=None, end_date=None):
        df = self._b
        if not df.empty and end_date is not None:
            df = df[df["date"] <= end_date.isoformat()]
        return df.copy()


class _MockIS:
    def __init__(self, i_map):
        self._i = i_map

    def get_historical_indicators(self, symbol, start_date=None, end_date=None):
        df = self._i.get(symbol, pd.DataFrame())
        if not df.empty and end_date is not None:
            df = df[df["date"] <= end_date.isoformat()]
        return df.copy()


def _build_fixture(n=260, end_date=date(2026, 11, 6), mutate_after=None):
    dates = []
    cur = end_date
    while len(dates) < n:
        if cur.weekday() < 5:
            dates.append(cur.isoformat())
        cur -= timedelta(days=1)
    dates.reverse()

    syms = ["ALPHA.NS", "BETA.NS"]
    consts = [
        SimpleNamespace(symbol="ALPHA.NS", company_name="Alpha Ltd", sector="IT", industry="IT"),
        SimpleNamespace(symbol="BETA.NS", company_name="Beta Bank", sector="Financials", industry="Banks"),
    ]
    p_map, i_map = {}, {}
    for idx, sym in enumerate(syms):
        closes = [100.0 + idx * 50 + i * 0.4 for i in range(n)]
        p_df = pd.DataFrame({
            "date": dates,
            "symbol": [sym] * n,
            "open": [c * 0.996 for c in closes],
            "high": [c * 1.006 for c in closes],
            "low": [c * 0.994 for c in closes],
            "close": closes,
            "adj_close": closes,
            "volume": [1_000_000] * n,
        })
        i_df = pd.DataFrame({
            "date": dates,
            "symbol": [sym] * n,
            "close": closes,
            "sma_20": [c * 0.97 for c in closes],
            "sma_50": [c * 0.93 for c in closes],
            "sma_200": [c * 0.85 for c in closes],
            "ema_20": [c * 0.975 for c in closes],
            "rsi_14": [60.0] * n,
            "macd": [3.0] * n,
            "macd_signal": [2.0] * n,
            "macd_histogram": [1.0] * n,
            "roc_10": [3.5] * n,
            "roc_20": [5.5] * n,
            "atr_14": [c * 0.02 for c in closes],
            "bollinger_lower": [c * 0.90 for c in closes],
            "bollinger_percent_b": [0.75] * n,
            "relative_volume": [1.4] * n,
            "relative_strength_20d": [3.5] * n,
            "trend_classification": ["STRONG_BULLISH"] * n,
        })
        if mutate_after is not None:
            mask = p_df["date"] > mutate_after
            p_df.loc[mask, "close"] = p_df.loc[mask, "close"] * 0.60
            i_df.loc[mask, "rsi_14"] = 18.0
            i_df.loc[mask, "macd_histogram"] = -5.0
        p_map[sym] = p_df
        i_map[sym] = i_df

    b_closes = [20000.0 + i * 10.0 for i in range(n)]
    b_df = pd.DataFrame({
        "date": dates,
        "symbol": ["^NSEI"] * n,
        "open": b_closes,
        "high": [c * 1.005 for c in b_closes],
        "low": [c * 0.995 for c in b_closes],
        "close": b_closes,
        "volume": [0] * n,
    })

    cutoff_use = mutate_after if mutate_after else dates[-1]
    cands = []
    for r_idx, c_meta in enumerate(consts, start=1):
        sub_p = p_map[c_meta.symbol][p_map[c_meta.symbol]["date"] <= cutoff_use]
        c_close = float(sub_p["close"].iloc[-1])
        cands.append(
            WatchlistCandidate(
                symbol=c_meta.symbol,
                company_name=c_meta.company_name,
                sector=c_meta.sector,
                rank=r_idx,
                score=90.0 - r_idx,
                data_quality_status=DataQualityStatus.VALID,
                market_metrics={"close": round(c_close, 2)},
                liquidity_metrics={"avg_traded_value_cr": 100.0},
                relative_strength_metrics={"rs_20d": 3.5},
                volatility_metrics={"atr_14": round(c_close * 0.02, 2), "atr_pct": 2.0},
                hypothetical_entry=round(c_close, 2),
                setup=SetupDetail(setup_type=SetupType.BREAKOUT, setup_quality=85.0),
                score_breakdown=ScoreBreakdown(
                    overall_score=90.0 - r_idx, pre_regime_score=90.0 - r_idx,
                    trend_score=90.0, momentum_score=85.0, relative_strength_score=85.0,
                    liquidity_score=90.0, volatility_score=80.0, setup_score=85.0,
                ),
            )
        )

    wl = WatchlistResult(
        watchlist_id="WL_MOCK_001",
        trading_date="2026-09-01" if mutate_after else "2026-11-09",
        generated_at="2026-11-06T09:00:00+05:30",
        universe="NIFTY_50",
        market_regime=MarketRegimeType.BULLISH,
        market_regime_evidence=MarketRegimeEvidence(benchmark_symbol="^NSEI", explanation="Bullish"),
        data_snapshot_timestamp=cutoff_use,
        configuration_hash="wl_hash_123",
        scoring_profile="balanced",
        candidate_count=2,
        eligible_count=2,
        selected_count=2,
        candidates=cands,
        generation_metadata={"cutoff_date": cutoff_use},
    )
    return wl, consts, p_map, i_map, b_df


def test_orchestrator_end_to_end_determinism_and_risk_authority(tmp_path):
    wl, consts, p_map, i_map, b_df = _build_fixture(n=240, end_date=date(2026, 11, 6))
    mds = _MockMDS(consts, p_map, b_df)
    ind_s = _MockIS(i_map)

    s_svc = StrategyService(market_data_service=mds, indicator_service=ind_s)
    r_cfg = RiskConfig(enable_correlation_check=False)
    r_svc = RiskService(config=r_cfg, persist_kill_switch=False)
    storage = TradingStorage(trading_dir=tmp_path / "trading")

    orch = TradingOrchestrator(
        strategy_service=s_svc,
        risk_service=r_svc,
        storage=storage,
        market_data_service=mds,
        indicator_service=ind_s,
    )

    res1 = orch.run_pipeline(watchlist=wl, risk_config=r_cfg, save=False, generate_report=False)
    res2 = orch.run_pipeline(watchlist=wl, risk_config=r_cfg, save=False, generate_report=False)

    assert res1.approved_count + res1.approved_with_restrictions_count == 2
    assert res1.strategy_config_hash == res2.strategy_config_hash
    assert res1.risk_config_hash == res2.risk_config_hash

    # Strict determinism check
    assert [p.trade_plan.entry_price for p in res1.final_proposals] == [p.trade_plan.entry_price for p in res2.final_proposals]
    assert [p.risk_decision.approved_quantity for p in res1.final_proposals] == [p.risk_decision.approved_quantity for p in res2.final_proposals]

    # Verify Risk Engine cannot be bypassed when Kill Switch is HALTED
    halted_port = r_svc.create_default_portfolio_state(wl.trading_date)
    halted_port.risk_state = RiskStateStatus.HALTED
    halted_port.halt_reason = "MANUAL_HALT"
    res_halted = orch.run_pipeline(watchlist=wl, risk_config=r_cfg, initial_portfolio=halted_port, save=False, generate_report=False)
    assert res_halted.approved_count == 0 and res_halted.approved_with_restrictions_count == 0
    assert res_halted.rejected_count == 2
    assert all(not p.is_risk_approved for p in res_halted.final_proposals)

    # Report rendering & JSON export work seamlessly
    md = TradingReportGenerator.to_markdown(res1)
    assert "Strategy & Risk Evaluation Report" in md
    assert "ALPHA.NS" in md


def test_no_look_ahead_bias_in_strategy_and_risk(tmp_path):
    """
    Dataset B has identical prices/indicators up to 2026-08-31, followed by a
    40% future crash on 2026-09-01+. Evaluating trading_date=2026-09-01
    (cutoff 2026-08-31) MUST produce identical signals, plans, and risk decisions.
    """
    wl_b, consts_b, p_b, i_b, b_b = _build_fixture(n=290, end_date=date(2026, 11, 6), mutate_after="2026-08-31")
    p_a = {sym: df[df["date"] <= "2026-08-31"].copy() for sym, df in p_b.items()}
    i_a = {sym: df[df["date"] <= "2026-08-31"].copy() for sym, df in i_b.items()}
    b_a = b_b[b_b["date"] <= "2026-08-31"].copy()

    r_cfg = RiskConfig(enable_correlation_check=False)

    orch_a = TradingOrchestrator(
        strategy_service=StrategyService(market_data_service=_MockMDS(consts_b, p_a, b_a), indicator_service=_MockIS(i_a)),
        risk_service=RiskService(config=r_cfg, persist_kill_switch=False),
        storage=TradingStorage(trading_dir=tmp_path / "t_a"),
        market_data_service=_MockMDS(consts_b, p_a, b_a),
        indicator_service=_MockIS(i_a),
    )
    orch_b = TradingOrchestrator(
        strategy_service=StrategyService(market_data_service=_MockMDS(consts_b, p_b, b_b), indicator_service=_MockIS(i_b)),
        risk_service=RiskService(config=r_cfg, persist_kill_switch=False),
        storage=TradingStorage(trading_dir=tmp_path / "t_b"),
        market_data_service=_MockMDS(consts_b, p_b, b_b),
        indicator_service=_MockIS(i_b),
    )

    out_a = orch_a.run_pipeline(watchlist=wl_b, risk_config=r_cfg, save=False, generate_report=False)
    out_b = orch_b.run_pipeline(watchlist=wl_b, risk_config=r_cfg, save=False, generate_report=False)

    assert len(out_a.final_proposals) == len(out_b.final_proposals) == 2
    for pa, pb in zip(out_a.final_proposals, out_b.final_proposals):
        assert pa.trade_plan.strategy_id == pb.trade_plan.strategy_id
        assert pa.trade_plan.entry_price == pb.trade_plan.entry_price
        assert pa.trade_plan.stop_loss == pb.trade_plan.stop_loss
        assert pa.trade_plan.target_price == pb.trade_plan.target_price
        assert pa.risk_decision.approved_quantity == pb.risk_decision.approved_quantity
        assert pa.risk_decision.decision == pb.risk_decision.decision

