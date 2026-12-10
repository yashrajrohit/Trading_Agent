"""
Data Scheduler Module.
Automates periodic data collection, price synchronization, fundamental updates,
and data quality audits using APScheduler in the Asia/Kolkata timezone.
Jobs are lock-protected to prevent concurrent overlapping executions.
"""

import threading
from datetime import datetime
from typing import Optional
from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.schedulers.blocking import BlockingScheduler
from apscheduler.triggers.cron import CronTrigger
import pytz

from backend.config.settings import settings
from backend.data_engine.data_service import MarketDataService
from backend.utils.logger import get_logger

logger = get_logger("scheduler")

IST = pytz.timezone(settings.market_timezone)


class MarketDataScheduler:
    """Configures and runs background scheduled tasks for the Market Data Engine."""

    def __init__(self, service: Optional[MarketDataService] = None, blocking: bool = False):
        self.service = service or MarketDataService()
        self.scheduler = BlockingScheduler(timezone=IST) if blocking else BackgroundScheduler(timezone=IST)
        self._lock = threading.Lock()
        self._is_running_job = False

    def _execute_locked(self, job_name: str, target_fn) -> None:
        """Execute a job wrapped in a re-entrancy lock to prevent overlapping runs."""
        if not self._lock.acquire(blocking=False):
            logger.warning(f"Scheduler job '{job_name}' skipped: Another task is currently running.")
            return

        try:
            logger.info(f"--- Starting Scheduled Job: {job_name} ({datetime.now(IST)}) ---")
            target_fn()
            logger.info(f"--- Completed Scheduled Job: {job_name} ---")
        except Exception as exc:
            logger.error(f"Error in scheduled job '{job_name}': {exc}", exc_info=True)
        finally:
            self._lock.release()

    # Task methods (also directly callable manually)
    def job_daily_prices(self) -> None:
        """Daily post-market close price synchronization."""
        self._execute_locked(
            "DAILY_PRICE_UPDATE",
            lambda: self.service.refresh_prices(force_full=False)
        )

    def job_periodic_fundamentals(self) -> None:
        """Periodic company fundamentals update."""
        self._execute_locked(
            "PERIODIC_FUNDAMENTALS_UPDATE",
            lambda: self.service.refresh_fundamentals(force=False)
        )

    def job_periodic_statements(self) -> None:
        """Periodic financial statement update."""
        self._execute_locked(
            "PERIODIC_STATEMENT_UPDATE",
            lambda: self.service.refresh_financial_statements()
        )

    def job_sync_universe(self) -> None:
        """Periodic index constituent sync."""
        self._execute_locked(
            "SYNC_INDEX_UNIVERSE",
            lambda: self.service.universe_mgr.sync_universe_to_database()
        )

    def job_quality_check(self) -> None:
        """Run daily data-quality diagnostics."""
        def _check():
            symbols = self.service.get_active_symbols()
            logger.info(f"Running quality check across {len(symbols)} constituents...")
            for s in symbols:
                self.service.get_data_quality_report(s)
            status = self.service.get_collection_status()
            logger.info(f"Quality check complete. Status summary: {status}")

        self._execute_locked("QUALITY_AUDIT", _check)

    def configure_jobs(self) -> None:
        """Configure cron triggers for all scheduled routines."""
        # 1. Daily Prices: Mon-Fri at 16:30 IST (1 hour after NSE close at 15:30)
        self.scheduler.add_job(
            self.job_daily_prices,
            trigger=CronTrigger(day_of_week="mon-fri", hour=16, minute=30, timezone=IST),
            id="job_daily_prices",
            name="Daily NSE Price Update",
            replace_existing=True,
        )

        # 2. Weekly Fundamentals: Every Saturday at 10:00 AM IST
        self.scheduler.add_job(
            self.job_periodic_fundamentals,
            trigger=CronTrigger(day_of_week="sat", hour=10, minute=0, timezone=IST),
            id="job_weekly_fundamentals",
            name="Weekly Fundamentals Refresh",
            replace_existing=True,
        )

        # 3. Monthly Financial Statements: 1st of every month at 02:00 AM IST
        self.scheduler.add_job(
            self.job_periodic_statements,
            trigger=CronTrigger(day=1, hour=2, minute=0, timezone=IST),
            id="job_monthly_statements",
            name="Monthly Financial Statements Refresh",
            replace_existing=True,
        )

        # 4. Weekly Universe Sync: Every Sunday at 18:00 IST
        self.scheduler.add_job(
            self.job_sync_universe,
            trigger=CronTrigger(day_of_week="sun", hour=18, minute=0, timezone=IST),
            id="job_weekly_universe",
            name="Weekly Index Constituent Sync",
            replace_existing=True,
        )

        # 5. Daily Quality Check: Mon-Fri at 17:30 IST
        self.scheduler.add_job(
            self.job_quality_check,
            trigger=CronTrigger(day_of_week="mon-fri", hour=17, minute=30, timezone=IST),
            id="job_daily_quality",
            name="Daily Quality Audit",
            replace_existing=True,
        )

        logger.info("Configured all scheduled jobs in Asia/Kolkata timezone.")

    def start(self) -> None:
        """Start the scheduler."""
        self.configure_jobs()
        logger.info("Starting Market Data Engine Scheduler...")
        self.scheduler.start()

    def shutdown(self) -> None:
        """Gracefully shut down the scheduler."""
        if self.scheduler.running:
            self.scheduler.shutdown()
            logger.info("Market Data Engine Scheduler stopped.")

