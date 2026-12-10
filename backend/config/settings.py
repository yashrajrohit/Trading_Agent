"""
Application Configuration and Settings Module.
Loads environment configuration with safe defaults using Pydantic and python-dotenv.
"""

import os
from pathlib import Path
from typing import Literal
from dotenv import load_dotenv
from pydantic import BaseModel, Field

# Base directory of the project
BASE_DIR = Path(__file__).resolve().parent.parent.parent
BACKEND_DIR = BASE_DIR / "backend"

# Load .env file if it exists
dotenv_path = BASE_DIR / ".env"
if dotenv_path.exists():
    load_dotenv(dotenv_path=dotenv_path)


class Settings(BaseModel):
    """Global configuration settings for Market Data Engine."""

    # Environment
    environment: str = Field(
        default_factory=lambda: os.getenv("ENVIRONMENT", "development"),
        description="Execution environment"
    )
    log_level: str = Field(
        default_factory=lambda: os.getenv("LOG_LEVEL", "INFO"),
        description="Logging level"
    )

    # Universe Configuration
    active_universe: Literal["NIFTY_50", "NIFTY_100"] = Field(
        default_factory=lambda: os.getenv("ACTIVE_UNIVERSE", "NIFTY_50"),  # type: ignore
        description="Active stock universe"
    )
    benchmark_symbol: str = Field(
        default_factory=lambda: os.getenv("BENCHMARK_SYMBOL", "^NSEI"),
        description="Benchmark index symbol (Nifty 50)"
    )
    historical_period: str = Field(
        default_factory=lambda: os.getenv("HISTORICAL_PERIOD", "5y"),
        description="Initial historical data collection period"
    )
    price_interval: str = Field(
        default_factory=lambda: os.getenv("PRICE_INTERVAL", "1d"),
        description="Historical price interval"
    )

    # Price Configuration
    adjustment_basis: str = Field(
        default="unadjusted_with_adj_close",
        description="Basis for price collection (Open, High, Low, Close stored with separate Adj Close)"
    )

    # Directories
    base_dir: Path = BASE_DIR
    data_dir: Path = BASE_DIR / "data"
    raw_data_dir: Path = BASE_DIR / "data" / "raw"
    processed_data_dir: Path = BASE_DIR / "data" / "processed"
    prices_dir: Path = BASE_DIR / "data" / "prices"
    benchmarks_dir: Path = BASE_DIR / "data" / "benchmarks"
    indicators_dir: Path = BASE_DIR / "data" / "indicators"
    scans_dir: Path = BASE_DIR / "data" / "scans"
    watchlists_dir: Path = BASE_DIR / "data" / "watchlists"
    trading_dir: Path = BASE_DIR / "data" / "trading"
    backtests_dir: Path = BASE_DIR / "data" / "backtests"
    paper_trading_dir: Path = BASE_DIR / "data" / "paper_trading"
    market_feed_dir: Path = BASE_DIR / "data" / "market_feed"
    portfolio_monitoring_dir: Path = BASE_DIR / "data" / "portfolio_monitoring"
    trade_journal_dir: Path = BASE_DIR / "reports" / "trade_journal"
    strategy_research_dir: Path = BASE_DIR / "reports" / "strategy_research"
    news_intelligence_dir: Path = BASE_DIR / "reports" / "news_intelligence"
    event_risk_research_dir: Path = BASE_DIR / "reports" / "event_risk_research"
    portfolio_construction_dir: Path = BASE_DIR / "reports" / "portfolio_construction"
    execution_research_dir: Path = BASE_DIR / "reports" / "execution_research"
    strategy_intelligence_dir: Path = BASE_DIR / "reports" / "strategy_intelligence"
    logs_dir: Path = BASE_DIR / "logs"

    # Database
    db_path: Path = BASE_DIR / "data" / "market_data.db"
    database_url: str = Field(
        default_factory=lambda: os.getenv(
            "DATABASE_URL", f"sqlite:///{(BASE_DIR / 'data' / 'market_data.db').as_posix()}"
        )
    )

    # Request & Rate Limit Settings
    request_timeout: int = Field(
        default_factory=lambda: int(os.getenv("REQUEST_TIMEOUT", "15"))
    )
    max_retries: int = Field(
        default_factory=lambda: int(os.getenv("MAX_RETRIES", "4"))
    )
    retry_backoff_factor: float = Field(
        default_factory=lambda: float(os.getenv("RETRY_BACKOFF_FACTOR", "1.5"))
    )
    rate_limit_delay_seconds: float = Field(
        default_factory=lambda: float(os.getenv("RATE_LIMIT_DELAY_SECONDS", "0.25"))
    )

    # Data Freshness & Cache Settings (hours / days)
    price_freshness_hours: int = Field(
        default_factory=lambda: int(os.getenv("PRICE_FRESHNESS_HOURS", "20"))
    )
    fundamental_freshness_days: int = Field(
        default_factory=lambda: int(os.getenv("FUNDAMENTAL_FRESHNESS_DAYS", "7"))
    )
    financial_statement_freshness_days: int = Field(
        default_factory=lambda: int(os.getenv("FINANCIAL_STATEMENT_FRESHNESS_DAYS", "30"))
    )

    # Timezone
    market_timezone: str = Field(
        default_factory=lambda: os.getenv("MARKET_TIMEZONE", "Asia/Kolkata")
    )

    def model_post_init(self, __context):
        # Ensure directories exist
        for d in [
            self.data_dir,
            self.raw_data_dir,
            self.processed_data_dir,
            self.prices_dir,
            self.benchmarks_dir,
            self.indicators_dir,
            self.scans_dir,
            self.watchlists_dir,
            self.trading_dir,
            self.backtests_dir,
            self.paper_trading_dir,
            self.market_feed_dir,
            self.portfolio_monitoring_dir,
            self.trade_journal_dir,
            self.strategy_research_dir,
            self.news_intelligence_dir,
            self.event_risk_research_dir,
            self.portfolio_construction_dir,
            self.execution_research_dir,
            self.strategy_intelligence_dir,
            self.logs_dir,
        ]:
            d.mkdir(parents=True, exist_ok=True)


# Global singleton instance
settings = Settings()
