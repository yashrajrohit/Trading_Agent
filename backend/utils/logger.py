"""
Structured Logging Module for Market Data Engine.
Provides colorized console output and a single coordinated rotating file handler
per resolved log file path so multiple module loggers never trigger Windows [WinError 32]
rollover locks.
"""

import atexit
import sys
import logging
import threading
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Optional, Dict, Any
from backend.config.settings import settings


class FormatterWithExtra(logging.Formatter):
    """Custom formatter that includes timestamp, module, and level."""

    def format(self, record: logging.LogRecord) -> str:
        return super().format(record)


class WindowsSafeRotatingFileHandler(RotatingFileHandler):
    """RotatingFileHandler guarded against external-process WinError 32 file locks."""

    def doRollover(self) -> None:
        try:
            super().doRollover()
        except PermissionError:
            # If an external process holds a temporary handle to the target file on Windows,
            # reopen the stream and keep emitting rather than dropping log records or crashing.
            if not self.delay and self.stream is None:
                self.stream = self._open()


_logger_lock = threading.RLock()
_loggers: Dict[str, logging.Logger] = {}
_shared_file_handlers: Dict[Path, RotatingFileHandler] = {}


def _get_shared_file_handler(target_file: Path, level: int, formatter: logging.Formatter) -> RotatingFileHandler:
    resolved = target_file.resolve()
    handler = _shared_file_handlers.get(resolved)
    if handler is None:
        resolved.parent.mkdir(parents=True, exist_ok=True)
        handler = WindowsSafeRotatingFileHandler(
            filename=str(resolved),
            maxBytes=15 * 1024 * 1024,  # 15 MB
            backupCount=5,
            encoding="utf-8",
            delay=True,
        )
        handler.setLevel(level)
        handler.setFormatter(formatter)
        _shared_file_handlers[resolved] = handler
    elif level < handler.level:
        handler.setLevel(level)
    return handler


def shutdown_logging() -> None:
    """Flush and close all shared file handlers cleanly (safe to call multiple times)."""
    with _logger_lock:
        for resolved, handler in list(_shared_file_handlers.items()):
            for lg in list(_loggers.values()):
                if handler in lg.handlers:
                    lg.removeHandler(handler)
            try:
                handler.acquire()
                handler.flush()
                handler.close()
            except Exception:
                pass
            finally:
                try:
                    handler.release()
                except Exception:
                    pass
            _shared_file_handlers.pop(resolved, None)


atexit.register(shutdown_logging)


def setup_logger(
    name: str = "market_data_engine",
    log_level: Optional[str] = None,
    log_file: Optional[Path] = None,
) -> logging.Logger:
    """
    Set up or retrieve a logger with a console handler and a single shared
    coordinated rotating file handler per resolved log path.
    """
    with _logger_lock:
        level = getattr(logging, (log_level or settings.log_level).upper(), logging.INFO)
        target_file = (log_file or (settings.logs_dir / "market_data_engine.log")).resolve()

        log_format = "%(asctime)s | %(levelname)-8s | [%(name)s] [%(filename)s:%(lineno)d] - %(message)s"
        date_format = "%Y-%m-%d %H:%M:%S"
        formatter = FormatterWithExtra(fmt=log_format, datefmt=date_format)

        shared_file_handler = _get_shared_file_handler(target_file, level, formatter)

        if name in _loggers:
            existing = _loggers[name]
            existing.setLevel(level)
            if shared_file_handler not in existing.handlers:
                existing.addHandler(shared_file_handler)
            return existing

        logger = logging.getLogger(name)
        logger.setLevel(level)
        logger.propagate = False

        # 1. Console Handler (attach once)
        if not any(isinstance(h, logging.StreamHandler) and not isinstance(h, RotatingFileHandler) for h in logger.handlers):
            console_handler = logging.StreamHandler(sys.stdout)
            console_handler.setLevel(level)
            console_handler.setFormatter(formatter)
            logger.addHandler(console_handler)

        # 2. Coordinated Shared File Handler (no duplicate descriptors per file path)
        if shared_file_handler not in logger.handlers:
            logger.addHandler(shared_file_handler)

        _loggers[name] = logger
        return logger


def get_logger(name: str = "market_data_engine") -> logging.Logger:
    """Convenience getter for configured logger."""
    return setup_logger(name)


def log_collection_summary(logger: logging.Logger, summary: Dict[str, Any]) -> None:
    """
    Formats and logs an execution summary cleanly adhering to specifications.
    """
    banner = "=" * 65
    lines = [
        "",
        banner,
        f"  DATA COLLECTION SUMMARY: {summary.get('task_name', 'MARKET DATA ENGINE')}",
        banner,
        f"  Universe                 : {summary.get('universe', 'N/A')}",
        f"  Total Symbols Requested  : {summary.get('total_symbols', 0)}",
        f"  Successful               : {summary.get('successful', 0)}",
        f"  Partial                  : {summary.get('partial', 0)}",
        f"  Failed                   : {summary.get('failed', 0)}",
        f"  Benchmark Status         : {summary.get('benchmark_status', 'N/A')}",
        f"  Records Downloaded/Saved : {summary.get('records_count', 0)}",
        f"  Execution Duration       : {summary.get('duration_seconds', 0.0):.2f}s",
    ]
    if summary.get("errors"):
        lines.append("  Errors / Warnings:")
        for err in summary["errors"][:10]:
            lines.append(f"    - {err}")
        if len(summary["errors"]) > 10:
            lines.append(f"    ... and {len(summary['errors']) - 10} more errors.")
    lines.append(banner)
    lines.append("")
    logger.info("\n".join(lines))

