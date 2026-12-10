"""
SQLAlchemy Database Models for Market Data Engine.
Provides schema definitions for SQLite storage of stocks, index membership,
fundamentals, financial statements, data quality logs, and collection runs.
"""

from datetime import datetime
from sqlalchemy import (
    Column,
    Integer,
    String,
    Float,
    Boolean,
    DateTime,
    Date,
    Text,
    ForeignKey,
    UniqueConstraint,
    Index,
)
from sqlalchemy.orm import declarative_base, relationship

Base = declarative_base()


class Stock(Base):
    """Represents an equity constituent with its master metadata."""
    __tablename__ = "stocks"

    symbol = Column(String(32), primary_key=True)  # Yahoo Finance symbol, e.g., 'RELIANCE.NS'
    nse_symbol = Column(String(32), unique=True, nullable=False, index=True)
    company_name = Column(String(255), nullable=False)
    isin = Column(String(32), nullable=True, index=True)
    industry = Column(String(128), nullable=True)
    sector = Column(String(128), nullable=True)
    is_active = Column(Boolean, default=True, nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)

    memberships = relationship("IndexMembership", back_populates="stock", cascade="all, delete-orphan")
    fundamentals = relationship("CompanyFundamental", back_populates="stock", cascade="all, delete-orphan")


class IndexMembership(Base):
    """Historical and active index membership record."""
    __tablename__ = "index_membership"

    id = Column(Integer, primary_key=True, autoincrement=True)
    index_name = Column(String(64), nullable=False, index=True)  # e.g., 'NIFTY 50'
    symbol = Column(String(32), ForeignKey("stocks.symbol"), nullable=False, index=True)
    is_active = Column(Boolean, default=True, nullable=False)
    joined_date = Column(Date, nullable=True)
    left_date = Column(Date, nullable=True)
    source = Column(String(128), nullable=False)
    retrieved_at = Column(DateTime, default=datetime.utcnow, nullable=False)

    stock = relationship("Stock", back_populates="memberships")

    __table_args__ = (
        UniqueConstraint("index_name", "symbol", "retrieved_at", name="uq_index_symbol_retrieval"),
        Index("idx_membership_active", "index_name", "is_active"),
    )


class CompanyFundamental(Base):
    """Snapshot of company fundamentals retrieved at a specific point in time."""
    __tablename__ = "company_fundamentals"

    id = Column(Integer, primary_key=True, autoincrement=True)
    symbol = Column(String(32), ForeignKey("stocks.symbol"), nullable=False, index=True)
    retrieved_at = Column(DateTime, default=datetime.utcnow, nullable=False, index=True)

    # A. Company information
    company_name = Column(String(255), nullable=True)
    sector = Column(String(128), nullable=True)
    industry = Column(String(128), nullable=True)
    website = Column(String(255), nullable=True)
    country = Column(String(64), nullable=True)
    market_cap = Column(Float, nullable=True)
    currency = Column(String(16), default="INR", nullable=True)
    exchange = Column(String(32), nullable=True)
    business_description = Column(Text, nullable=True)

    # B. Valuation metrics
    trailing_pe = Column(Float, nullable=True)
    forward_pe = Column(Float, nullable=True)
    price_to_book = Column(Float, nullable=True)
    peg_ratio = Column(Float, nullable=True)
    eps = Column(Float, nullable=True)
    enterprise_value = Column(Float, nullable=True)
    enterprise_to_ebitda = Column(Float, nullable=True)

    # C. Profitability metrics
    return_on_equity = Column(Float, nullable=True)
    return_on_assets = Column(Float, nullable=True)
    profit_margin = Column(Float, nullable=True)
    operating_margin = Column(Float, nullable=True)
    gross_margin = Column(Float, nullable=True)

    # D. Financial health
    total_debt = Column(Float, nullable=True)
    total_cash = Column(Float, nullable=True)
    debt_to_equity = Column(Float, nullable=True)
    current_ratio = Column(Float, nullable=True)
    quick_ratio = Column(Float, nullable=True)
    free_cash_flow = Column(Float, nullable=True)

    # E. Growth metrics
    revenue_growth = Column(Float, nullable=True)
    earnings_growth = Column(Float, nullable=True)
    quarterly_revenue_growth = Column(Float, nullable=True)
    quarterly_earnings_growth = Column(Float, nullable=True)

    # F. Dividend metrics
    dividend_yield = Column(Float, nullable=True)
    payout_ratio = Column(Float, nullable=True)
    annual_dividend_rate = Column(Float, nullable=True)

    # Raw payload for auditing
    raw_info_json = Column(Text, nullable=True)

    stock = relationship("Stock", back_populates="fundamentals")

    __table_args__ = (
        Index("idx_fundamentals_symbol_date", "symbol", "retrieved_at"),
    )


class AnnualFinancialStatement(Base):
    """Annual income statement, balance sheet, and cash flow items."""
    __tablename__ = "annual_financial_statements"

    id = Column(Integer, primary_key=True, autoincrement=True)
    symbol = Column(String(32), nullable=False, index=True)
    statement_type = Column(String(32), nullable=False, index=True)  # 'income_statement', 'balance_sheet', 'cash_flow'
    period_ending = Column(Date, nullable=False, index=True)
    metric_name = Column(String(128), nullable=False, index=True)
    metric_value = Column(Float, nullable=True)
    currency = Column(String(16), default="INR", nullable=True)
    retrieved_at = Column(DateTime, default=datetime.utcnow, nullable=False)

    __table_args__ = (
        UniqueConstraint("symbol", "statement_type", "period_ending", "metric_name", name="uq_annual_statement_item"),
        Index("idx_annual_stmt_lookup", "symbol", "statement_type", "period_ending"),
    )


class QuarterlyFinancialStatement(Base):
    """Quarterly income statement, balance sheet, and cash flow items."""
    __tablename__ = "quarterly_financial_statements"

    id = Column(Integer, primary_key=True, autoincrement=True)
    symbol = Column(String(32), nullable=False, index=True)
    statement_type = Column(String(32), nullable=False, index=True)  # 'income_statement', 'balance_sheet', 'cash_flow'
    period_ending = Column(Date, nullable=False, index=True)
    metric_name = Column(String(128), nullable=False, index=True)
    metric_value = Column(Float, nullable=True)
    currency = Column(String(16), default="INR", nullable=True)
    retrieved_at = Column(DateTime, default=datetime.utcnow, nullable=False)

    __table_args__ = (
        UniqueConstraint("symbol", "statement_type", "period_ending", "metric_name", name="uq_quarterly_statement_item"),
        Index("idx_quarterly_stmt_lookup", "symbol", "statement_type", "period_ending"),
    )


class DataQualityLog(Base):
    """Validation report records for prices, fundamentals, and statements."""
    __tablename__ = "data_quality_logs"

    id = Column(Integer, primary_key=True, autoincrement=True)
    symbol = Column(String(32), nullable=False, index=True)
    check_date = Column(DateTime, default=datetime.utcnow, nullable=False, index=True)
    dataset_type = Column(String(32), nullable=False)  # 'price', 'fundamental', 'financial_statement'
    status = Column(String(16), nullable=False, index=True)  # 'VALID', 'PARTIAL', 'STALE', 'INVALID', 'FAILED'
    missing_fields = Column(Text, nullable=True)  # JSON list
    issue_details = Column(Text, nullable=True)
    last_data_timestamp = Column(DateTime, nullable=True)

    __table_args__ = (
        Index("idx_quality_symbol_dataset", "symbol", "dataset_type"),
    )


class CollectionRun(Base):
    """Audit log for automated and manual data collection jobs."""
    __tablename__ = "collection_runs"

    id = Column(Integer, primary_key=True, autoincrement=True)
    run_id = Column(String(64), unique=True, nullable=False, index=True)
    task_name = Column(String(64), nullable=False)
    universe = Column(String(32), nullable=False)
    started_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    finished_at = Column(DateTime, nullable=True)
    duration_seconds = Column(Float, nullable=True)
    total_symbols = Column(Integer, default=0, nullable=False)
    successful_symbols = Column(Integer, default=0, nullable=False)
    partial_symbols = Column(Integer, default=0, nullable=False)
    failed_symbols = Column(Integer, default=0, nullable=False)
    records_count = Column(Integer, default=0, nullable=False)
    status = Column(String(32), default="RUNNING", nullable=False)  # 'RUNNING', 'COMPLETED', 'PARTIAL_SUCCESS', 'FAILED'
    error_summary = Column(Text, nullable=True)


class DataSourceMetadata(Base):
    """Tracks availability and health of external data feeds."""
    __tablename__ = "data_source_metadata"

    id = Column(Integer, primary_key=True, autoincrement=True)
    source_name = Column(String(64), nullable=False, index=True)  # 'NSE_ARCHIVE', 'YAHOO_FINANCE'
    resource_identifier = Column(String(128), nullable=False, index=True)  # 'NIFTY_50_LIST', 'RELIANCE.NS'
    last_successful_fetch = Column(DateTime, nullable=True)
    last_attempt_fetch = Column(DateTime, nullable=True)
    status = Column(String(32), default="ACTIVE", nullable=False)
    details = Column(Text, nullable=True)

    __table_args__ = (
        UniqueConstraint("source_name", "resource_identifier", name="uq_source_resource"),
    )


class ScannerRun(Base):
    """Audit log and metadata for stock scanner and ranking runs."""
    __tablename__ = "scanner_runs"

    id = Column(Integer, primary_key=True, autoincrement=True)
    scan_id = Column(String(64), unique=True, nullable=False, index=True)
    scan_date = Column(Date, nullable=False, index=True)
    universe = Column(String(32), nullable=False, index=True)
    total_scanned = Column(Integer, default=0, nullable=False)
    eligible_count = Column(Integer, default=0, nullable=False)
    excluded_count = Column(Integer, default=0, nullable=False)
    execution_time_sec = Column(Float, nullable=True)
    config_hash = Column(String(64), nullable=False)
    config_json = Column(Text, nullable=True)
    summary_json = Column(Text, nullable=True)
    status = Column(String(32), default="COMPLETED", nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)

    rankings = relationship("StockRankingRecord", back_populates="run", cascade="all, delete-orphan")


class StockRankingRecord(Base):
    """Persisted stock ranking snapshot."""
    __tablename__ = "stock_rankings"

    id = Column(Integer, primary_key=True, autoincrement=True)
    scan_id = Column(String(64), ForeignKey("scanner_runs.scan_id"), nullable=False, index=True)
    scan_date = Column(Date, nullable=False, index=True)
    symbol = Column(String(32), nullable=False, index=True)
    rank = Column(Integer, nullable=False, index=True)
    overall_score = Column(Float, nullable=False)
    coverage = Column(Float, nullable=False)
    eligibility_status = Column(String(32), nullable=False)
    momentum_score = Column(Float, nullable=True)
    fundamental_score = Column(Float, nullable=True)
    trend_score = Column(Float, nullable=True)
    volume_score = Column(Float, nullable=True)
    volatility_score = Column(Float, nullable=True)
    verdict = Column(String(64), nullable=True)
    explanation_json = Column(Text, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)

    run = relationship("ScannerRun", back_populates="rankings")

    __table_args__ = (
        UniqueConstraint("scan_id", "symbol", name="uq_scan_stock"),
        Index("idx_rankings_date_rank", "scan_date", "rank"),
    )


class WatchlistRun(Base):
    """Audit log and metadata for pre-market watchlist generation runs."""
    __tablename__ = "watchlist_runs"

    id = Column(Integer, primary_key=True, autoincrement=True)
    watchlist_id = Column(String(64), unique=True, nullable=False, index=True)
    trading_date = Column(Date, nullable=False, index=True)
    generated_at = Column(String(64), nullable=False)
    timezone = Column(String(64), default="Asia/Kolkata", nullable=False)
    universe = Column(String(32), nullable=False, index=True)
    benchmark = Column(String(32), nullable=False)
    market_regime = Column(String(32), nullable=False)
    scanner_run_id = Column(String(64), nullable=True)
    configuration_hash = Column(String(64), nullable=False)
    scoring_profile = Column(String(64), nullable=False)
    candidate_count = Column(Integer, default=0, nullable=False)
    eligible_count = Column(Integer, default=0, nullable=False)
    selected_count = Column(Integer, default=0, nullable=False)
    rejected_count = Column(Integer, default=0, nullable=False)
    status = Column(String(32), default="COMPLETED", nullable=False)
    data_snapshot_timestamp = Column(String(64), nullable=True)
    payload_json = Column(Text, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)

    candidates = relationship("WatchlistCandidateRecord", back_populates="run", cascade="all, delete-orphan")
    rejected_candidates = relationship("WatchlistRejectedRecord", back_populates="run", cascade="all, delete-orphan")


class WatchlistCandidateRecord(Base):
    """Persisted selected watchlist candidate record."""
    __tablename__ = "watchlist_candidates"

    id = Column(Integer, primary_key=True, autoincrement=True)
    watchlist_id = Column(String(64), ForeignKey("watchlist_runs.watchlist_id"), nullable=False, index=True)
    trading_date = Column(Date, nullable=False, index=True)
    symbol = Column(String(32), nullable=False, index=True)
    rank = Column(Integer, nullable=False, index=True)
    score = Column(Float, nullable=False)
    setup_type = Column(String(32), nullable=False)
    data_quality_status = Column(String(32), nullable=False)
    hypothetical_entry = Column(Float, nullable=True)
    hypothetical_stop = Column(Float, nullable=True)
    hypothetical_target = Column(Float, nullable=True)
    risk_reward_ratio = Column(Float, nullable=True)
    candidate_json = Column(Text, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)

    run = relationship("WatchlistRun", back_populates="candidates")

    __table_args__ = (
        UniqueConstraint("watchlist_id", "symbol", name="uq_watchlist_candidate"),
        Index("idx_wl_cand_date_rank", "trading_date", "rank"),
    )


class WatchlistRejectedRecord(Base):
    """Persisted rejected candidate audit record for a watchlist run."""
    __tablename__ = "watchlist_rejected"

    id = Column(Integer, primary_key=True, autoincrement=True)
    watchlist_id = Column(String(64), ForeignKey("watchlist_runs.watchlist_id"), nullable=False, index=True)
    trading_date = Column(Date, nullable=False, index=True)
    symbol = Column(String(32), nullable=False, index=True)
    data_quality_status = Column(String(32), nullable=False)
    rejection_reasons_json = Column(Text, nullable=False)
    available_metrics_json = Column(Text, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)

    run = relationship("WatchlistRun", back_populates="rejected_candidates")

    __table_args__ = (
        UniqueConstraint("watchlist_id", "symbol", name="uq_watchlist_rejected"),
    )


class StrategyRun(Base):
    """Audit log and metadata for strategy evaluation & trade planning runs."""
    __tablename__ = "strategy_runs"

    id = Column(Integer, primary_key=True, autoincrement=True)
    run_id = Column(String(64), unique=True, nullable=False, index=True)
    trading_date = Column(Date, nullable=False, index=True)
    universe = Column(String(32), nullable=False, index=True)
    watchlist_id = Column(String(64), nullable=False, index=True)
    market_regime = Column(String(32), nullable=False)
    strategy_config_hash = Column(String(64), nullable=False)
    risk_config_hash = Column(String(64), nullable=False)
    risk_profile = Column(String(32), nullable=False)
    candidates_evaluated = Column(Integer, default=0, nullable=False)
    signals_generated = Column(Integer, default=0, nullable=False)
    valid_plans_count = Column(Integer, default=0, nullable=False)
    approved_count = Column(Integer, default=0, nullable=False)
    rejected_count = Column(Integer, default=0, nullable=False)
    status = Column(String(32), default="COMPLETED", nullable=False)
    evaluated_at = Column(String(64), nullable=False)
    payload_json = Column(Text, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)

    signals = relationship("StrategySignalRecord", back_populates="run", cascade="all, delete-orphan")
    plans = relationship("TradePlanRecord", back_populates="run", cascade="all, delete-orphan")
    decisions = relationship("RiskDecisionRecord", back_populates="run", cascade="all, delete-orphan")


