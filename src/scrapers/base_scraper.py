"""
Base scraper class.

Provides shared functionality used by all scrapers:
- requests.Session with rotating User-Agent headers
- Exponential-backoff retry for failed HTTP requests
- Human-mimicking random delays between requests
- Optional proxy injection
"""

import time
import random
import logging
from abc import ABC, abstractmethod
from typing import Optional

import requests
from fake_useragent import UserAgent


class BaseScraper(ABC):
    """Abstract base class for all scrapers."""

    def __init__(self, config: dict, logger: Optional[logging.Logger] = None):
        self.config = config
        self.logger = logger or logging.getLogger(self.__class__.__name__)
        self.search_config = config.get("search", {})
        self.scraping_config = config.get("scraping", {})

        # Rotating user-agent to avoid static fingerprinting
        try:
            self.ua = UserAgent()
        except Exception:
            # Fallback if the ua database can't be fetched
            self.ua = None

        self.session = requests.Session()
        self._setup_session()

    # ------------------------------------------------------------------
    # Session setup
    # ------------------------------------------------------------------

    def _setup_session(self):
        """Configure the requests session with browser-like headers."""
        self.session.headers.update(self._build_headers())

        # Inject proxy if configured and enabled
        proxy_cfg = self.config.get("proxy", {})
        if proxy_cfg.get("enabled") and proxy_cfg.get("current"):
            proxy = proxy_cfg["current"]
            self.session.proxies = {"http": proxy, "https": proxy}
            self.logger.debug(f"Using proxy: {proxy}")

    def _build_headers(self) -> dict:
        """Return a dict of realistic browser request headers."""
        ua = self._random_ua()
        return {
            "User-Agent": ua,
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/webp,*/*;q=0.8",
            "Accept-Language": "en-US,en;q=0.5",
            "Accept-Encoding": "gzip, deflate, br",
            "DNT": "1",
            "Connection": "keep-alive",
            "Upgrade-Insecure-Requests": "1",
        }

    def _random_ua(self) -> str:
        """Return a random user-agent string."""
        try:
            if self.ua:
                return self.ua.random
        except Exception:
            pass
        # Reasonable hardcoded fallback
        return (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/120.0.0.0 Safari/537.36"
        )

    # ------------------------------------------------------------------
    # HTTP helpers
    # ------------------------------------------------------------------

    def _get(self, url: str, **kwargs) -> Optional[requests.Response]:
        """
        Perform a GET request with exponential-backoff retries.

        Returns the Response on success, or None after all retries fail.
        """
        max_retries = self.scraping_config.get("max_retries", 3)

        for attempt in range(max_retries):
            # Rotate User-Agent on each attempt
            self.session.headers["User-Agent"] = self._random_ua()

            try:
                resp = self.session.get(url, timeout=30, **kwargs)
                resp.raise_for_status()
                return resp

            except requests.exceptions.HTTPError as e:
                status = e.response.status_code if e.response else "?"
                self.logger.warning(
                    f"HTTP {status} on attempt {attempt + 1}/{max_retries}: {url}"
                )
                # 429 Too Many Requests — back off longer
                if status == 429:
                    time.sleep(60)

            except requests.exceptions.RequestException as e:
                self.logger.warning(
                    f"Request error on attempt {attempt + 1}/{max_retries}: {e}"
                )

            if attempt < max_retries - 1:
                wait = random.uniform(2 ** attempt * 2, 2 ** attempt * 5)
                self.logger.debug(f"Waiting {wait:.1f}s before retry...")
                time.sleep(wait)

        self.logger.error(f"All {max_retries} attempts failed for: {url}")
        return None

    # ------------------------------------------------------------------
    # Timing helpers
    # ------------------------------------------------------------------

    def _sleep(self, min_sec: float = 1.0, max_sec: float = 3.0):
        """Sleep for a random duration to mimic human pacing."""
        delay = random.uniform(min_sec, max_sec)
        self.logger.debug(f"Sleeping {delay:.1f}s")
        time.sleep(delay)

    # ------------------------------------------------------------------
    # Interface
    # ------------------------------------------------------------------

    @abstractmethod
    def scrape(self) -> list[dict]:
        """
        Run the scraper and return a list of business dictionaries.

        Each dict should contain at minimum:
            name, phone, email, website, address,
            rating, review_count, category, source
        """
        raise NotImplementedError
