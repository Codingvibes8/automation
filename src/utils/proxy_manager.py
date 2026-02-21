"""
Proxy rotation manager.

Loads a list of proxy addresses, validates them, and hands out
random working proxies to scrapers. Automatically excludes proxies
that have failed.

Proxy file format (one per line):
    http://host:port
    http://user:pass@host:port
    # Comments are ignored
"""

import random
import logging
import requests
from typing import Optional


class ProxyManager:
    """Manages a pool of rotating proxies with automatic failure tracking."""

    TEST_URL = "https://httpbin.org/ip"
    TEST_TIMEOUT = 10  # seconds

    def __init__(self, proxies: Optional[list[str]] = None):
        """
        Args:
            proxies: Optional initial list of proxy strings.
        """
        self.logger = logging.getLogger("ProxyManager")
        self.proxies: list[str] = list(proxies or [])
        self._failed: set[str] = set()

    # ------------------------------------------------------------------
    # Loading
    # ------------------------------------------------------------------

    def load_from_file(self, filepath: str) -> int:
        """
        Load proxies from a plain-text file (one proxy per line).

        Lines starting with '#' and blank lines are ignored.

        Returns:
            Number of proxies successfully loaded.
        """
        loaded = 0
        try:
            with open(filepath) as fh:
                for line in fh:
                    line = line.strip()
                    if line and not line.startswith("#"):
                        self.proxies.append(line)
                        loaded += 1
            self.logger.info(f"Loaded {loaded} proxies from {filepath}")
        except FileNotFoundError:
            self.logger.warning(f"Proxy file not found: {filepath}")
        return loaded

    # ------------------------------------------------------------------
    # Selection
    # ------------------------------------------------------------------

    def get_proxy(self) -> Optional[str]:
        """
        Return a random proxy from the working pool.

        Returns None if no working proxies are available.
        """
        available = [p for p in self.proxies if p not in self._failed]
        if not available:
            if self.proxies:
                self.logger.warning("All proxies have failed — using no proxy")
            return None
        return random.choice(available)

    # ------------------------------------------------------------------
    # Health management
    # ------------------------------------------------------------------

    def mark_failed(self, proxy: str):
        """Remove a proxy from the working pool after it fails."""
        self.logger.warning(f"Proxy marked as failed: {proxy}")
        self._failed.add(proxy)

    def test_proxy(self, proxy: str) -> bool:
        """
        Test a single proxy by making a request to httpbin.org/ip.

        Returns:
            True if the proxy is reachable, False otherwise.
        """
        try:
            resp = requests.get(
                self.TEST_URL,
                proxies={"http": proxy, "https": proxy},
                timeout=self.TEST_TIMEOUT,
            )
            return resp.status_code == 200
        except Exception:
            return False

    def test_all(self) -> dict[str, bool]:
        """
        Test every proxy and return a results dict {proxy: is_working}.

        Failed proxies are automatically added to the failed set.
        """
        results = {}
        for proxy in self.proxies:
            working = self.test_proxy(proxy)
            results[proxy] = working
            status = "OK" if working else "FAILED"
            self.logger.info(f"  {status}: {proxy}")
            if not working:
                self.mark_failed(proxy)
        return results

    # ------------------------------------------------------------------
    # Status
    # ------------------------------------------------------------------

    @property
    def available_count(self) -> int:
        """Number of proxies currently in the working pool."""
        return len([p for p in self.proxies if p not in self._failed])

    def __repr__(self) -> str:
        return (
            f"ProxyManager(total={len(self.proxies)}, "
            f"available={self.available_count}, "
            f"failed={len(self._failed)})"
        )
