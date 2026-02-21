"""
Website quality / modernity analyzer.

Fetches a business website, parses the HTML, and produces a
numeric score (0–100) indicating how modern and professional the
site appears. A score below the configured threshold (default 60)
is flagged as "outdated".

Score deductions:
  -20  No HTTPS
  -25  No <meta name="viewport"> (not mobile-friendly)
  -15  No recognisable modern CSS/JS framework
  -15  More than 5 <table> elements (suggests table-based layout)
  -10  Copyright year older than 2020
  -10  Old doctype (XHTML / HTML 4)
  -20  Flash / SWF content
  -10  Page load time > 5 seconds
   -5  Each type of obsolete HTML tag found (font, marquee, etc.)
  -80  Page failed to load
 -100  Business has no website at all

All checks are logged at DEBUG level for easy troubleshooting.
"""

import re
import time
import logging
from typing import Optional

import requests
from bs4 import BeautifulSoup
from fake_useragent import UserAgent


class WebsiteAnalyzer:
    """Analyzes a website URL and returns quality metrics."""

    # Modern CSS frameworks commonly found in resource URLs or inline styles
    MODERN_CSS_FRAMEWORKS = [
        "bootstrap", "tailwind", "foundation", "bulma",
        "materialize", "semantic-ui", "uikit",
    ]

    # Modern JS frameworks / build tools
    MODERN_JS_FRAMEWORKS = [
        "react", "vue", "angular", "svelte", "next",
        "nuxt", "gatsby", "webpack", "vite",
    ]

    # HTML tags that haven't been best-practice since the early 2000s
    OBSOLETE_TAGS = [
        "font", "center", "marquee", "blink",
        "frame", "frameset", "applet", "basefont",
    ]

    # Score penalty per flag
    PENALTIES: dict[str, int] = {
        "no_ssl":              20,
        "no_viewport":         25,
        "no_modern_framework": 15,
        "table_layout":        15,
        "old_copyright":       10,
        "old_doctype":         10,
        "flash_content":       20,
        "slow_load":           10,
        "fetch_failed":        80,
        "no_website":         100,
        "old_tag":              5,   # per obsolete tag type found
    }

    def __init__(self, config: dict = None):
        """
        Args:
            config: The 'analyzer' section of config.yaml.
        """
        self.config = config or {}
        self.logger = logging.getLogger("WebsiteAnalyzer")
        self.timeout: int = self.config.get("timeout", 15)
        self.outdated_threshold: int = self.config.get("outdated_threshold", 60)

        try:
            self._ua = UserAgent()
        except Exception:
            self._ua = None

        self._session = requests.Session()

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def analyze(self, url: str) -> dict:
        """
        Analyze a website and return a dict of quality metrics.

        Args:
            url: The website URL to analyze.

        Returns:
            Dict with keys:
              website_score        int  0–100
              website_flags        list[str]
              is_outdated          bool
              has_ssl              bool
              is_mobile_friendly   bool
              has_modern_framework bool
              copyright_year       Optional[int]
              load_time_ms         Optional[int]
        """
        if not url or not url.strip():
            return self._no_website_result()

        url = self._normalize_url(url.strip())

        result: dict = {
            "has_ssl":              url.startswith("https://"),
            "is_mobile_friendly":   False,
            "has_modern_framework": False,
            "copyright_year":       None,
            "load_time_ms":         None,
            "website_flags":        [],
            "website_score":        100,
            "is_outdated":          False,
        }

        if not result["has_ssl"]:
            result["website_flags"].append("no_ssl")

        # Fetch page
        html, load_ms = self._fetch(url)
        result["load_time_ms"] = load_ms

        if html is None:
            result["website_flags"].append("fetch_failed")
            result["website_score"] = max(0, 100 - self.PENALTIES["fetch_failed"])
            result["is_outdated"] = True
            return result

        if load_ms and load_ms > 5000:
            result["website_flags"].append("slow_load")

        # Parse HTML
        soup = BeautifulSoup(html, "lxml")
        html_lower = html.lower()

        # Mobile-friendly: viewport meta tag
        viewport = soup.find("meta", attrs={"name": re.compile(r"^viewport$", re.I)})
        if viewport:
            result["is_mobile_friendly"] = True
        else:
            result["website_flags"].append("no_viewport")

        # Modern frameworks
        if self._has_modern_framework(soup, html_lower):
            result["has_modern_framework"] = True
        else:
            result["website_flags"].append("no_modern_framework")

        # Table-heavy layout (old-school table layout)
        if len(soup.find_all("table")) > 5:
            result["website_flags"].append("table_layout")

        # Obsolete HTML tags
        for tag in self.OBSOLETE_TAGS:
            if len(soup.find_all(tag)) > 2:
                result["website_flags"].append(f"old_tag:{tag}")

        # Old / non-HTML5 doctype
        raw_start = html[:200].lower()
        if "xhtml" in raw_start or "html 4" in raw_start or "html4" in raw_start:
            result["website_flags"].append("old_doctype")

        # Flash / Shockwave content
        if "swf" in html_lower or "application/x-shockwave-flash" in html_lower:
            result["website_flags"].append("flash_content")

        # Copyright year
        year = self._extract_copyright_year(html)
        result["copyright_year"] = year
        if year and year < 2020:
            result["website_flags"].append(f"old_copyright:{year}")

        # Calculate final score
        result["website_score"] = self._calculate_score(result["website_flags"])
        result["is_outdated"] = result["website_score"] < self.outdated_threshold

        self.logger.debug(
            f"  Analyzed {url} — score={result['website_score']}, "
            f"flags={result['website_flags']}"
        )
        return result

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    def _no_website_result(self) -> dict:
        """Return a result dict for a business with no website."""
        return {
            "has_ssl":              False,
            "is_mobile_friendly":   False,
            "has_modern_framework": False,
            "copyright_year":       None,
            "load_time_ms":         None,
            "website_flags":        ["no_website"],
            "website_score":        0,
            "is_outdated":          True,
        }

    def _normalize_url(self, url: str) -> str:
        """Prepend https:// if the URL has no scheme."""
        if not url.startswith(("http://", "https://")):
            return "https://" + url
        return url

    def _fetch(self, url: str) -> tuple[Optional[str], Optional[int]]:
        """
        Fetch a URL and return (html_text, load_time_ms).
        Returns (None, None) on failure.
        """
        headers = {"User-Agent": self._random_ua()}
        try:
            start = time.monotonic()
            resp = self._session.get(
                url,
                headers=headers,
                timeout=self.timeout,
                allow_redirects=True,
            )
            elapsed_ms = int((time.monotonic() - start) * 1000)
            return resp.text, elapsed_ms
        except Exception as e:
            self.logger.debug(f"  Fetch failed for {url}: {e}")
            return None, None

    def _has_modern_framework(self, soup: BeautifulSoup, html_lower: str) -> bool:
        """
        Check whether the page references a modern CSS or JS framework.

        Looks in:
          - <script src="...">
          - <link href="...">
          - Inline HTML (some frameworks are detected via class names, etc.)
        """
        script_srcs = [
            (s.get("src") or "").lower() for s in soup.find_all("script")
        ]
        link_hrefs = [
            (l.get("href") or "").lower() for l in soup.find_all("link")
        ]
        resource_text = " ".join(script_srcs + link_hrefs)

        frameworks = self.MODERN_CSS_FRAMEWORKS + self.MODERN_JS_FRAMEWORKS
        for fw in frameworks:
            if fw in resource_text or fw in html_lower:
                return True
        return False

    def _extract_copyright_year(self, html: str) -> Optional[int]:
        """
        Find the most recent copyright year in the page HTML.

        Matches patterns like: © 2018, Copyright 2019, &copy; 2022-2023
        """
        pattern = re.compile(
            r"(?:©|&copy;|copyright)\s*(?:\d{4}\s*[-–]\s*)?(\d{4})", re.I
        )
        matches = pattern.findall(html)
        if not matches:
            return None
        years = [int(y) for y in matches if 1990 <= int(y) <= 2100]
        return max(years) if years else None

    def _calculate_score(self, flags: list[str]) -> int:
        """
        Subtract penalty points for each flag and clamp to [0, 100].
        """
        score = 100
        for flag in flags:
            if flag.startswith("old_tag:"):
                score -= self.PENALTIES["old_tag"]
            elif flag.startswith("old_copyright:"):
                score -= self.PENALTIES["old_copyright"]
            elif flag in self.PENALTIES:
                score -= self.PENALTIES[flag]
        return max(0, score)

    def _random_ua(self) -> str:
        try:
            if self._ua:
                return self._ua.random
        except Exception:
            pass
        return (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/120.0.0.0 Safari/537.36"
        )
