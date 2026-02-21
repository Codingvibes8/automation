"""
Yellow Pages scraper using Selenium + undetected-chromedriver.

Yellow Pages is protected by Cloudflare, which blocks plain HTTP requests.
We use an undetected Chrome browser to bypass the challenge, then parse the
rendered HTML with BeautifulSoup.

URL pattern:
    https://www.yellowpages.com/search
        ?search_terms=plumber
        &geo_location_terms=Austin%2C+TX
        &page=1

Each page contains business cards. We paginate up to max_pages_per_query.
"""

import re
import logging
from typing import Optional
from urllib.parse import urlencode

import undetected_chromedriver as uc
from selenium.webdriver.common.by import By
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC
from selenium.common.exceptions import TimeoutException
from bs4 import BeautifulSoup

from .base_scraper import BaseScraper


class YellowPagesScraper(BaseScraper):
    """Scrapes business listings from YellowPages.com using Selenium."""

    BASE_URL = "https://www.yellowpages.com/search"

    def __init__(self, config: dict, logger: Optional[logging.Logger] = None):
        super().__init__(config, logger)
        self.driver: Optional[uc.Chrome] = None

    # ------------------------------------------------------------------
    # Driver lifecycle
    # ------------------------------------------------------------------

    def _init_driver(self):
        """Launch undetected Chrome to bypass Cloudflare."""
        options = uc.ChromeOptions()
        options.add_argument("--no-sandbox")
        options.add_argument("--disable-dev-shm-usage")
        options.add_argument("--window-size=1920,1080")
        options.add_argument("--lang=en-US,en")

        if self.scraping_config.get("headless", False):
            options.add_argument("--headless=new")

        proxy_cfg = self.config.get("proxy", {})
        if proxy_cfg.get("enabled") and proxy_cfg.get("current"):
            options.add_argument(f"--proxy-server={proxy_cfg['current']}")

        self.driver = uc.Chrome(options=options, version_main=144)
        self.driver.implicitly_wait(5)
        self.logger.info("Yellow Pages: Chrome driver initialised")

    def _quit_driver(self):
        if self.driver:
            try:
                self.driver.quit()
            except Exception:
                pass
            self.driver = None

    # ------------------------------------------------------------------
    # Public scrape entry-point
    # ------------------------------------------------------------------

    def scrape(self) -> list[dict]:
        business_types: list[str] = self.search_config.get(
            "business_types", ["plumber"]
        )
        locations: list[str] = self.search_config.get("locations", ["Austin, TX"])
        max_pages: int = self.search_config.get("max_pages_per_query", 3)

        all_results: list[dict] = []

        self._init_driver()
        try:
            for biz_type in business_types:
                for location in locations:
                    self.logger.info(f"Yellow Pages: '{biz_type}' in '{location}'")
                    try:
                        results = self._scrape_query(biz_type, location, max_pages)
                        self.logger.info(
                            f"  -> {len(results)} results for '{biz_type}' / '{location}'"
                        )
                        all_results.extend(results)
                    except Exception as e:
                        self.logger.error(
                            f"Query failed ('{biz_type}' / '{location}'): {e}"
                        )
                    self._sleep(3, 6)
        finally:
            self._quit_driver()

        return all_results

    # ------------------------------------------------------------------
    # Query-level scraping
    # ------------------------------------------------------------------

    def _scrape_query(
        self, biz_type: str, location: str, max_pages: int
    ) -> list[dict]:
        results: list[dict] = []

        for page in range(1, max_pages + 1):
            params = {
                "search_terms": biz_type,
                "geo_location_terms": location,
                "page": page,
            }
            url = f"{self.BASE_URL}?{urlencode(params)}"
            self.logger.debug(f"  Navigating to page {page}: {url}")

            self.driver.get(url)
            self._sleep(3, 5)  # Wait for Cloudflare challenge to pass

            # Check if we're on a challenge page
            if "Just a moment" in self.driver.title:
                self.logger.warning("  Cloudflare challenge detected — waiting...")
                self._sleep(5, 8)

            try:
                # Wait for listing results to appear
                WebDriverWait(self.driver, 15).until(
                    EC.presence_of_element_located(
                        (By.CSS_SELECTOR, "div.search-results")
                    )
                )
            except TimeoutException:
                self.logger.warning(f"  Page {page} timed out or no results")
                break

            html = self.driver.page_source
            soup = BeautifulSoup(html, "lxml")

            listings = soup.select("div.result")
            if not listings:
                self.logger.info(f"  No listings on page {page} — stopping")
                break

            for listing in listings:
                biz = self._parse_listing(listing)
                if biz:
                    biz["source"] = "yellow_pages"
                    results.append(biz)

            self.logger.debug(f"  Page {page}: parsed {len(listings)} listings")
            self._sleep(2, 4)

        return results

    # ------------------------------------------------------------------
    # Listing parser (same HTML structure, now from rendered page)
    # ------------------------------------------------------------------

    def _parse_listing(self, listing) -> Optional[dict]:
        try:
            biz: dict = {}

            name_el = listing.select_one("a.business-name span")
            if not name_el:
                return None
            biz["name"] = name_el.get_text(strip=True)

            biz["rating"] = self._extract_rating(listing)

            review_el = listing.select_one("a.count")
            if review_el:
                nums = re.findall(r"\d+", review_el.get_text(strip=True))
                biz["review_count"] = int(nums[0]) if nums else 0
            else:
                biz["review_count"] = 0

            phone_el = listing.select_one("div.phones.phone.primary")
            biz["phone"] = phone_el.get_text(strip=True) if phone_el else ""

            biz["address"] = self._extract_address(listing)

            web_el = listing.select_one("a.track-visit-website")
            if web_el:
                biz["website"] = web_el.get("title", "").strip() or web_el.get("href", "").strip()
            else:
                biz["website"] = ""

            cat_els = listing.select("div.categories a")
            biz["category"] = ", ".join(c.get_text(strip=True) for c in cat_els)
            biz["email"] = ""

            return biz

        except Exception as e:
            self.logger.debug(f"  Listing parse error: {e}")
            return None

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    def _extract_rating(self, listing) -> Optional[float]:
        count_el = listing.select_one("div.ratings span.count")
        if count_el:
            try:
                return float(count_el.get_text(strip=True).strip("()"))
            except ValueError:
                pass

        star_img = listing.select_one('img[src*="stars"]')
        if star_img:
            m = re.search(r"([\d.]+)", star_img.get("alt", ""))
            if m:
                try:
                    return float(m.group(1))
                except ValueError:
                    pass

        rating_wrap = listing.select_one("div.ratings[aria-label]")
        if rating_wrap:
            m = re.search(r"([\d.]+)", rating_wrap.get("aria-label", ""))
            if m:
                try:
                    return float(m.group(1))
                except ValueError:
                    pass

        return None

    def _extract_address(self, listing) -> str:
        parts: list[str] = []
        street = listing.select_one("span.street-address")
        locality = listing.select_one("span.locality")
        if street:
            parts.append(street.get_text(strip=True))
        if locality:
            parts.append(locality.get_text(strip=True))
        return ", ".join(parts)
