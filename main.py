#!/usr/bin/env python3
"""
Business Lead Scraper — Entry Point
====================================
Scrapes construction/trade businesses from Google Maps and Yellow Pages,
analyzes their website quality, filters for weak digital presence,
and appends qualified leads to Google Sheets.

Usage:
    python main.py                            # full run (all sources)
    python main.py --source yellow_pages      # Yellow Pages only
    python main.py --source google_maps       # Google Maps only
    python main.py --dry-run                  # skip Sheets write
    python main.py --config my_config.yaml    # custom config file
    python main.py --log-level DEBUG          # verbose output
"""

import os
import sys
import csv
import logging
import argparse
from datetime import datetime

import yaml
from dotenv import load_dotenv

# Load .env before importing any module that reads env vars
load_dotenv()

from src.scrapers.yellow_pages import YellowPagesScraper
from src.analyzers.website_analyzer import WebsiteAnalyzer
from src.integrations.google_sheets import GoogleSheetsClient
from src.filters import BusinessFilter


# ===========================================================================
# Logging setup
# ===========================================================================

def setup_logging(log_level: str = "INFO") -> logging.Logger:
    os.makedirs("logs", exist_ok=True)
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    log_path = os.path.join("logs", f"scraper_{timestamp}.log")

    level = getattr(logging, log_level.upper(), logging.INFO)

    logging.basicConfig(
        level=level,
        format="%(asctime)s [%(levelname)-8s] %(name)s: %(message)s",
        handlers=[
            logging.FileHandler(log_path, encoding="utf-8"),
            logging.StreamHandler(sys.stdout),
        ],
    )

    logger = logging.getLogger("LeadScraper")
    logger.info(f"Logging to {log_path}")
    return logger


# ===========================================================================
# Config loading
# ===========================================================================

def load_config(path: str) -> dict:
    if not os.path.exists(path):
        print(f"ERROR: Config file not found: {path}")
        sys.exit(1)
    with open(path, encoding="utf-8") as fh:
        return yaml.safe_load(fh)


# ===========================================================================
# CSV fallback
# ===========================================================================

CSV_HEADERS = [
    "Timestamp", "Name", "Category", "Phone", "Email", "Website",
    "Address", "Rating", "Review Count", "Has SSL", "Mobile Friendly",
    "Has Modern Framework", "Copyright Year", "Website Score",
    "Website Flags", "Is Outdated", "Load Time (ms)", "Source",
]

def save_to_csv(leads: list[dict], logger: logging.Logger) -> str:
    """Save leads to a timestamped CSV file and return the path."""
    os.makedirs("logs", exist_ok=True)
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    path = os.path.join("logs", f"leads_{ts}.csv")

    with open(path, "w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=CSV_HEADERS, extrasaction="ignore")
        writer.writeheader()
        for lead in leads:
            flags = lead.get("website_flags") or []
            row = {
                "Timestamp":           datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                "Name":                lead.get("name", ""),
                "Category":            lead.get("category", ""),
                "Phone":               lead.get("phone", ""),
                "Email":               lead.get("email", ""),
                "Website":             lead.get("website", ""),
                "Address":             lead.get("address", ""),
                "Rating":              lead.get("rating", ""),
                "Review Count":        lead.get("review_count", ""),
                "Has SSL":             lead.get("has_ssl", ""),
                "Mobile Friendly":     lead.get("is_mobile_friendly", ""),
                "Has Modern Framework":lead.get("has_modern_framework", ""),
                "Copyright Year":      lead.get("copyright_year", ""),
                "Website Score":       lead.get("website_score", ""),
                "Website Flags":       ", ".join(flags) if isinstance(flags, list) else str(flags),
                "Is Outdated":         lead.get("is_outdated", ""),
                "Load Time (ms)":      lead.get("load_time_ms", ""),
                "Source":              lead.get("source", ""),
            }
            writer.writerow(row)

    logger.info(f"CSV backup saved: {path}")
    return path


# ===========================================================================
# CLI argument parser
# ===========================================================================

def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        description="Scrape trade/construction businesses and export leads to Google Sheets.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__,
    )
    p.add_argument("--config", default="config/config.yaml", metavar="PATH")
    p.add_argument(
        "--source",
        choices=["google_maps", "yellow_pages", "all"],
        default="all",
    )
    p.add_argument(
        "--log-level",
        default="INFO",
        choices=["DEBUG", "INFO", "WARNING", "ERROR"],
    )
    p.add_argument(
        "--dry-run",
        action="store_true",
        help="Skip writing to Google Sheets (still saves CSV)",
    )
    return p


# ===========================================================================
# Main pipeline
# ===========================================================================