class StrategySignalRecord(Base):
    """Persisted StrategySignal audit record."""
    __tablename__ = "strategy_signals"

    id = Column(Integer, primary_key=True, autoincrement=True)
    signal_id = Column(String(64), unique=True, nullable=False, index=True)
    run_id = Column(String(64), ForeignKey("strategy_runs.run_id"), nullable=False, index=True)
    watchlist_id = Column(String(64), nullable=False, index=True)
    trading_date = Column(Date, nullable=False, index=True)
    symbol = Column(String(32), nullable=False, index=True)
    strategy_id = Column(String(64), nullable=False, index=True)
    strategy_version = Column(String(32), nullable=False)
    signal_type = Column(String(32), nullable=False)
    direction = Column(String(16), nullable=False)
    reference_price = Column(Float, nullable=True)
    signal_strength = Column(Float, nullable=False)
    confidence = Column(Float, nullable=False)
    market_regime = Column(String(32), nullable=False)
    data_quality_status = Column(String(32), nullable=False)
    signal_json = Column(Text, nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)

    run = relationship("StrategyRun", back_populates="signals")


class TradePlanRecord(Base):
    """Persisted TradePlan proposal record."""
    __tablename__ = "trade_plans"

    id = Column(Integer, primary_key=True, autoincrement=True)
    trade_plan_id = Column(String(64), unique=True, nullable=False, index=True)
    signal_id = Column(String(64), ForeignKey("strategy_signals.signal_id"), nullable=False, index=True)
    run_id = Column(String(64), ForeignKey("strategy_runs.run_id"), nullable=False, index=True)
    watchlist_id = Column(String(64), nullable=False, index=True)
    trading_date = Column(Date, nullable=False, index=True)
    symbol = Column(String(32), nullable=False, index=True)
    strategy_id = Column(String(64), nullable=False)
    direction = Column(String(16), nullable=False)
    entry_price = Column(Float, nullable=True)
    stop_loss = Column(Float, nullable=True)
    target_price = Column(Float, nullable=True)
    reward_risk_ratio = Column(Float, nullable=True)
    plan_status = Column(String(32), nullable=False)
    plan_json = Column(Text, nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)

    run = relationship("StrategyRun", back_populates="plans")


class RiskDecisionRecord(Base):
    """Persisted RiskDecision audit record."""
    __tablename__ = "risk_decisions"

    id = Column(Integer, primary_key=True, autoincrement=True)
    risk_decision_id = Column(String(64), unique=True, nullable=False, index=True)
    trade_plan_id = Column(String(64), ForeignKey("trade_plans.trade_plan_id"), nullable=False, index=True)
    run_id = Column(String(64), ForeignKey("strategy_runs.run_id"), nullable=False, index=True)
    watchlist_id = Column(String(64), nullable=False, index=True)
    trading_date = Column(Date, nullable=False, index=True)
    symbol = Column(String(32), nullable=False, index=True)
    decision = Column(String(32), nullable=False, index=True)
    approved_quantity = Column(Integer, default=0, nullable=False)
    approved_capital = Column(Float, default=0.0, nullable=False)
    risk_amount = Column(Float, default=0.0, nullable=False)
    risk_percentage = Column(Float, default=0.0, nullable=False)
    risk_config_hash = Column(String(64), nullable=False)
    decision_json = Column(Text, nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)

    run = relationship("StrategyRun", back_populates="decisions")


class RiskKillSwitchState(Base):
    """Persistent Risk Kill Switch / Daily Loss Halt State."""
    __tablename__ = "risk_kill_switch_state"

    id = Column(Integer, primary_key=True, autoincrement=True)
    scope = Column(String(64), unique=True, nullable=False, default="GLOBAL_PAPER")
    risk_state = Column(String(32), nullable=False, default="ACTIVE")  # ACTIVE, HALTED
    trading_date = Column(Date, nullable=True)
    halt_reason = Column(Text, nullable=True)
    halted_at = Column(String(64), nullable=True)
    reset_at = Column(String(64), nullable=True)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)


class BacktestRunRecord(Base):
    """Metadata, configuration fingerprint, and summary metrics for a backtest run."""
    __tablename__ = "backtest_runs"

    id = Column(Integer, primary_key=True, autoincrement=True)
    backtest_id = Column(String(64), unique=True, nullable=False, index=True)
    backtest_name = Column(String(128), nullable=False)
    status = Column(String(32), default="PENDING", nullable=False, index=True)
    universe = Column(String(32), nullable=False, index=True)
    historical_universe_mode = Column(String(32), nullable=False)
    start_date = Column(Date, nullable=False)
    end_date = Column(Date, nullable=False)
    initial_capital = Column(Float, nullable=False)
    final_equity = Column(Float, nullable=True)
    total_return_pct = Column(Float, nullable=True)
    cagr_pct = Column(Float, nullable=True)
    maximum_drawdown_pct = Column(Float, nullable=True)
    sharpe_ratio = Column(Float, nullable=True)
    sortino_ratio = Column(Float, nullable=True)
    win_rate_pct = Column(Float, nullable=True)
    profit_factor = Column(Float, nullable=True)
    total_trades = Column(Integer, default=0, nullable=False)
    benchmark_return_pct = Column(Float, nullable=True)
    configuration_hash = Column(String(64), nullable=False)
    config_json = Column(Text, nullable=True)
    metrics_json = Column(Text, nullable=True)
    warnings_json = Column(Text, nullable=True)
    created_at = Column(String(64), nullable=False)
    completed_at = Column(String(64), nullable=True)

    orders = relationship("BacktestOrderRecord", back_populates="run", cascade="all, delete-orphan")
    fills = relationship("BacktestFillRecord", back_populates="run", cascade="all, delete-orphan")
    trades = relationship("BacktestTradeRecord", back_populates="run", cascade="all, delete-orphan")
    snapshots = relationship("BacktestSnapshotRecord", back_populates="run", cascade="all, delete-orphan")


class BacktestOrderRecord(Base):
    """Persisted simulated order for an isolated backtest run."""
    __tablename__ = "backtest_orders"

    id = Column(Integer, primary_key=True, autoincrement=True)
    order_id = Column(String(64), unique=True, nullable=False, index=True)
    backtest_id = Column(String(64), ForeignKey("backtest_runs.backtest_id"), nullable=False, index=True)
    trade_plan_id = Column(String(64), nullable=False)
    signal_id = Column(String(64), nullable=False)
    symbol = Column(String(32), nullable=False, index=True)
    order_type = Column(String(32), nullable=False)
    side = Column(String(16), nullable=False)
    quantity = Column(Integer, nullable=False)
    filled_quantity = Column(Integer, default=0, nullable=False)
    average_fill_price = Column(Float, nullable=True)
    order_status = Column(String(32), nullable=False)
    submitted_at = Column(String(64), nullable=False)
    order_json = Column(Text, nullable=False)

    run = relationship("BacktestRunRecord", back_populates="orders")


class BacktestFillRecord(Base):
    """Persisted simulated execution fill for a backtest run."""
    __tablename__ = "backtest_fills"

    id = Column(Integer, primary_key=True, autoincrement=True)
    fill_id = Column(String(64), unique=True, nullable=False, index=True)
    backtest_id = Column(String(64), ForeignKey("backtest_runs.backtest_id"), nullable=False, index=True)
    order_id = Column(String(64), nullable=False, index=True)
    symbol = Column(String(32), nullable=False)
    side = Column(String(16), nullable=False)
    quantity = Column(Integer, nullable=False)
    fill_price = Column(Float, nullable=False)
    slippage = Column(Float, default=0.0, nullable=False)
    transaction_cost = Column(Float, default=0.0, nullable=False)
    fill_timestamp = Column(String(64), nullable=False)
    fill_json = Column(Text, nullable=False)

    run = relationship("BacktestRunRecord", back_populates="fills")


class BacktestTradeRecord(Base):
    """Persisted completed round-trip trade from backtest."""
    __tablename__ = "backtest_trades"

    id = Column(Integer, primary_key=True, autoincrement=True)
    trade_id = Column(String(64), unique=True, nullable=False, index=True)
    backtest_id = Column(String(64), ForeignKey("backtest_runs.backtest_id"), nullable=False, index=True)
    symbol = Column(String(32), nullable=False, index=True)
    strategy_id = Column(String(64), nullable=False, index=True)
    entry_date = Column(String(32), nullable=False)
    exit_date = Column(String(32), nullable=False)
    entry_price = Column(Float, nullable=False)
    exit_price = Column(Float, nullable=False)
    quantity = Column(Integer, nullable=False)
    gross_pnl = Column(Float, nullable=False)
    transaction_cost = Column(Float, nullable=False)
    net_pnl = Column(Float, nullable=False)
    realized_r_multiple = Column(Float, nullable=True)
    holding_period = Column(Integer, nullable=False)
    exit_reason = Column(String(64), nullable=False)
    trade_json = Column(Text, nullable=False)

    run = relationship("BacktestRunRecord", back_populates="trades")


class BacktestSnapshotRecord(Base):
    """Persisted daily portfolio valuation snapshot for equity curve reconstruction."""
    __tablename__ = "backtest_snapshots"

    id = Column(Integer, primary_key=True, autoincrement=True)
    snapshot_id = Column(String(64), unique=True, nullable=False, index=True)
    backtest_id = Column(String(64), ForeignKey("backtest_runs.backtest_id"), nullable=False, index=True)
    timestamp = Column(String(32), nullable=False, index=True)
    cash = Column(Float, nullable=False)
    invested_capital = Column(Float, nullable=False)
    market_value = Column(Float, nullable=False)
    total_equity = Column(Float, nullable=False)
    daily_return_pct = Column(Float, nullable=False)
    drawdown_pct = Column(Float, nullable=False)
    open_positions_count = Column(Integer, default=0, nullable=False)
    portfolio_exposure_pct = Column(Float, default=0.0, nullable=False)

    run = relationship("BacktestRunRecord", back_populates="snapshots")


# ==============================================================================
# PS-03: MockBroker & Paper Trading Engine Persistence Models
# ==============================================================================


class PaperAccountRecord(Base):
    """Independent isolated paper trading account record."""
    __tablename__ = "paper_accounts"

    id = Column(Integer, primary_key=True, autoincrement=True)
    account_id = Column(String(64), unique=True, nullable=False, index=True)
    account_name = Column(String(128), unique=True, nullable=False, index=True)
    account_type = Column(String(32), default="DEFAULT", nullable=False)
    account_status = Column(String(32), default="ACTIVE", nullable=False, index=True)
    universe = Column(String(32), default="NIFTY_50", nullable=False)
    risk_profile = Column(String(32), default="BALANCED", nullable=False)
    initial_capital = Column(Float, nullable=False)
    current_cash = Column(Float, nullable=False)
    available_cash = Column(Float, nullable=False)
    reserved_cash = Column(Float, default=0.0, nullable=False)
    deployed_capital = Column(Float, default=0.0, nullable=False)
    realized_pnl = Column(Float, default=0.0, nullable=False)
    unrealized_pnl = Column(Float, default=0.0, nullable=False)
    total_equity = Column(Float, nullable=False)
    buying_power = Column(Float, nullable=False)
    kill_switch_state = Column(String(32), default="ACTIVE", nullable=False)
    kill_switch_reason = Column(Text, nullable=True)
    kill_switch_updated_at = Column(String(64), nullable=True)
    config_hash = Column(String(64), nullable=False)
    config_json = Column(Text, nullable=False)
    created_at = Column(String(64), nullable=False)
    updated_at = Column(String(64), nullable=False)


class PaperOrderRecord(Base):
    """Persisted paper trading order with full OMS lifecycle and idempotency."""
    __tablename__ = "paper_orders"

    id = Column(Integer, primary_key=True, autoincrement=True)
    order_id = Column(String(64), unique=True, nullable=False, index=True)
    broker_order_id = Column(String(64), unique=True, nullable=True, index=True)
    client_order_id = Column(String(128), nullable=False, index=True)
    account_id = Column(String(64), ForeignKey("paper_accounts.account_id"), nullable=False, index=True)
    symbol = Column(String(32), nullable=False, index=True)
    exchange = Column(String(16), default="NSE", nullable=False)
    side = Column(String(16), nullable=False)
    order_type = Column(String(32), nullable=False)
    time_in_force = Column(String(16), default="DAY", nullable=False)
    quantity = Column(Integer, nullable=False)
    filled_quantity = Column(Integer, default=0, nullable=False)
    remaining_quantity = Column(Integer, nullable=False)
    limit_price = Column(Float, nullable=True)
    trigger_price = Column(Float, nullable=True)
    average_fill_price = Column(Float, nullable=True)
    order_status = Column(String(32), nullable=False, index=True)
    stop_triggered = Column(Boolean, default=False, nullable=False)
    strategy_id = Column(String(64), nullable=True, index=True)
    trade_plan_id = Column(String(64), nullable=True, index=True)
    risk_approval_id = Column(String(64), nullable=True, index=True)
    submitted_at = Column(String(64), nullable=False)
    accepted_at = Column(String(64), nullable=True)
    first_fill_at = Column(String(64), nullable=True)
    completed_at = Column(String(64), nullable=True)
    expiry_at = Column(String(64), nullable=True)
    rejection_reason = Column(Text, nullable=True)
    cancellation_reason = Column(Text, nullable=True)
    order_json = Column(Text, nullable=False)
    updated_at = Column(String(64), nullable=False)

    __table_args__ = (
        UniqueConstraint("account_id", "client_order_id", name="uq_paper_account_client_order"),
    )


class PaperFillRecord(Base):
    """Persisted simulated fill execution with itemized costs and slippage."""
    __tablename__ = "paper_fills"

    id = Column(Integer, primary_key=True, autoincrement=True)
    fill_id = Column(String(64), unique=True, nullable=False, index=True)
    execution_event_id = Column(String(96), unique=True, nullable=False, index=True)
    order_id = Column(String(64), ForeignKey("paper_orders.order_id"), nullable=False, index=True)
    broker_order_id = Column(String(64), nullable=True, index=True)
    account_id = Column(String(64), ForeignKey("paper_accounts.account_id"), nullable=False, index=True)
    symbol = Column(String(32), nullable=False, index=True)
    side = Column(String(16), nullable=False)
    quantity = Column(Integer, nullable=False)
    reference_price = Column(Float, nullable=False)
    fill_price = Column(Float, nullable=False)
    slippage_bps = Column(Float, default=0.0, nullable=False)
    slippage_amount = Column(Float, default=0.0, nullable=False)
    slippage_model = Column(String(32), nullable=False)
    total_transaction_cost = Column(Float, default=0.0, nullable=False)
    realized_pnl = Column(Float, default=0.0, nullable=False)
    market_source = Column(String(64), nullable=False)
    market_timestamp = Column(String(64), nullable=False)
    fill_timestamp = Column(String(64), nullable=False, index=True)
    fill_json = Column(Text, nullable=False)


