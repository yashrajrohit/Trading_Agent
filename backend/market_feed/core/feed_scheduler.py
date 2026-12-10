"""
Feed Lifecycle & APScheduler Manager for PS-04 Market Feed Engine.
Prevents overlapping concurrent poll executions, honors NSE market hours,
supports start/pause/resume/stop, and restarts cleanly from persisted FeedSessionRecord.
"""

import threading
import uuid
from datetime import datetime
from typing import Any, Callable, Dict, Optional

from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.interval import IntervalTrigger

from backend.market_feed.core.feed_coordinator import FeedCoordinator
from backend.utils.helpers import MARKET_TZ, get_current_ist_time
from backend.utils.logger import get_logger

logger = get_logger("feed_scheduler")


class FeedLifecycleManager:
    """Thread-safe lifecycle & scheduled polling controller."""

    def __init__(
        self,
        coordinator: Optional[FeedCoordinator] = None,
        on_quotes_callback: Optional[Callable[[list, Any], None]] = None,
    ):
        self.coordinator = coordinator or FeedCoordinator()
        self.on_quotes_callback = on_quotes_callback
        self._lock = threading.Lock()
        self._scheduler: Optional[BackgroundScheduler] = None
        self._current_session: Optional[Dict[str, Any]] = None
        self._paused: bool = False

    def start(
        self,
        start_background_scheduler: bool = False,
        as_of: Optional[datetime] = None,
    ) -> Dict[str, Any]:
        now_iso = (as_of or get_current_ist_time()).isoformat()
        val_errors = self.coordinator.registry.validate_startup_configuration()
        if val_errors:
            raise ValueError("MarketFeed startup validation failed: " + "; ".join(val_errors))

        sess_id = f"FSESS_{(as_of or get_current_ist_time()).strftime('%Y%m%d_%H%M%S')}_{uuid.uuid4().hex[:4].upper()}"
        sess = {
            "session_id": sess_id,
            "universe": self.coordinator.config.universe,
            "polling_mode": self.coordinator.config.polling_mode.value,
            "primary_provider": self.coordinator.config.primary_provider,
            "status": "RUNNING",
            "started_at": now_iso,
            "ended_at": None,
            "last_poll_at": None,
            "total_polls": 0,
            "total_observations_recorded": 0,
            "config": self.coordinator.config.model_dump(mode="json"),
        }
        self._current_session = sess
        self._paused = False
        self.coordinator.recorder.save_feed_session(sess)

        if start_background_scheduler and self._scheduler is None:
            self._scheduler = BackgroundScheduler(timezone=MARKET_TZ)
            self._scheduler.add_job(
                self.run_scheduled_tick,
                trigger=IntervalTrigger(seconds=self.coordinator.config.polling_interval_seconds, timezone=MARKET_TZ),
                id="ps04_feed_poll_job",
                max_instances=1,
                coalesce=True,
                replace_existing=True,
            )
            self._scheduler.start()
        return sess

    def pause(self, as_of: Optional[datetime] = None) -> Dict[str, Any]:
        self._paused = True
        sess = self._require_session()
        sess["status"] = "PAUSED"
        self.coordinator.recorder.save_feed_session(sess)
        return sess

    def resume(self, as_of: Optional[datetime] = None) -> Dict[str, Any]:
        self._paused = False
        sess = self._require_session()
        sess["status"] = "RUNNING"
        self.coordinator.recorder.save_feed_session(sess)
        return sess

    def stop(self, as_of: Optional[datetime] = None) -> Dict[str, Any]:
        self._paused = False
        if self._scheduler is not None:
            self._scheduler.shutdown(wait=False)
            self._scheduler = None
        sess = self._require_session()
        sess["status"] = "STOPPED"
        sess["ended_at"] = (as_of or get_current_ist_time()).isoformat()
        self.coordinator.recorder.save_feed_session(sess)
        return sess

    def recover_after_restart(self) -> Optional[Dict[str, Any]]:
        """Restore latest persisted FeedSessionRecord metadata safely after process restart."""
        latest = self.coordinator.recorder.load_latest_session()
        if not latest:
            return None
        self._current_session = latest
        self._paused = (latest.get("status") == "PAUSED")
        return latest

    def run_scheduled_tick(
        self,
        allow_when_market_closed: Optional[bool] = None,
        as_of: Optional[datetime] = None,
    ) -> Optional[Dict[str, Any]]:
        """Execute a single lock-protected poll tick cleanly (never blocks tests with threads)."""
        if self._paused:
            return {"status": "SKIPPED_PAUSED"}
        if not self._lock.acquire(blocking=False):
            return {"status": "SKIPPED_OVERLAPPING_LOCK"}

        try:
            sess = self._current_session
            sess_id = sess["session_id"] if sess else None
            quotes, summary = self.coordinator.poll_once(
                session_id=sess_id,
                allow_when_market_closed=allow_when_market_closed,
                as_of=as_of,
            )
            if sess:
                sess["last_poll_at"] = summary.captured_at
                sess["total_polls"] = int(sess.get("total_polls", 0)) + 1
                sess["total_observations_recorded"] = int(sess.get("total_observations_recorded", 0)) + len(quotes)
                self.coordinator.recorder.save_feed_session(sess)

            if self.on_quotes_callback and quotes:
                self.on_quotes_callback(quotes, summary)

            return {"status": "COMPLETED", "summary": summary, "quotes_count": len(quotes)}
        finally:
            self._lock.release()

    def _require_session(self) -> Dict[str, Any]:
        if self._current_session is None:
            rec = self.recover_after_restart()
            if rec is None:
                raise RuntimeError("No active or persisted FeedSession found.")
        assert self._current_session is not None
        return self._current_session