def main():
    args = build_parser().parse_args()
    logger = setup_logging(args.log_level)
    config = load_config(args.config)

    logger.info("=" * 60)
    logger.info("Business Lead Scraper starting")
    logger.info(f"  Source  : {args.source}")
    logger.info(f"  Dry run : {args.dry_run}")
    logger.info(f"  Config  : {args.config}")
    logger.info("=" * 60)

    analyzer = WebsiteAnalyzer(config.get("analyzer", {}))
    biz_filter = BusinessFilter(config.get("filters", {}))

    # -----------------------------------------------------------------------
    # Google Sheets — try to connect but don't abort if it fails
    # -----------------------------------------------------------------------
    sheets_client: GoogleSheetsClient | None = None

    if not args.dry_run:
        creds_path = os.getenv("GOOGLE_CREDENTIALS_PATH", "config/credentials.json")
        spreadsheet_id = os.getenv("GOOGLE_SPREADSHEET_ID", "")

        if spreadsheet_id and os.path.exists(creds_path):
            try:
                sheets_client = GoogleSheetsClient(
                    credentials_path=creds_path,
                    spreadsheet_id=spreadsheet_id,
                    sheet_name=config.get("sheets", {}).get("sheet_name", "Leads"),
                )
                logger.info("Google Sheets connected successfully")
            except Exception as e:
                logger.warning(
                    f"Google Sheets connection failed: {e}\n"
                    "  -> Scraping will continue; leads will be saved to CSV instead.\n"
                    "  -> To fix: share your spreadsheet with "
                    "web-automation@automation-488101.iam.gserviceaccount.com (Editor)"
                )
        else:
            if not spreadsheet_id:
                logger.warning("GOOGLE_SPREADSHEET_ID not set — saving to CSV only")
            if not os.path.exists(creds_path):
                logger.warning(f"Credentials not found at {creds_path} — saving to CSV only")

    # -----------------------------------------------------------------------
    # Run scrapers
    # -----------------------------------------------------------------------
    all_businesses: list[dict] = []

    if args.source in ("google_maps", "all"):
        logger.info("--- Scraping Google Maps ---")
        try:
            from src.scrapers.google_maps import GoogleMapsScraper
            scraper = GoogleMapsScraper(config, logger)
            results = scraper.scrape()
            logger.info(f"Google Maps: {len(results)} businesses found")
            all_businesses.extend(results)
        except Exception as e:
            logger.error(f"Google Maps scraper failed: {e}", exc_info=True)

    if args.source in ("yellow_pages", "all"):
        logger.info("--- Scraping Yellow Pages ---")
        try:
            scraper = YellowPagesScraper(config, logger)
            results = scraper.scrape()
            logger.info(f"Yellow Pages: {len(results)} businesses found")
            all_businesses.extend(results)
        except Exception as e:
            logger.error(f"Yellow Pages scraper failed: {e}", exc_info=True)

    logger.info(f"Total raw businesses scraped: {len(all_businesses)}")

    # -----------------------------------------------------------------------
    # In-run deduplication
    # -----------------------------------------------------------------------
    seen: set[str] = set()
    unique_businesses: list[dict] = []
    for biz in all_businesses:
        key = (biz.get("phone") or biz.get("name") or "").strip()
        if key and key not in seen:
            seen.add(key)
            unique_businesses.append(biz)
        elif not key:
            unique_businesses.append(biz)

    logger.info(f"After in-run dedup: {len(unique_businesses)} unique businesses")

    # -----------------------------------------------------------------------
    # Website analysis + filtering
    # -----------------------------------------------------------------------
    qualified_leads: list[dict] = []

    for i, biz in enumerate(unique_businesses, 1):
        name = biz.get("name", "Unknown")
        logger.info(f"[{i}/{len(unique_businesses)}] Analyzing: {name}")

        website_url = (biz.get("website") or "").strip()

        if website_url:
            try:
                analysis = analyzer.analyze(website_url)
                biz.update(analysis)
            except Exception as e:
                logger.warning(f"  Website analysis failed for {website_url}: {e}")
                biz["website_flags"] = ["analysis_error"]
                biz["website_score"] = 0
                biz["is_outdated"] = True
        else:
            biz["website_flags"] = ["no_website"]
            biz["website_score"] = 0
            biz["is_outdated"] = True

        if biz_filter.should_include(biz):
            qualified_leads.append(biz)
            logger.info(
                f"  QUALIFIED: rating={biz.get('rating')}, "
                f"reviews={biz.get('review_count')}, "
                f"score={biz.get('website_score')}, "
                f"flags={biz.get('website_flags', [])}"
            )
        else:
            logger.debug(f"  Filtered out: {name}")

    logger.info(f"Qualified leads after filtering: {len(qualified_leads)}")

    if not qualified_leads:
        logger.info("No qualified leads found this run — nothing to write")
        logger.info("=" * 60)
        logger.info("Scraping session complete")
        logger.info("=" * 60)
        return

    # -----------------------------------------------------------------------
    # Output: dry-run console / Google Sheets / CSV fallback
    # -----------------------------------------------------------------------
    if args.dry_run:
        logger.info("[DRY RUN] Leads that would be written:")
        for lead in qualified_leads:
            logger.info(
                f"  {lead.get('name', 'N/A')} | "
                f"{lead.get('phone', 'N/A')} | "
                f"{lead.get('website', 'no website')} | "
                f"score={lead.get('website_score', '?')}"
            )
        save_to_csv(qualified_leads, logger)

    elif sheets_client:
        logger.info("Writing leads to Google Sheets…")
        added, skipped = sheets_client.append_leads(qualified_leads)
        logger.info(f"  Added   : {added} new leads")
        logger.info(f"  Skipped : {skipped} duplicates")
        # Always save CSV backup alongside Sheets write
        save_to_csv(qualified_leads, logger)

    else:
        # Sheets unavailable — save to CSV so no data is lost
        csv_path = save_to_csv(qualified_leads, logger)
        logger.warning(
            f"Leads saved to CSV only (Sheets not connected): {csv_path}\n"
            "  To write to Sheets next time:\n"
            "  1. Open your spreadsheet\n"
            "  2. Share → add web-automation@automation-488101.iam.gserviceaccount.com as Editor\n"
            "  3. Run python main.py again"
        )

    logger.info("=" * 60)
    logger.info("Scraping session complete")
    logger.info("=" * 60)


if __name__ == "__main__":
    main()