class PaperPositionRecord(Base):
    """Persisted current or closed position for a specific paper account."""
    __tablename__ = "paper_positions"

    id = Column(Integer, primary_key=True, autoincrement=True)
    position_id = Column(String(96), unique=True, nullable=False, index=True)
    account_id = Column(String(64), ForeignKey("paper_accounts.account_id"), nullable=False, index=True)
    symbol = Column(String(32), nullable=False, index=True)
    net_quantity = Column(Integer, default=0, nullable=False)
    reserved_sell_quantity = Column(Integer, default=0, nullable=False)
    average_entry_price = Column(Float, default=0.0, nullable=False)
    total_acquisition_cost = Column(Float, default=0.0, nullable=False)
    current_price = Column(Float, default=0.0, nullable=False)
    market_value = Column(Float, default=0.0, nullable=False)
    unrealized_pnl = Column(Float, default=0.0, nullable=False)
    realized_pnl = Column(Float, default=0.0, nullable=False)
    is_stale_valuation = Column(Boolean, default=False, nullable=False)
    strategy_id = Column(String(64), nullable=True)
    sector = Column(String(64), nullable=True)
    entry_timestamp = Column(String(64), nullable=False)
    valuation_timestamp = Column(String(64), nullable=True)
    position_json = Column(Text, nullable=False)
    updated_at = Column(String(64), nullable=False)

    __table_args__ = (
        UniqueConstraint("account_id", "symbol", name="uq_paper_account_symbol_pos"),
    )


class PaperTransactionRecord(Base):
    """Immutable cash and corporate-action financial ledger entry per account."""
    __tablename__ = "paper_transactions"

    id = Column(Integer, primary_key=True, autoincrement=True)
    transaction_id = Column(String(64), unique=True, nullable=False, index=True)
    account_id = Column(String(64), ForeignKey("paper_accounts.account_id"), nullable=False, index=True)
    transaction_type = Column(String(32), nullable=False, index=True)
    symbol = Column(String(32), nullable=True, index=True)
    order_id = Column(String(64), nullable=True, index=True)
    fill_id = Column(String(64), nullable=True, index=True)
    cash_delta = Column(Float, nullable=False)
    cash_balance_after = Column(Float, nullable=False)
    fees = Column(Float, default=0.0, nullable=False)
    realized_pnl_delta = Column(Float, default=0.0, nullable=False)
    timestamp = Column(String(64), nullable=False, index=True)
    description = Column(Text, nullable=False)
    metadata_json = Column(Text, nullable=True)


class PaperAccountSnapshotRecord(Base):
    """Persisted point-in-time paper account valuation snapshot."""
    __tablename__ = "paper_account_snapshots"

    id = Column(Integer, primary_key=True, autoincrement=True)
    snapshot_id = Column(String(64), unique=True, nullable=False, index=True)
    account_id = Column(String(64), ForeignKey("paper_accounts.account_id"), nullable=False, index=True)
    session_date = Column(String(32), nullable=False, index=True)
    timestamp = Column(String(64), nullable=False, index=True)
    current_cash = Column(Float, nullable=False)
    available_cash = Column(Float, nullable=False)
    reserved_cash = Column(Float, nullable=False)
    deployed_capital = Column(Float, nullable=False)
    realized_pnl = Column(Float, nullable=False)
    unrealized_pnl = Column(Float, nullable=False)
    total_equity = Column(Float, nullable=False)
    daily_return_pct = Column(Float, default=0.0, nullable=False)
    cumulative_return_pct = Column(Float, default=0.0, nullable=False)
    drawdown_pct = Column(Float, default=0.0, nullable=False)
    open_positions_count = Column(Integer, default=0, nullable=False)
    market_regime = Column(String(32), default="UNKNOWN", nullable=False)
    snapshot_json = Column(Text, nullable=False)


class PaperBrokerEventRecord(Base):
    """Audit trail of every broker/session/order lifecycle event."""
    __tablename__ = "paper_broker_events"

    id = Column(Integer, primary_key=True, autoincrement=True)
    event_id = Column(String(64), unique=True, nullable=False, index=True)
    account_id = Column(String(64), ForeignKey("paper_accounts.account_id"), nullable=False, index=True)
    event_type = Column(String(48), nullable=False, index=True)
    order_id = Column(String(64), nullable=True, index=True)
    symbol = Column(String(32), nullable=True, index=True)
    severity = Column(String(16), default="INFO", nullable=False)
    timestamp = Column(String(64), nullable=False, index=True)
    details_json = Column(Text, nullable=False)


class PaperRiskDecisionRecord(Base):
    """Isolated Risk Engine approval/rejection audit log for a paper account."""
    __tablename__ = "paper_risk_decisions"

    id = Column(Integer, primary_key=True, autoincrement=True)
    decision_record_id = Column(String(64), unique=True, nullable=False, index=True)
    account_id = Column(String(64), ForeignKey("paper_accounts.account_id"), nullable=False, index=True)
    risk_decision_id = Column(String(64), nullable=False, index=True)
    trade_plan_id = Column(String(64), nullable=False, index=True)
    signal_id = Column(String(64), nullable=True, index=True)
    trading_date = Column(String(32), nullable=False, index=True)
    symbol = Column(String(32), nullable=False, index=True)
    decision = Column(String(32), nullable=False, index=True)
    approved_quantity = Column(Integer, default=0, nullable=False)
    approved_capital = Column(Float, default=0.0, nullable=False)
    risk_config_hash = Column(String(64), nullable=False)
    decision_json = Column(Text, nullable=False)
    created_at = Column(String(64), nullable=False)


class PaperSignalRecord(Base):
    """Idempotent signal log supporting SIGNAL_ONLY observation and duplicate prevention."""
    __tablename__ = "paper_signals"

    id = Column(Integer, primary_key=True, autoincrement=True)
    idempotency_key = Column(String(128), unique=True, nullable=False, index=True)
    account_id = Column(String(64), ForeignKey("paper_accounts.account_id"), nullable=False, index=True)
    trading_date = Column(String(32), nullable=False, index=True)
    symbol = Column(String(32), nullable=False, index=True)
    strategy_id = Column(String(64), nullable=False)
    signal_id = Column(String(64), nullable=False)
    trade_plan_id = Column(String(64), nullable=False)
    execution_mode = Column(String(32), nullable=False)
    risk_decision = Column(String(32), nullable=False)
    order_submitted = Column(Boolean, default=False, nullable=False)
    order_id = Column(String(64), nullable=True)
    market_regime = Column(String(32), default="UNKNOWN", nullable=False)
    signal_json = Column(Text, nullable=False)
    created_at = Column(String(64), nullable=False)


class PaperExecutionSessionRecord(Base):
    """Paper trading session lifecycle & restart-recovery state record."""
    __tablename__ = "paper_execution_sessions"

    id = Column(Integer, primary_key=True, autoincrement=True)
    session_id = Column(String(64), unique=True, nullable=False, index=True)
    account_id = Column(String(64), ForeignKey("paper_accounts.account_id"), nullable=False, index=True)
    execution_mode = Column(String(32), nullable=False)
    session_status = Column(String(32), nullable=False, index=True)
    session_date = Column(String(32), nullable=False, index=True)
    market_phase = Column(String(32), nullable=False)
    started_at = Column(String(64), nullable=False)
    ended_at = Column(String(64), nullable=True)
    last_heartbeat_at = Column(String(64), nullable=False)
    signals_generated = Column(Integer, default=0, nullable=False)
    orders_submitted = Column(Integer, default=0, nullable=False)
    fills_executed = Column(Integer, default=0, nullable=False)
    config_fingerprint_json = Column(Text, nullable=False)
    notes = Column(Text, nullable=True)


class PaperReconciliationRecord(Base):
    """Persisted reconciliation audit findings per paper account."""
    __tablename__ = "paper_reconciliations"

    id = Column(Integer, primary_key=True, autoincrement=True)
    reconciliation_id = Column(String(64), unique=True, nullable=False, index=True)
    account_id = Column(String(64), ForeignKey("paper_accounts.account_id"), nullable=False, index=True)
    status = Column(String(32), nullable=False, index=True)
    critical_count = Column(Integer, default=0, nullable=False)
    warning_count = Column(Integer, default=0, nullable=False)
    checked_at = Column(String(64), nullable=False, index=True)
    report_json = Column(Text, nullable=False)


class PaperDailyPerformanceRecord(Base):
    """Daily aggregated performance & execution analytics per paper account."""
    __tablename__ = "paper_daily_performance"

    id = Column(Integer, primary_key=True, autoincrement=True)
    perf_id = Column(String(96), unique=True, nullable=False, index=True)
    account_id = Column(String(64), ForeignKey("paper_accounts.account_id"), nullable=False, index=True)
    session_date = Column(String(32), nullable=False, index=True)
    starting_equity = Column(Float, nullable=False)
    ending_equity = Column(Float, nullable=False)
    daily_return_pct = Column(Float, nullable=False)
    cumulative_return_pct = Column(Float, nullable=False)
    realized_pnl = Column(Float, nullable=False)
    unrealized_pnl = Column(Float, nullable=False)
    orders_submitted = Column(Integer, default=0, nullable=False)
    orders_filled = Column(Integer, default=0, nullable=False)
    total_costs = Column(Float, default=0.0, nullable=False)
    total_slippage = Column(Float, default=0.0, nullable=False)
    market_regime = Column(String(32), default="UNKNOWN", nullable=False)
    report_json = Column(Text, nullable=False)

    __table_args__ = (
        UniqueConstraint("account_id", "session_date", name="uq_paper_daily_perf_acc_date"),
    )


# ==============================================================================
# PS-04: Market Feed & Forward Validation Engine Persistence Models
# ==============================================================================


class ForwardMarketObservationRecord(Base):
    """Deduplicated forward market observation with full provenance and freshness."""
    __tablename__ = "forward_market_observations"

    id = Column(Integer, primary_key=True, autoincrement=True)
    observation_id = Column(String(96), unique=True, nullable=False, index=True)
    dedupe_key = Column(String(128), unique=True, nullable=False, index=True)
    session_id = Column(String(64), nullable=True, index=True)
    symbol = Column(String(32), nullable=False, index=True)
    canonical_symbol = Column(String(32), nullable=False, index=True)
    exchange = Column(String(16), default="NSE", nullable=False)
    event_timestamp = Column(String(64), nullable=False, index=True)
    provider_timestamp = Column(String(64), nullable=True)
    received_timestamp = Column(String(64), nullable=False)
    processed_timestamp = Column(String(64), nullable=False)
    provider = Column(String(64), nullable=False, index=True)
    data_mode = Column(String(24), nullable=False)
    last_price = Column(Float, nullable=False)
    open_price = Column(Float, nullable=True)
    high_price = Column(Float, nullable=True)
    low_price = Column(Float, nullable=True)
    previous_close = Column(Float, nullable=True)
    traded_volume = Column(Float, nullable=True)
    cumulative_volume = Column(Float, nullable=True)
    bid_price = Column(Float, nullable=True)
    ask_price = Column(Float, nullable=True)
    quality_status = Column(String(24), nullable=False, index=True)
    freshness_seconds = Column(Float, default=0.0, nullable=False)
    is_stale = Column(Boolean, default=False, nullable=False)
    configuration_version = Column(String(32), default="1.0", nullable=False)
    observation_json = Column(Text, nullable=False)


class FeedSessionRecord(Base):
    """Market Feed lifecycle session & restart-recovery record."""
    __tablename__ = "feed_sessions"

    id = Column(Integer, primary_key=True, autoincrement=True)
    session_id = Column(String(64), unique=True, nullable=False, index=True)
    universe = Column(String(32), nullable=False)
    polling_mode = Column(String(32), nullable=False)
    primary_provider = Column(String(64), nullable=False)
    status = Column(String(24), nullable=False, index=True)  # RUNNING, PAUSED, STOPPED
    started_at = Column(String(64), nullable=False)
    ended_at = Column(String(64), nullable=True)
    last_poll_at = Column(String(64), nullable=True)
    total_polls = Column(Integer, default=0, nullable=False)
    total_observations_recorded = Column(Integer, default=0, nullable=False)
    config_json = Column(Text, nullable=False)


class ProviderHealthRecord(Base):
    """Point-in-time provider latency/success/circuit-breaker audit snapshot."""
    __tablename__ = "provider_health_snapshots"

    id = Column(Integer, primary_key=True, autoincrement=True)
    health_id = Column(String(64), unique=True, nullable=False, index=True)
    provider_name = Column(String(64), nullable=False, index=True)
    data_mode = Column(String(24), nullable=False)
    connected = Column(Boolean, default=False, nullable=False)
    circuit_state = Column(String(24), default="CLOSED", nullable=False)
    avg_latency_ms = Column(Float, default=0.0, nullable=False)
    error_count = Column(Integer, default=0, nullable=False)
    timeout_count = Column(Integer, default=0, nullable=False)
    rate_limit_count = Column(Integer, default=0, nullable=False)
    checked_at = Column(String(64), nullable=False, index=True)
    health_json = Column(Text, nullable=False)


class FeedIncidentRecord(Base):
    """Persisted feed failure, stale blackout, failover transition, or anomaly incident."""
    __tablename__ = "feed_incidents"

    id = Column(Integer, primary_key=True, autoincrement=True)
    incident_id = Column(String(64), unique=True, nullable=False, index=True)
    session_id = Column(String(64), nullable=True, index=True)
    incident_type = Column(String(48), nullable=False, index=True)
    provider = Column(String(64), nullable=True)
    symbol = Column(String(32), nullable=True, index=True)
    severity = Column(String(16), nullable=False, index=True)
    occurred_at = Column(String(64), nullable=False, index=True)
    resolved_at = Column(String(64), nullable=True)
    message = Column(Text, nullable=False)
    details_json = Column(Text, nullable=True)


class DataGapRecord(Base):
    """Missing symbol / missing session / availability gap audit entry."""
    __tablename__ = "feed_data_gaps"

    id = Column(Integer, primary_key=True, autoincrement=True)
    gap_id = Column(String(64), unique=True, nullable=False, index=True)
    session_id = Column(String(64), nullable=True, index=True)
    symbol = Column(String(32), nullable=False, index=True)
    expected_date = Column(String(32), nullable=False, index=True)
    gap_reason = Column(String(64), nullable=False)
    provider = Column(String(64), nullable=True)
    detected_at = Column(String(64), nullable=False)
    details = Column(Text, nullable=True)


class FeedQualitySnapshotRecord(Base):
    """Per-poll-cycle completeness, freshness, and quality summary snapshot."""
    __tablename__ = "feed_quality_snapshots"

    id = Column(Integer, primary_key=True, autoincrement=True)
    snapshot_id = Column(String(64), unique=True, nullable=False, index=True)
    session_id = Column(String(64), nullable=True, index=True)
    provider = Column(String(64), nullable=False)
    data_mode = Column(String(24), nullable=False)
    expected_count = Column(Integer, nullable=False)
    received_count = Column(Integer, nullable=False)
    valid_count = Column(Integer, nullable=False)
    warning_count = Column(Integer, nullable=False)
    stale_count = Column(Integer, nullable=False)
    invalid_count = Column(Integer, nullable=False)
    missing_count = Column(Integer, nullable=False)
    completion_pct = Column(Float, nullable=False)
    captured_at = Column(String(64), nullable=False, index=True)
    summary_json = Column(Text, nullable=False)


