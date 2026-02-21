"""
Google Sheets integration using gspread + Service Account credentials.

Responsibilities:
  - Connect to a specific spreadsheet via a Service Account JSON key
  - Create the "Leads" sheet tab if it doesn't already exist
  - Write column headers on the first run
  - Append new lead rows while skipping duplicates
    (deduplication is done by phone number OR business name)
  - Return counts of (rows added, rows skipped)

Setup:
  1. Create a Google Cloud Service Account (see SETUP.md)
  2. Download the JSON key as config/credentials.json
  3. Share your Google Spreadsheet with the Service Account email
  4. Set GOOGLE_SPREADSHEET_ID in your .env file
"""

import logging
from datetime import datetime
from typing import Optional

import gspread
from google.oauth2.service_account import Credentials


# OAuth scopes required by gspread
_SCOPES = [
    "https://www.googleapis.com/auth/spreadsheets",
    "https://www.googleapis.com/auth/drive",
]

# Column headers — order must match _biz_to_row()
HEADERS = [
    "Timestamp",
    "Name",
    "Category",
    "Phone",
    "Email",
    "Website",
    "Address",
    "Rating",
    "Review Count",
    "Has SSL",
    "Mobile Friendly",
    "Has Modern Framework",
    "Copyright Year",
    "Website Score",
    "Website Flags",
    "Is Outdated",
    "Load Time (ms)",
    "Source",
]


class GoogleSheetsClient:
    """Append qualified business leads to a Google Sheet."""

    def __init__(
        self,
        credentials_path: str,
        spreadsheet_id: str,
        sheet_name: str = "Leads",
    ):
        """
        Args:
            credentials_path: Path to the Service Account JSON key file.
            spreadsheet_id:   The ID from the spreadsheet URL.
            sheet_name:       Name of the tab to write leads into.
        """
        self.logger = logging.getLogger("GoogleSheets")
        self.spreadsheet_id = spreadsheet_id
        self.sheet_name = sheet_name

        self.logger.info(
            f"Connecting to Google Sheets (spreadsheet_id={spreadsheet_id})"
        )

        creds = Credentials.from_service_account_file(
            credentials_path, scopes=_SCOPES
        )
        gc = gspread.authorize(creds)

        try:
            self.spreadsheet = gc.open_by_key(spreadsheet_id)
        except gspread.exceptions.SpreadsheetNotFound:
            raise ValueError(
                f"Spreadsheet '{spreadsheet_id}' not found. "
                "Make sure you shared it with the Service Account email."
            )

        self.sheet = self._get_or_create_sheet(sheet_name)
        self._ensure_headers()

        self.logger.info(
            f"Connected to sheet '{sheet_name}' "
            f"in '{self.spreadsheet.title}'"
        )

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def append_leads(self, businesses: list[dict]) -> tuple[int, int]:
        """
        Append new leads to the sheet, skipping duplicates.

        Deduplication key: phone number (primary) or business name (fallback).
        Both are checked against existing rows loaded fresh each run.

        Args:
            businesses: List of business dicts (already filtered).

        Returns:
            (added, skipped) counts.
        """
        existing_keys = self._get_existing_keys()
        rows_to_write: list[list] = []
        added = 0
        skipped = 0

        for biz in businesses:
            phone = (biz.get("phone") or "").strip()
            name = (biz.get("name") or "").strip()

            # Check for duplicate
            is_dup = (phone and phone in existing_keys) or (
                name and name in existing_keys
            )
            if is_dup:
                self.logger.debug(f"  Duplicate skipped: {name} / {phone}")
                skipped += 1
                continue

            rows_to_write.append(self._biz_to_row(biz))

            # Register in the local dedup set immediately so two
            # businesses with the same name in this batch don't both slip through
            if phone:
                existing_keys.add(phone)
            if name:
                existing_keys.add(name)
            added += 1

        if rows_to_write:
            self.sheet.append_rows(rows_to_write, value_input_option="RAW")
            self.logger.info(
                f"Wrote {len(rows_to_write)} rows to sheet '{self.sheet_name}'"
            )

        return added, skipped

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _get_or_create_sheet(self, name: str) -> gspread.Worksheet:
        """Return the named worksheet, creating it if it doesn't exist."""
        try:
            return self.spreadsheet.worksheet(name)
        except gspread.exceptions.WorksheetNotFound:
            self.logger.info(f"Creating new sheet tab: '{name}'")
            return self.spreadsheet.add_worksheet(
                title=name, rows=10_000, cols=len(HEADERS)
            )

    def _ensure_headers(self):
        """Write column headers into row 1 if they are missing or wrong."""
        first_row = self.sheet.row_values(1)
        if first_row != HEADERS:
            self.logger.info("Writing column headers to row 1")
            self.sheet.update("A1", [HEADERS])
            # Bold + freeze headers for readability
            try:
                self.spreadsheet.batch_update(
                    {
                        "requests": [
                            {
                                "repeatCell": {
                                    "range": {
                                        "sheetId": self.sheet.id,
                                        "startRowIndex": 0,
                                        "endRowIndex": 1,
                                    },
                                    "cell": {
                                        "userEnteredFormat": {
                                            "textFormat": {"bold": True}
                                        }
                                    },
                                    "fields": "userEnteredFormat.textFormat.bold",
                                }
                            },
                            {
                                "updateSheetProperties": {
                                    "properties": {
                                        "sheetId": self.sheet.id,
                                        "gridProperties": {"frozenRowCount": 1},
                                    },
                                    "fields": "gridProperties.frozenRowCount",
                                }
                            },
                        ]
                    }
                )
            except Exception as e:
                self.logger.debug(f"Could not apply header formatting: {e}")

    def _get_existing_keys(self) -> set[str]:
        """
        Load all existing phone numbers and business names from the sheet
        so we can check for duplicates efficiently.
        """
        try:
            records = self.sheet.get_all_records()
        except Exception as e:
            self.logger.warning(f"Could not load existing records: {e}")
            return set()

        keys: set[str] = set()
        for row in records:
            phone = str(row.get("Phone", "")).strip()
            name = str(row.get("Name", "")).strip()
            if phone:
                keys.add(phone)
            if name:
                keys.add(name)

        self.logger.debug(f"Loaded {len(keys)} existing dedup keys from sheet")
        return keys

    def _biz_to_row(self, biz: dict) -> list:
        """Convert a business dict to a list matching the HEADERS column order."""
        flags = biz.get("website_flags") or []
        if isinstance(flags, list):
            flags_str = ", ".join(flags)
        else:
            flags_str = str(flags)

        return [
            datetime.now().strftime("%Y-%m-%d %H:%M:%S"),  # Timestamp
            biz.get("name", ""),
            biz.get("category", ""),
            biz.get("phone", ""),
            biz.get("email", ""),
            biz.get("website", ""),
            biz.get("address", ""),
            biz.get("rating", ""),
            biz.get("review_count", ""),
            str(biz.get("has_ssl", "")),
            str(biz.get("is_mobile_friendly", "")),
            str(biz.get("has_modern_framework", "")),
            biz.get("copyright_year", ""),
            biz.get("website_score", ""),
            flags_str,
            str(biz.get("is_outdated", "")),
            biz.get("load_time_ms", ""),
            biz.get("source", ""),
        ]
