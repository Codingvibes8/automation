# Business Lead Scraper

Automatically scrapes trade and construction businesses from **Google Maps** and **Yellow Pages**, analyzes their website quality, filters for weak digital presence, and exports qualified leads to **Google Sheets** (with CSV backup).

---

## How It Works

1. **Scrape** — Searches Google Maps and Yellow Pages for businesses by type and location (e.g. "plumber" in "Austin, TX").
2. **Analyze** — Visits each business website and scores it 0–100 based on SSL, mobile-friendliness, modern frameworks, copyright year, and load time.
3. **Filter** — Keeps only businesses that match your lead criteria (low review count, low rating, outdated or missing website).
4. **Export** — Appends qualified leads to a Google Sheet and saves a local CSV backup in `logs/`.

---

## Quick Start

### Prerequisites

| Requirement | Notes |
|---|---|
| Python 3.11+ | `python --version` |
| Google Chrome 144+ | Must be installed |
| Internet access | For scraping + Sheets API |

### 1. Install dependencies

```bash
python -m pip install -r requirements.txt
```

### 2. Configure environment

Create a `.env` file in the project root:

```env
GOOGLE_CREDENTIALS_PATH=config/credentials.json
GOOGLE_SPREADSHEET_ID=your_spreadsheet_id_here
```

> See [SETUP.md](SETUP.md) for full Google Cloud / Service Account setup instructions.

### 3. Configure search targets

Edit `config/config.yaml`:

```yaml
search:
  business_types:
    - plumber
    - electrician
    - general contractor
  locations:
    - "Austin, TX"
```

### 4. Run

```bash
# Full run (Google Maps + Yellow Pages → Google Sheets)
python main.py

# Dry run — no Sheets write, results printed + saved to CSV
python main.py --dry-run

# Single source
python main.py --source google_maps
python main.py --source yellow_pages

# Verbose output
python main.py --log-level DEBUG
```

---

## CLI Options

| Flag | Default | Description |
|---|---|---|
| `--source` | `all` | `all`, `google_maps`, or `yellow_pages` |
| `--dry-run` | off | Skip writing to Sheets; still saves CSV |
| `--config` | `config/config.yaml` | Path to a custom config file |
| `--log-level` | `INFO` | `DEBUG`, `INFO`, `WARNING`, `ERROR` |

---

## Lead Qualification Filters

Configured in `config/config.yaml` under `filters:` — no code changes needed.

| Setting | Default | Description |
|---|---|---|
| `min_reviews_threshold` | 20 | Flag businesses with fewer reviews than this |
| `max_reviews` | null | Skip businesses above this review count |
| `max_rating` | 4.0 | Flag businesses rated below this |
| `include_no_website` | true | Include businesses with no website |
| `require_outdated_website` | true | Only include outdated/low-scoring sites |
| `require_phone` | true | Skip businesses with no phone number |
| `website_score_threshold` | 60 | Score below this = "outdated" (0–100) |

---

## Google Sheets Output

Each qualified lead is appended as a row with these columns:

`Timestamp` · `Name` · `Category` · `Phone` · `Email` · `Website` · `Address` · `Rating` · `Review Count` · `Has SSL` · `Mobile Friendly` · `Has Modern Framework` · `Copyright Year` · `Website Score` · `Website Flags` · `Is Outdated` · `Load Time (ms)` · `Source`

Duplicate leads (matched by phone number) are skipped automatically.

---

## Project Structure

```
automation/
├── main.py                     Entry point + pipeline orchestration
├── requirements.txt
├── .env                        Secrets (never commit)
├── .env.example                Template
├── README.md
├── SETUP.md                    Full setup walkthrough
├── config/
│   ├── config.yaml             Search, filter, and scraper settings
│   ├── credentials.json        Google Service Account key
│   └── proxies.txt             Optional proxy list
├── src/
│   ├── filters.py              Lead qualification logic
│   ├── scrapers/
│   │   ├── base_scraper.py     Shared HTTP + retry logic
│   │   ├── google_maps.py      Selenium-based scraper
│   │   └── yellow_pages.py     requests + BeautifulSoup scraper
│   ├── analyzers/
│   │   └── website_analyzer.py Website quality scorer (0–100)
│   ├── integrations/
│   │   └── google_sheets.py    Sheets writer + deduplication
│   └── utils/
│       ├── rate_limiter.py     Token-bucket rate limiter
│       └── proxy_manager.py    Proxy pool manager
└── logs/                       Auto-created; one log + CSV per run
```

---

## Google Sheets Setup (Summary)

1. Create a Google Cloud project and enable **Google Sheets API** and **Google Drive API**
2. Create a **Service Account** and download its JSON key as `config/credentials.json`
3. Share your spreadsheet with the service account email as **Editor**
4. Set `GOOGLE_SPREADSHEET_ID` in your `.env`

Full step-by-step instructions: [SETUP.md](SETUP.md)

---

## Proxy Support (Optional)

To rotate proxies and avoid IP blocks:

1. Add proxies to `config/proxies.txt` (one per line: `http://user:pass@host:port`)
2. Enable in `config/config.yaml`:
   ```yaml
   proxy:
     enabled: true
     proxy_file: config/proxies.txt
   ```

Failed proxies are automatically skipped at startup.

---

## Scheduling (Windows)

To run automatically on a schedule, use **Windows Task Scheduler**:

- Program: `python`
- Arguments: `C:\Users\Owner\Desktop\automation\main.py`
- Start in: `C:\Users\Owner\Desktop\automation`

---

## Troubleshooting

| Error | Fix |
|---|---|
| `ModuleNotFoundError` | Run `python -m pip install -r requirements.txt` |
| Chrome version mismatch | Update Chrome: `chrome://settings/help` |
| `SpreadsheetNotFound` / `PERMISSION_DENIED` | Check spreadsheet ID in `.env` and confirm sheet is shared with the service account |
| Google Maps shows no results | Set `scraping.headless: false` in config; add proxies |
| Yellow Pages returns empty results | Run with `--log-level DEBUG`; CSS selectors may need updating in `src/scrapers/yellow_pages.py` |

---

## Extending the Scraper

| Addition | How |
|---|---|
| New source (e.g. Yelp) | Add `src/scrapers/yelp.py` extending `BaseScraper` |
| Email finder | Call Hunter.io API after scraping and populate the `email` column |
| Slack alerts | POST to a Slack webhook when N new leads are found |
| Google Places API | Replace the Selenium scraper with the official Places Details API |
| Email outreach | Integrate Mailchimp / SendGrid using leads from Sheets |