class ForwardValidationRecord(Base):
    """Point-in-time immutable signal snapshot & subsequent forward outcome tracking."""
    __tablename__ = "forward_validation_records"

    id = Column(Integer, primary_key=True, autoincrement=True)
    validation_id = Column(String(64), unique=True, nullable=False, index=True)
    signal_id = Column(String(64), unique=True, nullable=False, index=True)
    account_id = Column(String(64), nullable=True, index=True)
    evaluation_date = Column(String(32), nullable=False, index=True)
    signal_timestamp = Column(String(64), nullable=False)
    strategy_id = Column(String(64), nullable=False, index=True)
    symbol = Column(String(32), nullable=False, index=True)
    risk_decision = Column(String(32), nullable=False)
    reference_price = Column(Float, nullable=False)
    stop_loss = Column(Float, nullable=False)
    target_price = Column(Float, nullable=False)
    market_regime = Column(String(32), nullable=False)
    data_source = Column(String(64), nullable=False)
    data_quality = Column(String(24), nullable=False)
    outcome_status = Column(String(24), default="INCOMPLETE", nullable=False, index=True)  # INCOMPLETE, EVALUATED
    horizon_sessions = Column(Integer, default=5, nullable=False)
    observations_collected = Column(Integer, default=0, nullable=False)
    forward_return_pct = Column(Float, nullable=True)
    mfe_pct = Column(Float, nullable=True)
    mae_pct = Column(Float, nullable=True)
    stop_breached = Column(Boolean, nullable=True)
    target_reached = Column(Boolean, nullable=True)
    record_json = Column(Text, nullable=False)
    updated_at = Column(String(64), nullable=False)


# ==============================================================================
# PS-05: PORTFOLIO MONITORING ENGINE MODELS
# ==============================================================================


