"""
Token-bucket rate limiter.

Ensures requests stay within a configurable requests-per-minute limit
to avoid triggering anti-scraping rate limits on target sites.

Usage:
    limiter = RateLimiter(requests_per_minute=10)
    limiter.acquire()          # blocks until a token is available
    make_request()

    # Or as a decorator:
    @limiter
    def make_request():
        ...
"""

import time
import threading


class RateLimiter:
    """Thread-safe token-bucket rate limiter."""

    def __init__(self, requests_per_minute: int = 10):
        """
        Args:
            requests_per_minute: Maximum allowed requests per 60 seconds.
        """
        if requests_per_minute <= 0:
            raise ValueError("requests_per_minute must be positive")

        self.rate = requests_per_minute / 60.0  # tokens added per second
        self.max_tokens = float(requests_per_minute)
        self.tokens = self.max_tokens           # start full
        self.last_refill = time.monotonic()
        self._lock = threading.Lock()

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def acquire(self, block: bool = True) -> bool:
        """
        Acquire one token (i.e., permission to make one request).

        Args:
            block: If True, sleep until a token is available.
                   If False, return immediately with False if no token.

        Returns:
            True if a token was acquired, False otherwise (only when block=False).
        """
        with self._lock:
            self._refill()

            if self.tokens >= 1.0:
                self.tokens -= 1.0
                return True

            if not block:
                return False

            # Calculate exact wait time and sleep
            wait_seconds = (1.0 - self.tokens) / self.rate
            self._lock.release()
            time.sleep(wait_seconds)
            self._lock.acquire()

            self._refill()
            self.tokens -= 1.0
            return True

    # ------------------------------------------------------------------
    # Decorator usage
    # ------------------------------------------------------------------

    def __call__(self, func):
        """Allow use as a function decorator: @limiter."""
        def wrapper(*args, **kwargs):
            self.acquire()
            return func(*args, **kwargs)
        return wrapper

    # ------------------------------------------------------------------
    # Internal
    # ------------------------------------------------------------------

    def _refill(self):
        """Add tokens based on time elapsed since last refill."""
        now = time.monotonic()
        elapsed = now - self.last_refill
        self.tokens = min(self.max_tokens, self.tokens + elapsed * self.rate)
        self.last_refill = now
