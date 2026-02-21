"""
Business lead filter.

Determines whether a scraped business should be included as a qualified
lead based on configurable review count, rating, and website quality
thresholds loaded from config.yaml.

A business qualifies when it has BOTH:
  1. A website opportunity — no website, or an outdated/low-scoring site
  2. Low social proof    — fewer reviews than the threshold, a low rating,
                           or no rating at all

This combination targets businesses most likely to benefit from (and
be receptive to) web design / digital marketing services.
"""

import logging
from typing import Optional


class BusinessFilter:
    """Applies configurable criteria to decide if a business is a lead."""

    def __init__(self, config: dict):
        """
        Args:
            config: The 'filters' section of config.yaml, e.g.:
                min_reviews_threshold: 20
                max_reviews: null
                max_rating: 4.0
                require_outdated_website: true
                include_no_website: true
                require_phone: true
        """
        self.logger = logging.getLogger("BusinessFilter")

        self.min_reviews: int = config.get("min_reviews_threshold", 20)
        self.max_reviews: Optional[int] = config.get("max_reviews")         # None = no cap
        self.max_rating: float = config.get("max_rating", 4.0)
        self.require_outdated: bool = config.get("require_outdated_website", True)
        self.include_no_website: bool = config.get("include_no_website", True)
        self.require_phone: bool = config.get("require_phone", True)

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def should_include(self, biz: dict) -> bool:
        """
        Return True if the business qualifies as a lead.

        Args:
            biz: Business dict produced by a scraper + website analyzer.
        """
        name = biz.get("name", "Unknown")

        # --- Guard: must have a phone number ---
        if self.require_phone and not (biz.get("phone") or "").strip():
            self.logger.debug(f"  SKIP '{name}': no phone number")
            return False

        # --- Review / rating checks ---
        review_count: int = biz.get("review_count") or 0
        rating: Optional[float] = biz.get("rating")

        # Exclude very high-volume, highly-reviewed businesses
        if self.max_reviews is not None and review_count > self.max_reviews:
            self.logger.debug(
                f"  SKIP '{name}': review count {review_count} > max {self.max_reviews}"
            )
            return False

        low_reviews = review_count < self.min_reviews
        low_rating = rating is not None and rating < self.max_rating
        no_rating = rating is None

        has_weak_social_proof = low_reviews or low_rating or no_rating

        # --- Website checks ---
        flags: list[str] = biz.get("website_flags", [])
        no_website = "no_website" in flags or not (biz.get("website") or "").strip()
        is_outdated = biz.get("is_outdated", False)

        # Website opportunity: missing site or visibly outdated
        has_website_opportunity = (
            (self.include_no_website and no_website)
            or (self.require_outdated and is_outdated)
        )

        qualifies = has_website_opportunity and has_weak_social_proof

        if not qualifies:
            self.logger.debug(
                f"  SKIP '{name}': "
                f"reviews={review_count}, rating={rating}, "
                f"outdated={is_outdated}, no_website={no_website}, "
                f"flags={flags}"
            )

        return qualifies