class PortfolioSnapshotRecord(Base):
    """Immutable point-in-time portfolio monitoring & valuation snapshot."""
    __tablename__ = "portfolio_snapshots"

    id = Column(Integer, primary_key=True, autoincrement=True)
    snapshot_id = Column(String(64), unique=True, nullable=False, index=True)
    dedupe_key = Column(String(128), unique=True, nullable=True, index=True)
    account_id = Column(
        String(64),
        ForeignKey("paper_accounts.account_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    snapshot_timestamp = Column(String(64), nullable=False, index=True)
    snapshot_type = Column(String(32), nullable=False, index=True)  # MONITORING_CYCLE, MANUAL, SCHEDULED
    initial_capital = Column(Float, nullable=False)
    cash_balance = Column(Float, nullable=False)
    available_cash = Column(Float, nullable=False)
    reserved_cash = Column(Float, nullable=False)
    invested_cost_basis = Column(Float, nullable=False)
    market_value = Column(Float, nullable=True)  # Nullable if partial/unavailable valuation cannot trust full equity
    total_equity = Column(Float, nullable=True)
    realized_pnl = Column(Float, nullable=False)
    unrealized_pnl = Column(Float, nullable=True)
    total_pnl = Column(Float, nullable=True)
    net_return_pct = Column(Float, nullable=True)
    open_positions_count = Column(Integer, default=0, nullable=False)
    valuation_status = Column(String(32), nullable=False, index=True)  # COMPLETE_FRESH, PARTIALLY_STALE, STALE, UNAVAILABLE
    stale_positions_count = Column(Integer, default=0, nullable=False)
    missing_positions_count = Column(Integer, default=0, nullable=False)
    feed_data_mode = Column(String(24), nullable=False)
    reconciliation_status = Column(String(32), nullable=False)
    running_peak_equity = Column(Float, nullable=True)
    drawdown_inr = Column(Float, nullable=True)
    drawdown_pct = Column(Float, nullable=True)
    config_hash = Column(String(64), nullable=False)
    snapshot_json = Column(Text, nullable=False)
    created_at = Column(String(64), nullable=False)

    __table_args__ = (
        Index("idx_pm_snap_acc_ts", "account_id", "snapshot_timestamp"),
    )


class PortfolioAlertRecord(Base):
    """Stateful, deduplicated monitoring alert with acknowledgement and resolution lifecycle."""
    __tablename__ = "portfolio_alerts"

    id = Column(Integer, primary_key=True, autoincrement=True)
    alert_id = Column(String(64), unique=True, nullable=False, index=True)
    account_id = Column(
        String(64),
        ForeignKey("paper_accounts.account_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    category = Column(String(32), nullable=False, index=True)  # PNL, EXPOSURE, DRAWDOWN, RISK, DATA, RECONCILIATION, SYSTEM
    alert_type = Column(String(64), nullable=False, index=True)
    severity = Column(String(16), nullable=False, index=True)  # INFO, WARNING, CRITICAL
    status = Column(String(24), default="ACTIVE", nullable=False, index=True)  # ACTIVE, ACKNOWLEDGED, RESOLVED
    deduplication_key = Column(String(128), nullable=False, index=True)
    symbol = Column(String(32), nullable=True, index=True)
    metric_name = Column(String(64), nullable=True)
    metric_value = Column(Float, nullable=True)
    threshold_value = Column(Float, nullable=True)
    message = Column(Text, nullable=False)
    details_json = Column(Text, nullable=True)
    first_triggered_at = Column(String(64), nullable=False, index=True)
    last_seen_at = Column(String(64), nullable=False)
    cooldown_until = Column(String(64), nullable=True)
    acknowledged_at = Column(String(64), nullable=True)
    acknowledged_by = Column(String(64), nullable=True)
    resolved_at = Column(String(64), nullable=True)
    occurrence_count = Column(Integer, default=1, nullable=False)

    __table_args__ = (
        Index("idx_pm_alert_acc_status_key", "account_id", "status", "deduplication_key"),
    )


class PortfolioMetricRecord(Base):
    """Derived time-series analytical metric rows linked to snapshots/evaluations."""
    __tablename__ = "portfolio_metrics"

    id = Column(Integer, primary_key=True, autoincrement=True)
    metric_id = Column(String(64), unique=True, nullable=False, index=True)
    account_id = Column(
        String(64),
        ForeignKey("paper_accounts.account_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    snapshot_id = Column(String(64), nullable=True, index=True)
    metric_date = Column(String(32), nullable=False, index=True)
    metric_timestamp = Column(String(64), nullable=False, index=True)
    metric_category = Column(String(32), nullable=False, index=True)
    metric_name = Column(String(64), nullable=False, index=True)
    metric_value = Column(Float, nullable=True)
    metric_unit = Column(String(24), nullable=False)
    metadata_json = Column(Text, nullable=True)

    __table_args__ = (
        Index("idx_pm_metric_acc_name_ts", "account_id", "metric_name", "metric_timestamp"),
    )


# ==============================================================================
# PS-06: TRADE JOURNAL & EXECUTION ANALYTICS ENGINE MODELS
# ==============================================================================


class TradeJournalRecord(Base):
    """Master journal projection per discovered trade episode (strictly account-isolated)."""
    __tablename__ = "trade_journal_entries"

    id = Column(Integer, primary_key=True, autoincrement=True)
    trade_id = Column(String(64), unique=True, nullable=False, index=True)
    account_id = Column(
        String(64),
        ForeignKey("paper_accounts.account_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    symbol = Column(String(32), nullable=False, index=True)
    instrument_id = Column(String(64), nullable=True)
    direction = Column(String(16), default="LONG", nullable=False)
    trade_status = Column(String(32), nullable=False, index=True)
    is_executed = Column(Boolean, default=False, nullable=False, index=True)
    has_open_position = Column(Boolean, default=False, nullable=False, index=True)

    # Lineage & Attribution (UNKNOWN when genuinely missing — never guessed)
    strategy_id = Column(String(64), nullable=True, index=True)
    strategy_name = Column(String(128), nullable=True)
    strategy_version = Column(String(32), nullable=True)
    signal_id = Column(String(64), nullable=True, index=True)
    trade_plan_id = Column(String(64), nullable=True, index=True)
    risk_approval_id = Column(String(64), nullable=True, index=True)
    position_id = Column(String(96), nullable=True, index=True)
    market_regime = Column(String(32), default="UNKNOWN", nullable=False)
    sector = Column(String(64), default="UNKNOWN", nullable=False)
    attribution_status = Column(String(24), default="MISSING", nullable=False)
    data_quality_status = Column(String(24), default="VALID", nullable=False)

    # Immutable Original Trade Plan & Risk Envelope
    planned_entry = Column(Float, nullable=True)
    planned_stop = Column(Float, nullable=True)
    planned_target = Column(Float, nullable=True)
    planned_quantity = Column(Integer, nullable=True)
    planned_max_risk = Column(Float, nullable=True)
    planned_reward = Column(Float, nullable=True)
    planned_rr_ratio = Column(Float, nullable=True)

    # Actual Execution & Lifecycle Quantities
    actual_average_entry = Column(Float, nullable=True)
    actual_average_exit = Column(Float, nullable=True)
    initial_quantity = Column(Integer, default=0, nullable=False)
    total_entered_quantity = Column(Integer, default=0, nullable=False)
    closed_quantity = Column(Integer, default=0, nullable=False)
    remaining_quantity = Column(Integer, default=0, nullable=False)
    orders_count = Column(Integer, default=0, nullable=False)
    fills_count = Column(Integer, default=0, nullable=False)
    entry_timestamp = Column(String(64), nullable=True, index=True)
    exit_timestamp = Column(String(64), nullable=True, index=True)
    holding_duration_seconds = Column(Float, nullable=True)

    # P&L, Costs, Slippage & R-Multiple
    gross_realized_pnl = Column(Float, default=0.0, nullable=False)
    net_realized_pnl = Column(Float, default=0.0, nullable=False)
    unrealized_pnl = Column(Float, nullable=True)
    entry_costs = Column(Float, default=0.0, nullable=False)
    exit_costs = Column(Float, default=0.0, nullable=False)
    total_costs = Column(Float, default=0.0, nullable=False)
    total_slippage_cost = Column(Float, default=0.0, nullable=False)
    avg_entry_slippage_bps = Column(Float, nullable=True)
    avg_exit_slippage_bps = Column(Float, nullable=True)
    realized_r_multiple = Column(Float, nullable=True)

    # Quality & Reconciliation
    quality_classification = Column(String(32), default="INSUFFICIENT_INFORMATION", nullable=False)
    reconciliation_status = Column(String(24), default="CLEAN", nullable=False)

    source_order_ids_json = Column(Text, nullable=False)
    source_fill_ids_json = Column(Text, nullable=False)
    journal_json = Column(Text, nullable=False)
    created_at = Column(String(64), nullable=False)
    updated_at = Column(String(64), nullable=False)

    __table_args__ = (
        Index("idx_tj_acc_sym_status", "account_id", "symbol", "trade_status"),
        Index("idx_tj_acc_strat_entry", "account_id", "strategy_id", "entry_timestamp"),
    )


class TradeLifecycleEventRecord(Base):
    """Append-only deduplicated trade lifecycle event history."""
    __tablename__ = "trade_lifecycle_events"

    id = Column(Integer, primary_key=True, autoincrement=True)
    event_id = Column(String(64), unique=True, nullable=False, index=True)
    dedupe_key = Column(String(128), unique=True, nullable=False, index=True)
    trade_id = Column(String(64), nullable=False, index=True)
    account_id = Column(
        String(64),
        ForeignKey("paper_accounts.account_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    event_type = Column(String(48), nullable=False, index=True)
    event_timestamp = Column(String(64), nullable=False, index=True)
    recorded_timestamp = Column(String(64), nullable=False)
    source_system = Column(String(32), nullable=False)
    source_record_id = Column(String(96), nullable=False)
    symbol = Column(String(32), nullable=False, index=True)
    quantity = Column(Integer, nullable=True)
    price = Column(Float, nullable=True)
    status = Column(String(32), nullable=True)
    metadata_json = Column(Text, nullable=True)

    __table_args__ = (
        Index("idx_tj_evt_acc_trade_ts", "account_id", "trade_id", "event_timestamp"),
    )


class TradeAnnotationRecord(Base):
    """Manual timestamped journal annotations & review history (never alters PS-03 source records)."""
    __tablename__ = "trade_annotations"

    id = Column(Integer, primary_key=True, autoincrement=True)
    annotation_id = Column(String(64), unique=True, nullable=False, index=True)
    trade_id = Column(String(64), nullable=False, index=True)
    account_id = Column(
        String(64),
        ForeignKey("paper_accounts.account_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    revision = Column(Integer, default=1, nullable=False)
    trade_thesis = Column(Text, nullable=True)
    entry_rationale = Column(Text, nullable=True)
    exit_rationale = Column(Text, nullable=True)
    lessons_learned = Column(Text, nullable=True)
    review_notes = Column(Text, nullable=True)
    tags_json = Column(Text, nullable=True)
    author = Column(String(64), default="cli_user", nullable=False)
    created_at = Column(String(64), nullable=False, index=True)

    __table_args__ = (
        Index("idx_tj_ann_acc_trade_rev", "account_id", "trade_id", "revision"),
    )


class TradeAnalyticsRecord(Base):
    """Persisted account/strategy analytical computation snapshots for auditability."""
    __tablename__ = "trade_analytics_snapshots"

    id = Column(Integer, primary_key=True, autoincrement=True)
    analytics_id = Column(String(64), unique=True, nullable=False, index=True)
    account_id = Column(
        String(64),
        ForeignKey("paper_accounts.account_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    scope = Column(String(32), nullable=False, index=True)  # SYNC_SUMMARY, OVERALL, STRATEGY
    config_hash = Column(String(64), nullable=False)
    computed_at = Column(String(64), nullable=False, index=True)
    analytics_json = Column(Text, nullable=False)


# ==============================================================================
# PS-07: STRATEGY RESEARCH, ROBUSTNESS & WALK-FORWARD ENGINE MODELS
# ==============================================================================


class StrategyResearchVersionRecord(Base):
    """Immutable versioned strategy & configuration entry for reproducible research."""
    __tablename__ = "research_strategy_versions"

    id = Column(Integer, primary_key=True, autoincrement=True)
    version_id = Column(String(64), unique=True, nullable=False, index=True)
    strategy_id = Column(String(64), nullable=False, index=True)
    strategy_name = Column(String(128), nullable=False)
    implementation_version = Column(String(32), nullable=False)
    config_version = Column(String(32), nullable=False)
    config_hash = Column(String(64), nullable=False, index=True)
    code_version = Column(String(64), nullable=True)
    indicator_config_hash = Column(String(64), nullable=False)
    risk_config_hash = Column(String(64), nullable=False)
    execution_config_hash = Column(String(64), nullable=False)
    universe = Column(String(32), nullable=False)
    benchmark = Column(String(32), nullable=False)
    config_json = Column(Text, nullable=False)
    parameters_json = Column(Text, nullable=False)
    notes = Column(Text, nullable=True)
    created_at = Column(String(64), nullable=False, index=True)

    __table_args__ = (
        UniqueConstraint("strategy_id", "implementation_version", "config_hash", name="uq_res_strat_ver_hash"),
    )


class ResearchExperimentRecord(Base):
    """Immutable master research experiment specification & data manifest."""
    __tablename__ = "research_experiments"

    id = Column(Integer, primary_key=True, autoincrement=True)
    experiment_id = Column(String(64), unique=True, nullable=False, index=True)
    experiment_name = Column(String(128), nullable=False)
    experiment_type = Column(String(32), nullable=False, index=True)
    strategy_id = Column(String(64), nullable=False, index=True)
    strategy_version_id = Column(
        String(64),
        ForeignKey("research_strategy_versions.version_id"),
        nullable=False,
        index=True,
    )
    strategy_config_hash = Column(String(64), nullable=False)
    universe_id = Column(String(32), nullable=False)
    universe_definition_hash = Column(String(64), nullable=False)
    benchmark_id = Column(String(32), nullable=False)
    start_date = Column(String(32), nullable=False)
    end_date = Column(String(32), nullable=False)
    training_window = Column(String(64), nullable=True)
    validation_window = Column(String(64), nullable=True)
    test_window = Column(String(64), nullable=True)
    execution_config_hash = Column(String(64), nullable=False)
    risk_config_hash = Column(String(64), nullable=False)
    data_version = Column(String(32), nullable=False)
    data_manifest_hash = Column(String(64), nullable=False)
    random_seed = Column(Integer, default=42, nullable=False)
    experiment_config_hash = Column(String(64), nullable=False, index=True)
    eligibility_status = Column(String(32), nullable=False)
    is_survivorship_bias_free = Column(Boolean, default=False, nullable=False)
    experiment_status = Column(String(32), nullable=False, index=True)
    failure_reason = Column(Text, nullable=True)
    config_json = Column(Text, nullable=False)
    eligibility_json = Column(Text, nullable=False)
    manifest_json = Column(Text, nullable=False)
    created_at = Column(String(64), nullable=False, index=True)
    started_at = Column(String(64), nullable=True)
    completed_at = Column(String(64), nullable=True)


class ResearchExperimentRunRecord(Base):
    """Individual immutable execution run belonging to a ResearchExperimentRecord."""
    __tablename__ = "research_experiment_runs"

    id = Column(Integer, primary_key=True, autoincrement=True)
    run_id = Column(String(64), unique=True, nullable=False, index=True)
    experiment_id = Column(
        String(64),
        ForeignKey("research_experiments.experiment_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    run_number = Column(Integer, default=1, nullable=False)
    status = Column(String(32), nullable=False, index=True)
    config_hash = Column(String(64), nullable=False)
    random_seed = Column(Integer, nullable=False)
    started_at = Column(String(64), nullable=False)
    completed_at = Column(String(64), nullable=True)
    summary_json = Column(Text, nullable=False)
    report_paths_json = Column(Text, nullable=True)
    error_message = Column(Text, nullable=True)


class WalkForwardFoldRecord(Base):
    """Chronological walk-forward fold boundaries, frozen params & unseen test evaluation."""
    __tablename__ = "research_walk_forward_folds"

    id = Column(Integer, primary_key=True, autoincrement=True)
    fold_record_id = Column(String(64), unique=True, nullable=False, index=True)
    experiment_id = Column(
        String(64),
        ForeignKey("research_experiments.experiment_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    run_id = Column(String(64), nullable=False, index=True)
    fold_index = Column(Integer, nullable=False)
    train_start = Column(String(32), nullable=False)
    train_end = Column(String(32), nullable=False)
    validation_start = Column(String(32), nullable=False)
    validation_end = Column(String(32), nullable=False)
    test_start = Column(String(32), nullable=False)
    test_end = Column(String(32), nullable=False)
    selected_config_hash = Column(String(64), nullable=True)
    test_contaminated = Column(Boolean, default=False, nullable=False)
    status = Column(String(32), nullable=False)
    fold_json = Column(Text, nullable=False)


class ResearchCandidateRecord(Base):
    """Preserved parameter search candidate (evaluated or rejected/failed) per run."""
    __tablename__ = "research_candidates"

    id = Column(Integer, primary_key=True, autoincrement=True)
    candidate_record_id = Column(String(64), unique=True, nullable=False, index=True)
    experiment_id = Column(
        String(64),
        ForeignKey("research_experiments.experiment_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    run_id = Column(String(64), nullable=False, index=True)
    candidate_index = Column(Integer, nullable=False)
    params_hash = Column(String(64), nullable=False, index=True)
    candidate_status = Column(String(32), nullable=False)
    composite_score = Column(Float, nullable=True)
    params_json = Column(Text, nullable=False)
    metrics_json = Column(Text, nullable=False)


class RobustnessResultRecord(Base):
    """Parameter, transaction cost, and execution stress sensitivity outcomes."""
    __tablename__ = "research_robustness_results"

    id = Column(Integer, primary_key=True, autoincrement=True)
    robustness_id = Column(String(64), unique=True, nullable=False, index=True)
    experiment_id = Column(
        String(64),
        ForeignKey("research_experiments.experiment_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    run_id = Column(String(64), nullable=False, index=True)
    classification = Column(String(32), nullable=False, index=True)
    created_at = Column(String(64), nullable=False)
    result_json = Column(Text, nullable=False)


class StatisticalValidationRecord(Base):
    """Statistical confidence interval, bootstrap, and multiple-testing caution results."""
    __tablename__ = "research_statistical_validations"

    id = Column(Integer, primary_key=True, autoincrement=True)
    validation_id = Column(String(64), unique=True, nullable=False, index=True)
    experiment_id = Column(
        String(64),
        ForeignKey("research_experiments.experiment_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    run_id = Column(String(64), nullable=False, index=True)
    classification = Column(String(32), nullable=False, index=True)
    bootstrap_seed = Column(Integer, nullable=False)
    bootstrap_samples = Column(Integer, nullable=False)
    created_at = Column(String(64), nullable=False)
    result_json = Column(Text, nullable=False)


class StrategyPromotionRecord(Base):
    """Auditable research gate decision controlling paper-trial eligibility."""
    __tablename__ = "research_promotions"

    id = Column(Integer, primary_key=True, autoincrement=True)
    promotion_id = Column(String(64), unique=True, nullable=False, index=True)
    experiment_id = Column(
        String(64),
        ForeignKey("research_experiments.experiment_id"),
        nullable=False,
        index=True,
    )
    strategy_version_id = Column(
        String(64),
        ForeignKey("research_strategy_versions.version_id"),
        nullable=False,
        index=True,
    )
    status = Column(String(32), nullable=False, index=True)
    config_hash = Column(String(64), nullable=False)
    manual_review_approved = Column(Boolean, default=False, nullable=False)
    reviewer = Column(String(64), nullable=True)
    reviewed_at = Column(String(64), nullable=True)
    created_at = Column(String(64), nullable=False, index=True)
    decision_json = Column(Text, nullable=False)


class PaperTrialRecord(Base):
    """Account-isolated forward paper trial linked to a versioned research promotion."""
    __tablename__ = "research_paper_trials"

    id = Column(Integer, primary_key=True, autoincrement=True)
    trial_id = Column(String(64), unique=True, nullable=False, index=True)
    promotion_id = Column(
        String(64),
        ForeignKey("research_promotions.promotion_id"),
        nullable=False,
        index=True,
    )
    experiment_id = Column(String(64), nullable=False, index=True)
    strategy_version_id = Column(String(64), nullable=False, index=True)
    account_id = Column(
        String(64),
        ForeignKey("paper_accounts.account_id"),
        nullable=False,
        index=True,
    )
    execution_mode = Column(String(32), nullable=False)
    trial_status = Column(String(32), nullable=False, index=True)
    start_date = Column(String(32), nullable=False)
    end_date = Column(String(32), nullable=True)
    initial_capital = Column(Float, nullable=False)
    universe = Column(String(32), nullable=False)
    trial_json = Column(Text, nullable=False)
    created_at = Column(String(64), nullable=False)
    updated_at = Column(String(64), nullable=False)


# ==============================================================================
# PS-08: NEWS, EVENTS & SENTIMENT INTELLIGENCE ENGINE MODELS
# ==============================================================================


class NewsSourceRecord(Base):
    """Registered news/announcement provider metadata & reliability ledger."""
    __tablename__ = "news_sources"

    id = Column(Integer, primary_key=True, autoincrement=True)
    source_id = Column(String(64), unique=True, nullable=False, index=True)
    provider_name = Column(String(128), nullable=False)
    source_type = Column(String(48), nullable=False)  # OFFICIAL_EXCHANGE, REGULATOR_RSS, MEDIA_RSS, ROLLING_FEED
    official_tier = Column(String(32), nullable=False)  # OFFICIAL, LICENSED, SECONDARY, UNVERIFIED
    reliability_score = Column(Float, nullable=False)
    timestamp_reliability = Column(String(24), nullable=False)
    licensing_status = Column(String(64), nullable=False)
    supported_historical_range = Column(String(128), nullable=False)
    health_status = Column(String(24), default="UNKNOWN", nullable=False)
    circuit_state = Column(String(24), default="CLOSED", nullable=False)
    last_success_at = Column(String(64), nullable=True)
    last_failure_at = Column(String(64), nullable=True)
    metadata_json = Column(Text, nullable=False)
    updated_at = Column(String(64), nullable=False)


class NewsIngestionRecord(Base):
    """Execution log for manual, scheduled, symbol, or historical news ingestion runs."""
    __tablename__ = "news_ingestion_runs"

    id = Column(Integer, primary_key=True, autoincrement=True)
    ingestion_id = Column(String(64), unique=True, nullable=False, index=True)
    source_id = Column(String(64), ForeignKey("news_sources.source_id"), nullable=False, index=True)
    ingestion_mode = Column(String(32), nullable=False)
    target_symbol = Column(String(32), nullable=True, index=True)
    status = Column(String(32), nullable=False, index=True)
    items_fetched = Column(Integer, default=0, nullable=False)
    items_persisted = Column(Integer, default=0, nullable=False)
    items_duplicate = Column(Integer, default=0, nullable=False)
    items_revised = Column(Integer, default=0, nullable=False)
    items_failed = Column(Integer, default=0, nullable=False)
    latency_ms = Column(Float, default=0.0, nullable=False)
    error_message = Column(Text, nullable=True)
    started_at = Column(String(64), nullable=False, index=True)
    completed_at = Column(String(64), nullable=True)
    summary_json = Column(Text, nullable=False)


class NewsStoryClusterRecord(Base):
    """Story cluster grouping syndicated, updated, and duplicate coverage of one event."""
    __tablename__ = "news_story_clusters"

    id = Column(Integer, primary_key=True, autoincrement=True)
    cluster_id = Column(String(64), unique=True, nullable=False, index=True)
    primary_symbol = Column(String(32), nullable=True, index=True)
    canonical_headline = Column(Text, nullable=False)
    headline_signature = Column(String(64), nullable=False, index=True)
    first_seen_at_utc = Column(String(64), nullable=False, index=True)
    latest_seen_at_utc = Column(String(64), nullable=False)
    article_count = Column(Integer, default=1, nullable=False)
    cluster_json = Column(Text, nullable=False)


class NewsArticleRecord(Base):
    """Normalized, legally permitted source headline/excerpt & immutable first-seen timeline."""
    __tablename__ = "news_articles"

    id = Column(Integer, primary_key=True, autoincrement=True)
    article_id = Column(String(64), unique=True, nullable=False, index=True)
    source_id = Column(String(64), ForeignKey("news_sources.source_id"), nullable=False, index=True)
    provider_article_id = Column(String(128), nullable=True, index=True)
    cluster_id = Column(String(64), ForeignKey("news_story_clusters.cluster_id"), nullable=True, index=True)
    canonical_url = Column(String(512), nullable=True, index=True)
    content_hash = Column(String(64), nullable=False, index=True)
    headline_hash = Column(String(64), nullable=False, index=True)
    primary_symbol_hint = Column(String(32), nullable=True, index=True)
    headline = Column(Text, nullable=False)
    summary_text = Column(Text, nullable=True)
    attachment_url = Column(String(512), nullable=True)
    # Preserved raw timestamps & normalized UTC/IST fields (never conflated)
    exchdisstime_raw = Column(String(64), nullable=True)
    an_dt_raw = Column(String(64), nullable=True)
    rss_pubdate_raw = Column(String(64), nullable=True)
    original_timezone = Column(String(32), nullable=True)
    published_at_utc = Column(String(64), nullable=True, index=True)
    updated_at_utc = Column(String(64), nullable=True)
    ingested_at_utc = Column(String(64), nullable=False, index=True)
    first_seen_at_utc = Column(String(64), nullable=False, index=True)
    available_at_utc = Column(String(64), nullable=False, index=True)
    event_effective_at_utc = Column(String(64), nullable=True)
    processed_at_utc = Column(String(64), nullable=True)
    timestamp_precedence_rule = Column(String(64), nullable=False)
    timestamp_quality = Column(String(24), nullable=False)
    ingestion_status = Column(String(24), nullable=False, index=True)
    processing_status = Column(String(24), default="PENDING", nullable=False, index=True)
    revision_count = Column(Integer, default=1, nullable=False)
    article_json = Column(Text, nullable=False)
    raw_payload_json = Column(Text, nullable=True)

    __table_args__ = (
        Index("idx_news_art_src_pub", "source_id", "published_at_utc"),
        Index("idx_news_art_sym_avail", "primary_symbol_hint", "available_at_utc"),
    )


class NewsArticleRevisionRecord(Base):
    """Immutable revision trail when a source edits/corrects an announcement or headline."""
    __tablename__ = "news_article_revisions"

    id = Column(Integer, primary_key=True, autoincrement=True)
    revision_id = Column(String(64), unique=True, nullable=False, index=True)
    article_id = Column(String(64), ForeignKey("news_articles.article_id", ondelete="CASCADE"), nullable=False, index=True)
    revision_number = Column(Integer, nullable=False)
    previous_content_hash = Column(String(64), nullable=False)
    new_content_hash = Column(String(64), nullable=False)
    observed_at_utc = Column(String(64), nullable=False, index=True)
    prior_updated_at_raw = Column(String(64), nullable=True)
    new_updated_at_raw = Column(String(64), nullable=True)
    revision_json = Column(Text, nullable=False)


class FinancialEventRecord(Base):
    """Structured financial event extracted from normalized news / exchange filings."""
    __tablename__ = "financial_events"

    id = Column(Integer, primary_key=True, autoincrement=True)
    event_id = Column(String(64), unique=True, nullable=False, index=True)
    cluster_id = Column(String(64), ForeignKey("news_story_clusters.cluster_id"), nullable=True, index=True)
    primary_article_id = Column(String(64), ForeignKey("news_articles.article_id"), nullable=False, index=True)
    primary_symbol = Column(String(32), nullable=True, index=True)
    primary_sector = Column(String(128), nullable=True, index=True)
    event_type = Column(String(48), nullable=False, index=True)
    event_subtype = Column(String(64), nullable=True)
    published_at_utc = Column(String(64), nullable=True, index=True)
    available_at_utc = Column(String(64), nullable=False, index=True)
    event_effective_at_utc = Column(String(64), nullable=True)
    ingested_at_utc = Column(String(64), nullable=False)
    processed_at_utc = Column(String(64), nullable=False)
    sentiment_label = Column(String(24), nullable=False, index=True)
    sentiment_score = Column(Float, nullable=True)
    sentiment_confidence = Column(Float, nullable=False)
    importance_score = Column(Float, nullable=False)
    importance_level = Column(String(24), nullable=False, index=True)
    novelty_score = Column(Float, nullable=False)
    novelty_level = Column(String(32), nullable=False)
    entity_confidence = Column(Float, nullable=False)
    classification_confidence = Column(Float, nullable=False)
    source_reliability = Column(Float, nullable=False)
    classification_version = Column(String(32), nullable=False)
    processing_version = Column(String(32), nullable=False)
    event_status = Column(String(32), default="ACTIVE", nullable=False, index=True)
    review_status = Column(String(32), default="AUTO_ACCEPTED", nullable=False, index=True)
    event_json = Column(Text, nullable=False)
    created_at = Column(String(64), nullable=False)
    updated_at = Column(String(64), nullable=False)

    __table_args__ = (
        Index("idx_fin_ev_sym_avail", "primary_symbol", "available_at_utc"),
    )


class EventEntityRecord(Base):
    """Company/sector resolution mapping with confidence & ambiguity tracking."""
    __tablename__ = "event_entities"

    id = Column(Integer, primary_key=True, autoincrement=True)
    entity_record_id = Column(String(64), unique=True, nullable=False, index=True)
    article_id = Column(String(64), ForeignKey("news_articles.article_id", ondelete="CASCADE"), nullable=False, index=True)
    event_id = Column(String(64), ForeignKey("financial_events.event_id", ondelete="CASCADE"), nullable=True, index=True)
    entity_type = Column(String(32), nullable=False)  # COMPANY, SECTOR, MARKET_WIDE, AMBIGUOUS_ENTITY, UNKNOWN_ENTITY
    nse_symbol = Column(String(32), nullable=True, index=True)
    yahoo_symbol = Column(String(32), nullable=True, index=True)
    sector = Column(String(128), nullable=True, index=True)
    resolution_method = Column(String(48), nullable=False)
    confidence = Column(Float, nullable=False)
    review_required = Column(Boolean, default=False, nullable=False)
    entity_json = Column(Text, nullable=False)


class EventClassificationRecord(Base):
    """Versioned event classification log (deterministic & optional LLM preserved separately)."""
    __tablename__ = "event_classifications"

    id = Column(Integer, primary_key=True, autoincrement=True)
    classification_id = Column(String(64), unique=True, nullable=False, index=True)
    event_id = Column(String(64), ForeignKey("financial_events.event_id", ondelete="CASCADE"), nullable=False, index=True)
    article_id = Column(String(64), nullable=False, index=True)
    primary_event_type = Column(String(48), nullable=False)
    classification_method = Column(String(32), nullable=False)
    model_version = Column(String(64), nullable=False)
    confidence = Column(Float, nullable=False)
    review_status = Column(String(32), nullable=False)
    created_at = Column(String(64), nullable=False)
    classification_json = Column(Text, nullable=False)


class SentimentAnalysisRecord(Base):
    """Versioned sentiment analysis output decoupled from price direction & importance."""
    __tablename__ = "event_sentiments"

    id = Column(Integer, primary_key=True, autoincrement=True)
    sentiment_id = Column(String(64), unique=True, nullable=False, index=True)
    event_id = Column(String(64), ForeignKey("financial_events.event_id", ondelete="CASCADE"), nullable=False, index=True)
    sentiment_label = Column(String(24), nullable=False)
    sentiment_score = Column(Float, nullable=True)
    confidence = Column(Float, nullable=False)
    method = Column(String(32), nullable=False)
    model_version = Column(String(64), nullable=False)
    processed_at_utc = Column(String(64), nullable=False)
    sentiment_json = Column(Text, nullable=False)


class EventImportanceRecord(Base):
    """Versioned explainable importance breakdown (0-100)."""
    __tablename__ = "event_importance_scores"

    id = Column(Integer, primary_key=True, autoincrement=True)
    importance_id = Column(String(64), unique=True, nullable=False, index=True)
    event_id = Column(String(64), ForeignKey("financial_events.event_id", ondelete="CASCADE"), nullable=False, index=True)
    importance_score = Column(Float, nullable=False)
    importance_level = Column(String(24), nullable=False)
    confidence = Column(Float, nullable=False)
    scoring_version = Column(String(32), nullable=False)
    created_at = Column(String(64), nullable=False)
    importance_json = Column(Text, nullable=False)


class EventNoveltyRecord(Base):
    """Versioned novelty score (0-100) separate from importance."""
    __tablename__ = "event_novelty_scores"

    id = Column(Integer, primary_key=True, autoincrement=True)
    novelty_id = Column(String(64), unique=True, nullable=False, index=True)
    event_id = Column(String(64), ForeignKey("financial_events.event_id", ondelete="CASCADE"), nullable=False, index=True)
    novelty_score = Column(Float, nullable=False)
    novelty_level = Column(String(32), nullable=False)
    novelty_version = Column(String(32), nullable=False)
    created_at = Column(String(64), nullable=False)
    novelty_json = Column(Text, nullable=False)


class EventImpactRecord(Base):
    """Historical event study output reusing PS-02 OHLCV & ^NSEI benchmark."""
    __tablename__ = "event_impact_studies"

    id = Column(Integer, primary_key=True, autoincrement=True)
    impact_id = Column(String(64), unique=True, nullable=False, index=True)
    event_id = Column(String(64), ForeignKey("financial_events.event_id", ondelete="CASCADE"), nullable=False, index=True)
    symbol = Column(String(32), nullable=False, index=True)
    event_date = Column(String(32), nullable=False, index=True)
    window_label = Column(String(32), nullable=False)  # 1D, 3D, 5D, 10D, 20D, NEXT_SESSION
    methodology = Column(String(48), nullable=False)
    raw_return_pct = Column(Float, nullable=True)
    benchmark_return_pct = Column(Float, nullable=True)
    abnormal_return_pct = Column(Float, nullable=True)
    volume_change_ratio = Column(Float, nullable=True)
    data_quality = Column(String(24), nullable=False)
    computed_at_utc = Column(String(64), nullable=False)
    impact_json = Column(Text, nullable=False)


class NewsResearchDatasetRecord(Base):
    """Reproducible PS-07 event-feature dataset manifest & historical eligibility audit."""
    __tablename__ = "news_research_datasets"

    id = Column(Integer, primary_key=True, autoincrement=True)
    dataset_id = Column(String(64), unique=True, nullable=False, index=True)
    universe = Column(String(32), nullable=False)
    start_date = Column(String(32), nullable=False)
    end_date = Column(String(32), nullable=False)
    eligibility_status = Column(String(32), nullable=False)  # ELIGIBLE, ELIGIBLE_WITH_LIMITATIONS, INELIGIBLE
    is_survivorship_bias_free = Column(Boolean, default=False, nullable=False)
    dataset_hash = Column(String(64), nullable=False, index=True)
    schema_version = Column(String(24), nullable=False)
    event_count = Column(Integer, default=0, nullable=False)
    created_at_utc = Column(String(64), nullable=False)
    manifest_json = Column(Text, nullable=False)


class NewsReviewRecord(Base):
    """Append-only human review / override record preserving machine predictions intact."""
    __tablename__ = "news_reviews"

    id = Column(Integer, primary_key=True, autoincrement=True)
    review_id = Column(String(64), unique=True, nullable=False, index=True)
    article_id = Column(String(64), nullable=True, index=True)
    event_id = Column(String(64), nullable=True, index=True)
    reviewer = Column(String(64), nullable=False)
    review_status = Column(String(32), nullable=False)  # APPROVED, CORRECTED, REJECTED, ESCALATED
    review_target = Column(String(32), nullable=False)  # ENTITY, EVENT_TYPE, SENTIMENT, EXTRACTION, SOURCE
    original_value_json = Column(Text, nullable=False)
    corrected_value_json = Column(Text, nullable=False)
    notes = Column(Text, nullable=True)
    version = Column(Integer, default=1, nullable=False)
    reviewed_at_utc = Column(String(64), nullable=False, index=True)


# ==============================================================================
# PS-08A: HISTORICAL DISCLOSURE RESEARCH & EVENT-RISK VALIDATION MODELS
# ==============================================================================


class DisclosureBackfillJobRecord(Base):
    """Resumable chunked NSE historical disclosure backfill master job record."""
    __tablename__ = "disclosure_backfill_jobs"

    id = Column(Integer, primary_key=True, autoincrement=True)
    job_id = Column(String(64), unique=True, nullable=False, index=True)
    source_id = Column(String(64), nullable=False)
    universe_mode = Column(String(48), nullable=False)  # CURRENT_NIFTY50_BACKFILL, POINT_IN_TIME_NIFTY50
    start_date = Column(String(32), nullable=False)
    end_date = Column(String(32), nullable=False)
    status = Column(String(32), nullable=False, index=True)  # PENDING, RUNNING, PAUSED, COMPLETED, PARTIAL, FAILED
    total_symbols = Column(Integer, default=0, nullable=False)
    completed_symbols = Column(Integer, default=0, nullable=False)
    total_windows = Column(Integer, default=0, nullable=False)
    successful_windows = Column(Integer, default=0, nullable=False)
    failed_windows = Column(Integer, default=0, nullable=False)
    fetched_records = Column(Integer, default=0, nullable=False)
    persisted_records = Column(Integer, default=0, nullable=False)
    duplicate_records = Column(Integer, default=0, nullable=False)
    revised_records = Column(Integer, default=0, nullable=False)
    events_processed = Column(Integer, default=0, nullable=False)
    config_hash = Column(String(64), nullable=False)
    started_at_utc = Column(String(64), nullable=False, index=True)
    completed_at_utc = Column(String(64), nullable=True)
    job_json = Column(Text, nullable=False)


class DisclosureBackfillCheckpointRecord(Base):
    """Per-symbol, per-date-window resumable checkpoint & error tracking."""
    __tablename__ = "disclosure_backfill_checkpoints"

    id = Column(Integer, primary_key=True, autoincrement=True)
    checkpoint_id = Column(String(64), unique=True, nullable=False, index=True)
    job_id = Column(String(64), ForeignKey("disclosure_backfill_jobs.job_id", ondelete="CASCADE"), nullable=False, index=True)
    nse_symbol = Column(String(32), nullable=False, index=True)
    window_index = Column(Integer, nullable=False)
    window_start = Column(String(32), nullable=False)
    window_end = Column(String(32), nullable=False)
    status = Column(String(24), nullable=False, index=True)  # PENDING, COMPLETED, FAILED, SKIPPED
    fetched_count = Column(Integer, default=0, nullable=False)
    persisted_count = Column(Integer, default=0, nullable=False)
    duplicate_count = Column(Integer, default=0, nullable=False)
    revised_count = Column(Integer, default=0, nullable=False)
    error_message = Column(Text, nullable=True)
    updated_at_utc = Column(String(64), nullable=False)

    __table_args__ = (
        UniqueConstraint("job_id", "nse_symbol", "window_start", "window_end", name="uq_bf_job_sym_win"),
    )


class HistoricalDisclosureQualityAuditRecord(Base):
    """Auditable historical data, timestamp, entity, OHLCV & survivorship eligibility snapshot."""
    __tablename__ = "historical_disclosure_quality_audits"

    id = Column(Integer, primary_key=True, autoincrement=True)
    audit_id = Column(String(64), unique=True, nullable=False, index=True)
    universe_mode = Column(String(48), nullable=False)
    start_date = Column(String(32), nullable=False)
    end_date = Column(String(32), nullable=False)
    eligibility_status = Column(String(32), nullable=False, index=True)
    is_survivorship_bias_free = Column(Boolean, default=False, nullable=False)
    total_events_audited = Column(Integer, default=0, nullable=False)
    eligible_events_count = Column(Integer, default=0, nullable=False)
    created_at_utc = Column(String(64), nullable=False, index=True)
    audit_json = Column(Text, nullable=False)


class EventStudyExperimentRecord(Base):
    """Empirical category/polarity/importance/regime event impact research study."""
    __tablename__ = "event_study_experiments"

    id = Column(Integer, primary_key=True, autoincrement=True)
    study_id = Column(String(64), unique=True, nullable=False, index=True)
    dataset_id = Column(String(64), nullable=False, index=True)
    dataset_hash = Column(String(64), nullable=False)
    benchmark = Column(String(32), nullable=False)
    eligibility_status = Column(String(32), nullable=False)
    total_events_analyzed = Column(Integer, default=0, nullable=False)
    created_at_utc = Column(String(64), nullable=False, index=True)
    study_json = Column(Text, nullable=False)


class EventRiskPolicyRecord(Base):
    """Immutable versioned research-only event-risk filter policy definition."""
    __tablename__ = "event_risk_policies"

    id = Column(Integer, primary_key=True, autoincrement=True)
    policy_id = Column(String(64), unique=True, nullable=False, index=True)
    policy_name = Column(String(128), nullable=False)
    policy_type = Column(String(48), nullable=False)  # CONTROL_NONE, EARNINGS_WINDOW, REGULATORY_WINDOW, IMPORTANCE_THRESHOLD, CATEGORY_RULE, SENTIMENT_FILTER, COMBINED
    policy_version = Column(String(32), nullable=False)
    config_hash = Column(String(64), nullable=False, index=True)
    policy_json = Column(Text, nullable=False)
    created_at_utc = Column(String(64), nullable=False)


class EventAwareStrategyExperimentRecord(Base):
    """Baseline vs Event-Aware strategy comparison, walk-forward, opportunity-cost & holdout results."""
    __tablename__ = "event_aware_strategy_experiments"

    id = Column(Integer, primary_key=True, autoincrement=True)
    experiment_id = Column(String(64), unique=True, nullable=False, index=True)
    strategy_id = Column(String(64), nullable=False, index=True)
    strategy_version_id = Column(String(64), nullable=False)
    policy_id = Column(String(64), ForeignKey("event_risk_policies.policy_id"), nullable=False, index=True)
    dataset_id = Column(String(64), nullable=False)
    dataset_hash = Column(String(64), nullable=False)
    experiment_mode = Column(String(32), nullable=False)  # SINGLE_COMPARISON, WALK_FORWARD, HOLDOUT
    start_date = Column(String(32), nullable=False)
    end_date = Column(String(32), nullable=False)
    acceptance_status = Column(String(32), nullable=False, index=True)  # RESEARCH_VALIDATED, ELIGIBLE_WITH_LIMITATIONS, INSUFFICIENT_EVIDENCE, REJECTED_NEGATIVE_IMPACT
    config_hash = Column(String(64), nullable=False)
    created_at_utc = Column(String(64), nullable=False, index=True)
    result_json = Column(Text, nullable=False)


class EventDecisionAuditRecord(Base):
    """Point-in-time allow/restrict strategy entry decision audit trail (event.available_at <= decision_ts)."""
    __tablename__ = "event_decision_audits"

    id = Column(Integer, primary_key=True, autoincrement=True)
    audit_row_id = Column(String(64), unique=True, nullable=False, index=True)
    experiment_id = Column(String(64), ForeignKey("event_aware_strategy_experiments.experiment_id", ondelete="CASCADE"), nullable=False, index=True)
    symbol = Column(String(32), nullable=False, index=True)
    decision_date = Column(String(32), nullable=False, index=True)
    decision_timestamp_utc = Column(String(64), nullable=False)
    policy_id = Column(String(64), nullable=False)
    decision = Column(String(32), nullable=False)  # ALLOW, ALLOW_WITH_WARNING, RESTRICT
    reason = Column(Text, nullable=False)
    matched_event_ids_json = Column(Text, nullable=False)


class ForwardDisclosureCollectionRunRecord(Base):
    """Scheduled/manual incremental forward disclosure collection log & stale-source health."""
    __tablename__ = "forward_disclosure_collection_runs"

    id = Column(Integer, primary_key=True, autoincrement=True)
    collection_id = Column(String(64), unique=True, nullable=False, index=True)
    trigger_mode = Column(String(24), nullable=False)  # MANUAL, SCHEDULED
    status = Column(String(24), nullable=False, index=True)  # COMPLETED, PARTIAL, FAILED
    total_sources_polled = Column(Integer, default=0, nullable=False)
    healthy_sources = Column(Integer, default=0, nullable=False)
    stale_or_failed_sources = Column(Integer, default=0, nullable=False)
    new_articles = Column(Integer, default=0, nullable=False)
    revised_articles = Column(Integer, default=0, nullable=False)
    new_events = Column(Integer, default=0, nullable=False)
    started_at_utc = Column(String(64), nullable=False, index=True)
    completed_at_utc = Column(String(64), nullable=True)
    summary_json = Column(Text, nullable=False)


# ==============================================================================
# PS-09: PORTFOLIO CONSTRUCTION & CAPITAL ALLOCATION ENGINE MODELS
# ==============================================================================


class PortfolioConstructionRunRecord(Base):
    """Master reproducible PS-09 allocation run record."""
    __tablename__ = "portfolio_construction_runs"

    id = Column(Integer, primary_key=True, autoincrement=True)
    allocation_run_id = Column(String(64), unique=True, nullable=False, index=True)
    decision_date = Column(String(32), nullable=False, index=True)
    operating_mode = Column(String(32), nullable=False)
    optimizer_used = Column(String(48), nullable=False)
    solver_status = Column(String(32), nullable=False)
    fallback_used = Column(Boolean, default=False, nullable=False)
    total_capital_inr = Column(Float, nullable=False)
    invested_capital_inr = Column(Float, nullable=False)
    cash_reserve_inr = Column(Float, nullable=False)
    config_hash = Column(String(64), nullable=False, index=True)
    dataset_hash = Column(String(64), nullable=False)
    created_at_utc = Column(String(64), nullable=False, index=True)
    plan_json = Column(Text, nullable=False)


class PortfolioCandidateRecord(Base):
    """Normalized candidate opportunity and eligibility snapshot per run."""
    __tablename__ = "portfolio_candidates"

    id = Column(Integer, primary_key=True, autoincrement=True)
    record_uid = Column(String(80), unique=True, nullable=False, index=True)
    allocation_run_id = Column(String(64), nullable=False, index=True)
    candidate_id = Column(String(64), nullable=False, index=True)
    symbol = Column(String(32), nullable=False, index=True)
    strategy_id = Column(String(64), nullable=False)
    decision_date = Column(String(32), nullable=False)
    eligibility_status = Column(String(32), nullable=False)
    rank_position = Column(Integer, nullable=True)
    total_score = Column(Float, nullable=True)
    candidate_json = Column(Text, nullable=False)


class PortfolioOptimizationResultRecord(Base):
    """Solver weights, convergence, objective value & fallback metadata."""
    __tablename__ = "portfolio_optimization_results"

    id = Column(Integer, primary_key=True, autoincrement=True)
    opt_result_id = Column(String(64), unique=True, nullable=False, index=True)
    allocation_run_id = Column(String(64), nullable=False, index=True)
    optimizer_name = Column(String(48), nullable=False)
    optimizer_version = Column(String(32), nullable=False)
    solver_status = Column(String(32), nullable=False)
    converged = Column(Boolean, default=False, nullable=False)
    fallback_used = Column(Boolean, default=False, nullable=False)
    estimated_volatility_pct = Column(Float, nullable=True)
    diversification_ratio = Column(Float, nullable=True)
    result_json = Column(Text, nullable=False)


class PortfolioConstraintResultRecord(Base):
    """Hard/soft portfolio constraint evaluation audit record."""
    __tablename__ = "portfolio_constraint_results"

    id = Column(Integer, primary_key=True, autoincrement=True)
    check_uid = Column(String(80), unique=True, nullable=False, index=True)
    allocation_run_id = Column(String(64), nullable=False, index=True)
    constraint_name = Column(String(64), nullable=False)
    severity = Column(String(16), nullable=False)
    passed = Column(Boolean, nullable=False)
    limit_value = Column(Float, nullable=True)
    observed_value = Column(Float, nullable=True)
    details = Column(Text, nullable=False)


class PortfolioAllocationRecord(Base):
    """Whole-share position allocation & stop-loss/liquidity metrics."""
    __tablename__ = "portfolio_allocations"

    id = Column(Integer, primary_key=True, autoincrement=True)
    alloc_uid = Column(String(80), unique=True, nullable=False, index=True)
    allocation_run_id = Column(String(64), ForeignKey("portfolio_construction_runs.allocation_run_id", ondelete="CASCADE"), nullable=False, index=True)
    symbol = Column(String(32), nullable=False, index=True)
    strategy_id = Column(String(64), nullable=False)
    target_weight = Column(Float, nullable=False)
    actual_weight = Column(Float, nullable=False)
    target_shares = Column(Integer, nullable=False)
    allocated_capital_inr = Column(Float, nullable=False)
    stop_loss_risk_inr = Column(Float, nullable=False)
    risk_contribution_pct = Column(Float, nullable=False)
    allocation_json = Column(Text, nullable=False)


class PortfolioRiskSnapshotRecord(Base):
    """Covariance, correlation warnings & risk contribution snapshot."""
    __tablename__ = "portfolio_risk_snapshots"

    id = Column(Integer, primary_key=True, autoincrement=True)
    risk_snap_id = Column(String(64), unique=True, nullable=False, index=True)
    allocation_run_id = Column(String(64), nullable=True, index=True)
    estimation_date = Column(String(32), nullable=False, index=True)
    covariance_method = Column(String(32), nullable=False)
    portfolio_volatility_pct = Column(Float, nullable=True)
    diversification_ratio = Column(Float, nullable=True)
    dataset_hash = Column(String(64), nullable=False)
    risk_json = Column(Text, nullable=False)


class PortfolioRebalanceRecord(Base):
    """Simulation-only rebalance proposal & turnover/cost accounting."""
    __tablename__ = "portfolio_rebalance_runs"

    id = Column(Integer, primary_key=True, autoincrement=True)
    rebalance_id = Column(String(64), unique=True, nullable=False, index=True)
    decision_date = Column(String(32), nullable=False, index=True)
    rebalance_mode = Column(String(32), nullable=False)
    should_rebalance = Column(Boolean, nullable=False)
    estimated_turnover_pct = Column(Float, nullable=False)
    estimated_total_costs_inr = Column(Float, nullable=False)
    post_rebalance_cash_inr = Column(Float, nullable=False)
    paper_execution_performed = Column(Boolean, default=False, nullable=False)
    config_hash = Column(String(64), nullable=False)
    created_at_utc = Column(String(64), nullable=False)
    rebalance_json = Column(Text, nullable=False)


class PortfolioResearchExperimentRecord(Base):
    """Multi-allocator comparison, walk-forward, or robustness experiment."""
    __tablename__ = "portfolio_research_experiments"

    id = Column(Integer, primary_key=True, autoincrement=True)
    experiment_id = Column(String(64), unique=True, nullable=False, index=True)
    experiment_type = Column(String(32), nullable=False, index=True)  # COMPARISON, WALK_FORWARD, ROBUSTNESS
    start_date = Column(String(32), nullable=False)
    end_date = Column(String(32), nullable=False)
    is_survivorship_bias_free = Column(Boolean, default=False, nullable=False)
    config_hash = Column(String(64), nullable=False)
    created_at_utc = Column(String(64), nullable=False, index=True)
    result_json = Column(Text, nullable=False)


class PortfolioResearchFoldRecord(Base):
    """Chronological walk-forward fold record linked to PS-09 experiment."""
    __tablename__ = "portfolio_research_folds"

    id = Column(Integer, primary_key=True, autoincrement=True)
    fold_uid = Column(String(80), unique=True, nullable=False, index=True)
    experiment_id = Column(String(64), ForeignKey("portfolio_research_experiments.experiment_id", ondelete="CASCADE"), nullable=False, index=True)
    fold_index = Column(Integer, nullable=False)
    train_start = Column(String(32), nullable=False)
    train_end = Column(String(32), nullable=False)
    test_start = Column(String(32), nullable=False)
    test_end = Column(String(32), nullable=False)
    is_holdout = Column(Boolean, default=False, nullable=False)
    fold_json = Column(Text, nullable=False)


class PortfolioAllocationAuditRecord(Base):
    """Explainable decision & event-risk attribution log for PS-09 runs."""
    __tablename__ = "portfolio_allocation_audits"

    id = Column(Integer, primary_key=True, autoincrement=True)
    audit_uid = Column(String(80), unique=True, nullable=False, index=True)
    allocation_run_id = Column(String(64), nullable=False, index=True)
    symbol = Column(String(32), nullable=False, index=True)
    decision = Column(String(32), nullable=False)
    event_risk_status = Column(String(32), nullable=False)
    explanation = Column(Text, nullable=False)
    created_at_utc = Column(String(64), nullable=False)


# ==============================================================================
# PS-10: EXECUTION QUALITY & MARKET MICROSTRUCTURE RESEARCH MODELS
# ==============================================================================


class ExecutionResearchExperimentRecord(Base):
    """Master reproducible PS-10 execution research experiment record."""
    __tablename__ = "execution_research_experiments"

    id = Column(Integer, primary_key=True, autoincrement=True)
    experiment_id = Column(String(64), unique=True, nullable=False, index=True)
    experiment_type = Column(String(32), nullable=False, index=True)  # STRATEGY_RESEARCH, WALK_FORWARD, ROBUSTNESS, QUALITY_AUDIT
    strategy_id = Column(String(64), nullable=True, index=True)
    start_date = Column(String(32), nullable=True)
    end_date = Column(String(32), nullable=True)
    config_hash = Column(String(64), nullable=False, index=True)
    dataset_hash = Column(String(64), nullable=False)
    created_at_utc = Column(String(64), nullable=False, index=True)
    result_json = Column(Text, nullable=False)


class ExecutionQualityAuditRecord(Base):
    """Normalized execution data-quality & fill-lifecycle audit snapshot."""
    __tablename__ = "execution_quality_audits"

    id = Column(Integer, primary_key=True, autoincrement=True)
    audit_id = Column(String(64), unique=True, nullable=False, index=True)
    source_scope = Column(String(128), nullable=False)
    total_orders_inspected = Column(Integer, default=0, nullable=False)
    observed_paper_orders_count = Column(Integer, default=0, nullable=False)
    simulated_backtest_orders_count = Column(Integer, default=0, nullable=False)
    created_at_utc = Column(String(64), nullable=False, index=True)
    audit_json = Column(Text, nullable=False)


class ExecutionCostAnalysisRecord(Base):
    """Transaction cost decomposition & implementation shortfall analysis snapshot."""
    __tablename__ = "execution_cost_analyses"

    id = Column(Integer, primary_key=True, autoincrement=True)
    analysis_id = Column(String(64), unique=True, nullable=False, index=True)
    total_orders_analyzed = Column(Integer, default=0, nullable=False)
    total_notional_inr = Column(Float, default=0.0, nullable=False)
    total_execution_cost_inr = Column(Float, default=0.0, nullable=False)
    mean_cost_bps = Column(Float, nullable=True)
    created_at_utc = Column(String(64), nullable=False, index=True)
    report_json = Column(Text, nullable=False)


class ExecutionLiquiditySnapshotRecord(Base):
    """Point-in-time universe liquidity & participation capacity analysis snapshot."""
    __tablename__ = "execution_liquidity_snapshots"

    id = Column(Integer, primary_key=True, autoincrement=True)
    analysis_id = Column(String(64), unique=True, nullable=False, index=True)
    as_of_date = Column(String(32), nullable=False, index=True)
    lookback_sessions = Column(Integer, nullable=False)
    symbols_evaluated = Column(Integer, default=0, nullable=False)
    created_at_utc = Column(String(64), nullable=False)
    liquidity_json = Column(Text, nullable=False)


class ExecutionPolicyRecord(Base):
    """Immutable versioned research execution policy definition (POL_A..POL_G)."""
    __tablename__ = "execution_policies"

    id = Column(Integer, primary_key=True, autoincrement=True)
    policy_id = Column(String(64), unique=True, nullable=False, index=True)
    policy_name = Column(String(128), nullable=False)
    policy_type = Column(String(48), nullable=False)
    policy_version = Column(String(32), nullable=False)
    config_hash = Column(String(64), nullable=False, index=True)
    policy_json = Column(Text, nullable=False)
    created_at_utc = Column(String(64), nullable=False)


class ExecutionPolicyResultRecord(Base):
    """Per-policy comparison outcome row linked to a PS-10 strategy experiment."""
    __tablename__ = "execution_policy_results"

    id = Column(Integer, primary_key=True, autoincrement=True)
    row_uid = Column(String(80), unique=True, nullable=False, index=True)
    experiment_id = Column(String(64), ForeignKey("execution_research_experiments.experiment_id", ondelete="CASCADE"), nullable=False, index=True)
    policy_id = Column(String(64), nullable=False, index=True)
    strategy_id = Column(String(64), nullable=False)
    net_pnl_inr = Column(Float, nullable=False)
    gross_pnl_inr = Column(Float, nullable=False)
    total_all_in_cost_inr = Column(Float, nullable=False)
    viability_status = Column(String(48), nullable=False)
    row_json = Column(Text, nullable=False)


class ExecutionSimulationRecord(Base):
    """Deterministic research-only single-order execution simulation trace."""
    __tablename__ = "execution_simulations"

    id = Column(Integer, primary_key=True, autoincrement=True)
    simulation_id = Column(String(64), unique=True, nullable=False, index=True)
    symbol = Column(String(32), nullable=False, index=True)
    order_style = Column(String(32), nullable=False)
    requested_quantity = Column(Integer, nullable=False)
    filled_quantity = Column(Integer, nullable=False)
    provenance = Column(String(32), nullable=False)
    seed = Column(Integer, nullable=False)
    sim_json = Column(Text, nullable=False)


class MarketImpactEstimateRecord(Base):
    """Hypothetical market-impact sensitivity & calibration eligibility audit."""
    __tablename__ = "market_impact_estimates"

    id = Column(Integer, primary_key=True, autoincrement=True)
    report_id = Column(String(64), unique=True, nullable=False, index=True)
    as_of_date = Column(String(32), nullable=False, index=True)
    calibration_eligible = Column(Boolean, default=False, nullable=False)
    observed_calibration_samples = Column(Integer, default=0, nullable=False)
    created_at_utc = Column(String(64), nullable=False)
    impact_json = Column(Text, nullable=False)


class ExecutionResearchFoldRecord(Base):
    """Chronological walk-forward fold record for execution policy validation."""
    __tablename__ = "execution_research_folds"

    id = Column(Integer, primary_key=True, autoincrement=True)
    fold_uid = Column(String(80), unique=True, nullable=False, index=True)
    experiment_id = Column(String(64), ForeignKey("execution_research_experiments.experiment_id", ondelete="CASCADE"), nullable=False, index=True)
    fold_index = Column(Integer, nullable=False)
    train_start = Column(String(32), nullable=False)
    train_end = Column(String(32), nullable=False)
    test_start = Column(String(32), nullable=False)
    test_end = Column(String(32), nullable=False)
    is_holdout = Column(Boolean, default=False, nullable=False)
    fold_json = Column(Text, nullable=False)


class ExecutionCapacityAnalysisRecord(Base):
    """Read-only PS-09 portfolio execution capacity, cost & bottleneck assessment."""
    __tablename__ = "execution_capacity_analyses"

    id = Column(Integer, primary_key=True, autoincrement=True)
    analysis_id = Column(String(64), unique=True, nullable=False, index=True)
    ps09_allocation_run_id = Column(String(64), nullable=False, index=True)
    decision_date = Column(String(32), nullable=False)
    total_all_in_cost_inr = Column(Float, nullable=False)
    portfolio_capacity_5pct_adv_inr = Column(Float, nullable=True)
    created_at_utc = Column(String(64), nullable=False)
    capacity_json = Column(Text, nullable=False)


# ==============================================================================
# PS-11: Quantitative Strategy Intelligence & Adaptive Allocation Models
# ==============================================================================


class StrategyIntelligenceExperimentRecord(Base):
    """Master reproducible PS-11 multi-strategy research experiment."""
    __tablename__ = "strategy_intelligence_experiments"

    id = Column(Integer, primary_key=True, autoincrement=True)
    experiment_id = Column(String(64), unique=True, nullable=False, index=True)
    experiment_type = Column(String(48), nullable=False, index=True)
    start_date = Column(String(32), nullable=True)
    end_date = Column(String(32), nullable=True)
    decision_date = Column(String(32), nullable=True, index=True)
    config_hash = Column(String(64), nullable=False, index=True)
    dataset_hash = Column(String(64), nullable=False)
    conclusion = Column(String(48), nullable=True)
    random_seed = Column(Integer, default=42, nullable=False)
    created_at_utc = Column(String(64), nullable=False, index=True)
    result_json = Column(Text, nullable=False)


class StrategyEligibilityRecord(Base):
    """Point-in-time strategy eligibility gate snapshot."""
    __tablename__ = "strategy_intelligence_eligibility"

    id = Column(Integer, primary_key=True, autoincrement=True)
    evaluation_id = Column(String(64), unique=True, nullable=False, index=True)
    strategy_id = Column(String(64), nullable=False, index=True)
    strategy_version = Column(String(32), nullable=False)
    as_of_date = Column(String(32), nullable=False, index=True)
    eligibility_status = Column(String(48), nullable=False, index=True)
    config_hash = Column(String(64), nullable=False)
    created_at_utc = Column(String(64), nullable=False)
    eligibility_json = Column(Text, nullable=False)


class StrategyRankingRecord(Base):
    """Transparent multi-factor strategy ranking snapshot."""
    __tablename__ = "strategy_intelligence_rankings"

    id = Column(Integer, primary_key=True, autoincrement=True)
    ranking_id = Column(String(64), unique=True, nullable=False, index=True)
    as_of_date = Column(String(32), nullable=False, index=True)
    weights_version = Column(String(32), nullable=False)
    config_hash = Column(String(64), nullable=False)
    created_at_utc = Column(String(64), nullable=False)
    ranking_json = Column(Text, nullable=False)


class StrategyPerformanceSnapshotRecord(Base):
    """Cost-adjusted strategy performance and rolling statistics snapshot."""
    __tablename__ = "strategy_intelligence_performance_snapshots"

    id = Column(Integer, primary_key=True, autoincrement=True)
    snapshot_id = Column(String(64), unique=True, nullable=False, index=True)
    strategy_id = Column(String(64), nullable=False, index=True)
    start_date = Column(String(32), nullable=False)
    end_date = Column(String(32), nullable=False)
    net_return_pct = Column(Float, nullable=True)
    sharpe_ratio = Column(Float, nullable=True)
    provenance = Column(String(48), nullable=False)
    created_at_utc = Column(String(64), nullable=False)
    performance_json = Column(Text, nullable=False)


class StrategyCorrelationSnapshotRecord(Base):
    """Synchronized multi-strategy correlation & clustering analysis snapshot."""
    __tablename__ = "strategy_intelligence_correlations"

    id = Column(Integer, primary_key=True, autoincrement=True)
    correlation_id = Column(String(64), unique=True, nullable=False, index=True)
    as_of_date = Column(String(32), nullable=False, index=True)
    lookback_sessions = Column(Integer, nullable=False)
    effective_num_strategies = Column(Float, nullable=True)
    created_at_utc = Column(String(64), nullable=False)
    correlation_json = Column(Text, nullable=False)


class StrategyAllocationExperimentRecord(Base):
    """Static & adaptive allocation method comparison experiment."""
    __tablename__ = "strategy_intelligence_allocation_experiments"

    id = Column(Integer, primary_key=True, autoincrement=True)
    experiment_id = Column(String(64), unique=True, nullable=False, index=True)
    decision_date = Column(String(32), nullable=False, index=True)
    baseline_method = Column(String(48), nullable=False)
    candidate_method = Column(String(48), nullable=False)
    conclusion = Column(String(48), nullable=False)
    config_hash = Column(String(64), nullable=False)
    created_at_utc = Column(String(64), nullable=False)
    experiment_json = Column(Text, nullable=False)


class StrategyAllocationDecisionRecord(Base):
    """Chronological frozen allocation weight decision at a decision timestamp."""
    __tablename__ = "strategy_intelligence_allocation_decisions"

    id = Column(Integer, primary_key=True, autoincrement=True)
    decision_id = Column(String(64), unique=True, nullable=False, index=True)
    experiment_id = Column(String(64), nullable=True, index=True)
    method = Column(String(48), nullable=False, index=True)
    decision_date = Column(String(32), nullable=False, index=True)
    information_cutoff_date = Column(String(32), nullable=False)
    turnover = Column(Float, default=0.0, nullable=False)
    fallback_used = Column(Boolean, default=False, nullable=False)
    config_hash = Column(String(64), nullable=False)
    created_at_utc = Column(String(64), nullable=False)
    decision_json = Column(Text, nullable=False)


class MultiStrategyPortfolioRunRecord(Base):
    """Unified multi-strategy portfolio aggregation & conflict resolution evaluation."""
    __tablename__ = "strategy_intelligence_portfolio_runs"

    id = Column(Integer, primary_key=True, autoincrement=True)
    portfolio_run_id = Column(String(64), unique=True, nullable=False, index=True)
    as_of_date = Column(String(32), nullable=False, index=True)
    conflict_policy = Column(String(48), nullable=False)
    total_allocated_capital_inr = Column(Float, nullable=False)
    estimated_execution_cost_inr = Column(Float, default=0.0, nullable=False)
    config_hash = Column(String(64), nullable=False)
    created_at_utc = Column(String(64), nullable=False)
    portfolio_json = Column(Text, nullable=False)


class AdaptiveAllocationFoldRecord(Base):
    """Chronological walk-forward fold record comparing adaptive vs baseline allocation."""
    __tablename__ = "strategy_intelligence_walk_forward_folds"

    id = Column(Integer, primary_key=True, autoincrement=True)
    fold_uid = Column(String(80), unique=True, nullable=False, index=True)
    experiment_id = Column(String(64), nullable=False, index=True)
    fold_index = Column(Integer, nullable=False)
    train_start = Column(String(32), nullable=False)
    train_end = Column(String(32), nullable=False)
    test_start = Column(String(32), nullable=False)
    test_end = Column(String(32), nullable=False)
    is_holdout = Column(Boolean, default=False, nullable=False)
    fold_json = Column(Text, nullable=False)


class AdaptiveAllocationRobustnessRecord(Base):
    """Cost, liquidity, volatility, correlation & regime perturbation robustness test."""
    __tablename__ = "strategy_intelligence_robustness_results"

    id = Column(Integer, primary_key=True, autoincrement=True)
    robustness_id = Column(String(64), unique=True, nullable=False, index=True)
    start_date = Column(String(32), nullable=False)
    end_date = Column(String(32), nullable=False)
    random_seed = Column(Integer, default=42, nullable=False)
    created_at_utc = Column(String(64), nullable=False)
    robustness_json = Column(Text, nullable=False)


class StrategyCapitalBudgetRecord(Base):
    """Per-strategy risk, cost, capacity & drawdown capital budget snapshot."""
    __tablename__ = "strategy_intelligence_capital_budgets"

    id = Column(Integer, primary_key=True, autoincrement=True)
    budget_id = Column(String(64), unique=True, nullable=False, index=True)
    as_of_date = Column(String(32), nullable=False, index=True)
    total_capital_inr = Column(Float, nullable=False)
    created_at_utc = Column(String(64), nullable=False)
    budget_json = Column(Text, nullable=False)


class StrategyIntelligenceAuditRecord(Base):
    """Audit trail recording PS-11 pipeline invocations & safety invariants."""
    __tablename__ = "strategy_intelligence_audits"

    id = Column(Integer, primary_key=True, autoincrement=True)
    audit_id = Column(String(64), unique=True, nullable=False, index=True)
    action = Column(String(64), nullable=False, index=True)
    operating_mode = Column(String(32), nullable=False)
    details_json = Column(Text, nullable=False)
    created_at_utc = Column(String(64), nullable=False, index=True)


# ==============================================================================
# PS-12: Quant Research Dashboard & Operational Observability Models
# ==============================================================================


class DashboardHealthSnapshotRecord(Base):
    """Lightweight operational system health snapshot for PS-12."""
    __tablename__ = "dashboard_health_snapshots"

    id = Column(Integer, primary_key=True, autoincrement=True)
    snapshot_id = Column(String(64), unique=True, nullable=False, index=True)
    overall_status = Column(String(32), nullable=False, index=True)
    operating_mode = Column(String(32), nullable=False)
    db_connected = Column(Boolean, default=True, nullable=False)
    db_size_bytes = Column(Integer, default=0, nullable=False)
    healthy_subsystems = Column(Integer, default=0, nullable=False)
    degraded_subsystems = Column(Integer, default=0, nullable=False)
    stale_subsystems = Column(Integer, default=0, nullable=False)
    error_subsystems = Column(Integer, default=0, nullable=False)
    created_at_utc = Column(String(64), nullable=False, index=True)
    summary_json = Column(Text, nullable=False)


class DashboardSubsystemHealthRecord(Base):
    """Subsystem health probe snapshot for PS-02..PS-12 modules."""
    __tablename__ = "dashboard_subsystem_health"

    id = Column(Integer, primary_key=True, autoincrement=True)
    probe_id = Column(String(64), unique=True, nullable=False, index=True)
    subsystem = Column(String(64), nullable=False, index=True)
    status = Column(String(32), nullable=False, index=True)
    last_activity_utc = Column(String(64), nullable=True)
    diagnostic_message = Column(Text, nullable=False)
    checked_at_utc = Column(String(64), nullable=False, index=True)
    details_json = Column(Text, nullable=False)


class DashboardDataFreshnessRecord(Base):
    """Data source freshness snapshot tracking latest observations & staleness."""
    __tablename__ = "dashboard_data_freshness"

    id = Column(Integer, primary_key=True, autoincrement=True)
    freshness_id = Column(String(64), unique=True, nullable=False, index=True)
    source_name = Column(String(64), nullable=False, index=True)
    freshness_status = Column(String(32), nullable=False)
    last_observation_date = Column(String(64), nullable=True)
    age_days = Column(Integer, nullable=True)
    missing_count = Column(Integer, default=0, nullable=False)
    checked_at_utc = Column(String(64), nullable=False, index=True)


class DashboardOperationalEventRecord(Base):
    """Captured dashboard diagnostic/error event log (strictly secret-redacted)."""
    __tablename__ = "dashboard_operational_events"

    id = Column(Integer, primary_key=True, autoincrement=True)
    event_id = Column(String(64), unique=True, nullable=False, index=True)
    severity = Column(String(16), nullable=False, index=True)
    subsystem = Column(String(64), nullable=False, index=True)
    operation = Column(String(64), nullable=False)
    message = Column(Text, nullable=False)
    created_at_utc = Column(String(64), nullable=False, index=True)


class DashboardCacheMetadataRecord(Base):
    """Bounded TTL cache audit entries."""
    __tablename__ = "dashboard_cache_metadata"

    id = Column(Integer, primary_key=True, autoincrement=True)
    cache_key = Column(String(128), unique=True, nullable=False, index=True)
    ttl_seconds = Column(Integer, nullable=False)
    hit_count = Column(Integer, default=0, nullable=False)
    last_refreshed_utc = Column(String(64), nullable=False)


class DashboardAuditEventRecord(Base):
    """Read-only dashboard access/export audit trail."""
    __tablename__ = "dashboard_audit_events"

    id = Column(Integer, primary_key=True, autoincrement=True)
    audit_id = Column(String(64), unique=True, nullable=False, index=True)
    request_id = Column(String(64), nullable=False, index=True)
    endpoint = Column(String(128), nullable=False)
    status_code = Column(Integer, nullable=False)
    created_at_utc = Column(String(64), nullable=False, index=True)


class AgentSessionRecord(Base):
    """Persistent research & paper-trading agent session memory."""
    __tablename__ = "agent_sessions"

    id = Column(Integer, primary_key=True, autoincrement=True)
    session_id = Column(String(64), unique=True, nullable=False, index=True)
    parent_session_id = Column(String(64), nullable=True, index=True)
    user_objective = Column(Text, nullable=False)
    execution_mode = Column(String(48), nullable=False, default="DETERMINISTIC_FALLBACK", index=True)
    status = Column(String(32), nullable=False, default="RUNNING", index=True)
    gemini_status = Column(String(32), nullable=False, default="NOT_CONFIGURED")
    gemini_model = Column(String(64), nullable=True)
    paper_account_id = Column(String(64), nullable=False, index=True)
    selected_strategy = Column(String(128), nullable=True)
    selected_universe = Column(String(64), nullable=True)
    symbols_evaluated_json = Column(Text, nullable=True)
    plan_json = Column(Text, nullable=True)
    decision_summary_json = Column(Text, nullable=True)
    final_action = Column(String(32), nullable=True, index=True)
    explanation_text = Column(Text, nullable=True)
    error_message = Column(Text, nullable=True)
    created_at_utc = Column(String(64), nullable=False, index=True)
    completed_at_utc = Column(String(64), nullable=True)


class AgentToolCallRecord(Base):
    """Audit trail of constrained agent tool invocations."""
    __tablename__ = "agent_tool_calls"

    id = Column(Integer, primary_key=True, autoincrement=True)
    call_id = Column(String(64), unique=True, nullable=False, index=True)
    session_id = Column(String(64), nullable=False, index=True)
    step_index = Column(Integer, nullable=False, default=0)
    tool_name = Column(String(96), nullable=False, index=True)
    permission = Column(String(32), nullable=False)
    status = Column(String(32), nullable=False, index=True)
    arguments_json = Column(Text, nullable=True)
    result_summary_json = Column(Text, nullable=True)
    error_message = Column(Text, nullable=True)
    duration_ms = Column(Integer, nullable=True)
    created_at_utc = Column(String(64), nullable=False, index=True)


class AgentTimelineEventRecord(Base):
    """Ordered cognitive & execution trace events for UI/memory inspection."""
    __tablename__ = "agent_timeline_events"

    id = Column(Integer, primary_key=True, autoincrement=True)
    event_id = Column(String(64), unique=True, nullable=False, index=True)
    session_id = Column(String(64), nullable=False, index=True)
    seq_no = Column(Integer, nullable=False, default=0)
    event_type = Column(String(48), nullable=False, index=True)
    title = Column(String(160), nullable=False)
    detail_json = Column(Text, nullable=True)
    created_at_utc = Column(String(64), nullable=False, index=True)










