"""
Retry utilities with exponential backoff and jitter.
"""

import time
import random
import functools
from typing import Callable, Type, Tuple, Any, Optional
from backend.utils.logger import get_logger

logger = get_logger("retry_handler")


class MarketDataEngineError(Exception):
    """Base exception for all market data engine errors."""
    pass


class DataSourceUnavailableError(MarketDataEngineError):
    """Raised when an external data source (NSE, Yahoo Finance) is unreachable."""
    pass


class RateLimitError(MarketDataEngineError):
    """Raised when request rate limits are hit."""
    pass


class DataValidationError(MarketDataEngineError):
    """Raised when market data fails structural or financial validation."""
    pass


def retry_with_backoff(
    max_retries: int = 3,
    backoff_factor: float = 1.5,
    jitter: bool = True,
    retry_exceptions: Tuple[Type[Exception], ...] = (Exception,),
    logger_instance: Optional[Any] = None,
):
    """
    Decorator for retrying functions with exponential backoff.

    :param max_retries: Maximum number of attempts before re-raising.
    :param backoff_factor: Multiplier for wait duration.
    :param jitter: Add random jitter to prevent thundering herd.
    :param retry_exceptions: Tuple of exceptions to catch and retry.
    :param logger_instance: Optional custom logger.
    """
    log = logger_instance or logger

    def decorator(func: Callable):
        @functools.wraps(func)
        def wrapper(*args, **kwargs):
            attempts = 0
            while attempts < max_retries:
                try:
                    return func(*args, **kwargs)
                except retry_exceptions as exc:
                    attempts += 1
                    if attempts >= max_retries:
                        log.error(
                            f"Function '{func.__name__}' failed after {attempts} attempts. Error: {exc}"
                        )
                        raise

                    wait_time = backoff_factor ** attempts
                    if jitter:
                        wait_time += random.uniform(0.1, 0.5)

                    log.warning(
                        f"Attempt {attempts}/{max_retries} for '{func.__name__}' failed: {exc}. "
                        f"Retrying in {wait_time:.2f}s..."
                    )
                    time.sleep(wait_time)
            return func(*args, **kwargs)

        return wrapper

    return decorator

