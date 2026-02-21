"""
Google Maps scraper using Selenium + undetected-chromedriver.

Handles:
  - GDPR / cookie consent dialogs shown to EU/UK users
  - Auto-restart of Chrome if the session dies mid-run
  - Random delays + scrolling to mimic human behaviour
"""

import re
import time
import random
import logging
from typing import Optional

import undetected_chromedriver as uc
from selenium.webdriver.common.by import By
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC
from selenium.common.exceptions import (
    TimeoutException,
    NoSuchElementException,
    StaleElementReferenceException,
    InvalidSessionIdException,
    WebDriverException,
)

from .base_scraper import BaseScraper


class GoogleMapsScraper(BaseScraper):
    """Scrapes business listings from Google Maps using Selenium."""

    MAPS_SEARCH_URL = "https://www.google.com/maps/search/{query}"

    def __init__(self, config: dict, logger: Optional[logging.Logger] = None):
        super().__init__(config, logger)
        self.driver: Optional[uc.Chrome] = None

    # ------------------------------------------------------------------
    # Driver lifecycle
    # ------------------------------------------------------------------

    def _init_driver(self):
        """Launch undetected Chrome with anti-fingerprinting options."""
        options = uc.ChromeOptions()
        options.add_argument("--no-sandbox")
        options.add_argument("--disable-dev-shm-usage")
        options.add_argument("--window-size=1920,1080")
        options.add_argument("--lang=en-GB,en")          # UK locale for Maps
        options.add_argument("--disable-blink-features=AutomationControlled")

        if self.scraping_config.get("headless", False):
            options.add_argument("--headless=new")

        proxy_cfg = self.config.get("proxy", {})
        if proxy_cfg.get("enabled") and proxy_cfg.get("current"):
            options.add_argument(f"--proxy-server={proxy_cfg['current']}")

        self.driver = uc.Chrome(options=options, version_main=144)
        self.driver.implicitly_wait(5)
        self.logger.info("Chrome driver initialised")

    def _quit_driver(self):
        """Safely close the browser."""
        if self.driver:
            try:
                self.driver.quit()
            except Exception:
                pass
            self.driver = None

    def _is_session_alive(self) -> bool:
        """Return True if the Chrome session is still usable."""
        try:
            _ = self.driver.current_url
            return True
        except Exception:
            return False

    def _restart_driver(self):
        """Quit the dead session and start a fresh Chrome instance."""
        self.logger.warning("Chrome session lost — restarting browser...")
        self._quit_driver()
        self._sleep(2, 4)
        self._init_driver()

    # ------------------------------------------------------------------
    # GDPR / cookie consent handling (EU / UK)
    # ------------------------------------------------------------------

    def _dismiss_consent(self):
        """
        Click through Google's GDPR consent / cookie dialog if present.

        Google shows different consent pages depending on region:
          - consent.google.com  (full-page consent)
          - An in-page modal on maps.google.com
        Both have an "Accept all" / "Reject all" button — we accept.
        """
        try:
            # Full-page consent (redirects to consent.google.com)
            if "consent.google.com" in self.driver.current_url:
                self.logger.info("  Google consent page detected — accepting...")

                # CSS selectors (3 s each — fast fail)
                css_selectors = [
                    "button#L2AGLb",                        # legacy "Accept all"
                    'button[jsname="b3VHJd"]',              # legacy jsname
                    'button[aria-label="Accept all"]',
                    'button[aria-label="Accept All"]',
                    'form[action*="save"] button',
                    'div[role="none"] button',              # 2025 layout wrapper
                ]
                for selector in css_selectors:
                    try:
                        btn = WebDriverWait(self.driver, 3).until(
                            EC.element_to_be_clickable((By.CSS_SELECTOR, selector))
                        )
                        btn.click()
                        self._sleep(2, 3)
                        self.logger.info("  Consent dismissed (CSS)")
                        return
                    except TimeoutException:
                        continue

                # XPath fallback — find any button whose text contains "Accept"
                try:
                    btn = WebDriverWait(self.driver, 5).until(
                        EC.element_to_be_clickable(
                            (By.XPATH, "//button[contains(., 'Accept') or contains(., 'accept')]")
                        )
                    )
                    btn.click()
                    self._sleep(2, 3)
                    self.logger.info("  Consent dismissed (XPath)")
                    return
                except TimeoutException:
                    pass

                self.logger.warning("  Could not find consent button — continuing anyway")

            # In-page cookie banner (sometimes shown within Maps itself)
            try:
                banner_btn = self.driver.find_element(
                    By.CSS_SELECTOR,
                    'button[aria-label*="Accept"], button[aria-label*="accept"]',
                )
                banner_btn.click()
                self._sleep(1, 2)
                self.logger.info("  In-page cookie banner dismissed")
            except NoSuchElementException:
                pass

        except Exception as e:
            self.logger.debug(f"  Consent handling error (non-fatal): {e}")

    # ------------------------------------------------------------------
    # Public scrape entry-point
    # ------------------------------------------------------------------

    def scrape(self) -> list[dict]:
        """Iterate over every (business_type, location) pair and collect results."""
        business_types: list[str] = self.search_config.get("business_types", ["plumber"])
        locations: list[str] = self.search_config.get("locations", ["Brighton, England"])
        max_results: int = self.search_config.get("max_results_per_query", 5)

        all_results: list[dict] = []
        self._init_driver()

        try:
            for biz_type in business_types:
                for location in locations:
                    query = f"{biz_type} near {location}"
                    self.logger.info(f"Searching Google Maps: '{query}'")

                    # Restart browser if session died
                    if not self._is_session_alive():
                        self._restart_driver()

                    try:
                        results = self._scrape_query(query, max_results)
                        self.logger.info(f"  -> {len(results)} results for '{query}'")
                        all_results.extend(results)
                    except (InvalidSessionIdException, WebDriverException) as e:
                        self.logger.warning(f"  Session error on '{query}': {e}")
                        self._restart_driver()
                    except Exception as e:
                        self.logger.error(f"  Query failed ('{query}'): {e}")

                    self._sleep(4, 8)
        finally:
            self._quit_driver()

        return all_results

    # ------------------------------------------------------------------
    # Query-level scraping
    # ------------------------------------------------------------------

    def _scrape_query(self, query: str, max_results: int) -> list[dict]:
        """Navigate to the Maps search URL and collect business cards."""
        url = self.MAPS_SEARCH_URL.format(query=query.replace(" ", "+"))
        self.driver.get(url)
        self._sleep(3, 5)

        # Handle GDPR consent if redirected
        self._dismiss_consent()
        self._sleep(1, 2)

        businesses: list[dict] = []

        try:
            wait = WebDriverWait(self.driver, 20)

            sidebar = wait.until(
                EC.presence_of_element_located((By.CSS_SELECTOR, 'div[role="feed"]'))
            )

            self._scroll_results(sidebar, max_results)

            cards = self.driver.find_elements(By.CSS_SELECTOR, 'div[role="feed"] > div')
            self.logger.debug(f"  {len(cards)} cards visible")

            for i, card in enumerate(cards[:max_results]):
                try:
                    biz = self._extract_card(card)
                    if biz and biz.get("name"):
                        businesses.append(biz)
                        self.logger.debug(f"  [{i+1}] Extracted: {biz.get('name')}")
                except StaleElementReferenceException:
                    self.logger.debug(f"  [{i+1}] Stale element — skipping")
                except Exception as e:
                    self.logger.debug(f"  [{i+1}] Card error: {e}")

        except TimeoutException:
            self.logger.warning(f"  Timeout waiting for results — page: {self.driver.current_url[:80]}")

        return businesses

    # ------------------------------------------------------------------
    # Scrolling
    # ------------------------------------------------------------------

    def _scroll_results(self, sidebar, target_count: int):
        stall_count = 0
        max_stalls = 5
        prev_count = 0

        while stall_count < max_stalls:
            cards = self.driver.find_elements(By.CSS_SELECTOR, 'div[role="feed"] > div')
            current_count = len(cards)

            if current_count >= target_count:
                break

            if current_count == prev_count:
                stall_count += 1
            else:
                stall_count = 0
                prev_count = current_count

            self.driver.execute_script(
                "arguments[0].scrollTop = arguments[0].scrollHeight", sidebar
            )
            self._sleep(1.5, 2.5)

    # ------------------------------------------------------------------
    # Card extraction
    # ------------------------------------------------------------------

    def _extract_card(self, card) -> Optional[dict]:
        """Click a result card and extract all available business details."""
        try:
            self.driver.execute_script("arguments[0].scrollIntoView(true);", card)
            card.click()
        except Exception as e:
            self.logger.debug(f"  Could not click card: {e}")
            return None

        self._sleep(2, 4)

        biz: dict = {"source": "google_maps", "email": ""}

        try:
            wait = WebDriverWait(self.driver, 12)

            try:
                name_el = wait.until(
                    EC.presence_of_element_located((By.CSS_SELECTOR, "h1.DUwDvf"))
                )
                biz["name"] = name_el.text.strip()
            except TimeoutException:
                return None

            try:
                rating_el = self.driver.find_element(
                    By.CSS_SELECTOR, "div.F7nice span[aria-hidden='true']"
                )
                biz["rating"] = float(rating_el.text.strip())
            except (NoSuchElementException, ValueError):
                biz["rating"] = None

            try:
                review_el = self.driver.find_element(
                    By.CSS_SELECTOR, "div.F7nice span[aria-label]"
                )
                aria = review_el.get_attribute("aria-label") or ""
                nums = re.findall(r"[\d,]+", aria)
                biz["review_count"] = int(nums[0].replace(",", "")) if nums else 0
            except NoSuchElementException:
                biz["review_count"] = 0

            try:
                cat_el = self.driver.find_element(By.CSS_SELECTOR, "button.DkEaL")
                biz["category"] = cat_el.text.strip()
            except NoSuchElementException:
                biz["category"] = ""

            try:
                addr_btn = self.driver.find_element(
                    By.CSS_SELECTOR, 'button[data-item-id="address"]'
                )
                biz["address"] = addr_btn.find_element(
                    By.CSS_SELECTOR, ".Io6YTe"
                ).text.strip()
            except NoSuchElementException:
                biz["address"] = ""

            try:
                phone_btn = self.driver.find_element(
                    By.CSS_SELECTOR, 'button[data-item-id^="phone"]'
                )
                biz["phone"] = phone_btn.find_element(
                    By.CSS_SELECTOR, ".Io6YTe"
                ).text.strip()
            except NoSuchElementException:
                biz["phone"] = ""

            try:
                web_el = self.driver.find_element(
                    By.CSS_SELECTOR, 'a[data-item-id="authority"]'
                )
                biz["website"] = web_el.get_attribute("href") or ""
            except NoSuchElementException:
                biz["website"] = ""

        except Exception as e:
            self.logger.debug(f"  Extraction error: {e}")
            if not biz.get("name"):
                return None

        return biz
