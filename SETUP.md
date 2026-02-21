# Business Lead Scraper — Setup Guide

## Prerequisites

| Requirement | Version | Notes |
|---|---|---|
| Python | 3.11+ | `python --version` |
| Google Chrome | Latest | Must match chromedriver |
| Internet access | — | For scraping + Sheets API |

---

## Step 1 — Install Python dependencies

```bash
cd C:\Users\Owner\Desktop\automation
pip install -r requirements.txt
```

> On some systems you may need `pip3` instead of `pip`.

---

## Step 2 — Google Cloud & Service Account setup

You need a **Google Service Account** so the script can write to your spreadsheet
without requiring a browser login. Follow these steps exactly:

### 2a. Create a Google Cloud project

1. Go to [console.cloud.google.com](https://console.cloud.google.com)
2. Click the project dropdown (top-left) → **New Project**
3. Name it `lead-scraper` → **Create**

### 2b. Enable the required APIs

With your new project selected:

1. Go to **APIs & Services → Library**
2. Search for **Google Sheets API** → click it → **Enable**
3. Go back to Library → search **Google Drive API** → **Enable**

### 2c. Create a Service Account

1. Go to **APIs & Services → Credentials**
2. Click **+ Create Credentials → Service Account**
3. Fill in:
   - Name: `lead-scraper-bot`
   - ID: auto-filled
4. Click **Create and Continue** → skip optional role/user steps → **Done**

### 2d. Download the JSON key

1. Back on the **Credentials** page, click your new service account email
2. Go to the **Keys** tab → **Add Key → Create new key**
3. Choose **JSON** → **Create**
4. A file downloads — rename it to `credentials.json` and move it to:
   ```
   C:\Users\Owner\Desktop\automation\config\credentials.json
   ```

### 2e. Note your Service Account email

On the Credentials page your service account has an email like:
```
lead-scraper-bot@your-project-id.iam.gserviceaccount.com
```
Copy this — you need it in the next step.

---

## Step 3 — Create and share the Google Spreadsheet

1. Go to [sheets.google.com](https://sheets.google.com) → **Blank spreadsheet**
2. Rename it (e.g. `Business Leads`)
3. Click **Share** (top right) and add the **Service Account email** from Step 2e
   with **Editor** access → **Send**
4. Copy the **Spreadsheet ID** from the URL:
   ```
   https://docs.google.com/spreadsheets/d/THIS_IS_YOUR_ID/edit
   ```

---

## Step 4 — Configure environment variables

```bash
# In the project root
cp .env.example .env
```

Open `.env` and fill in:

```env
GOOGLE_CREDENTIALS_PATH=config/credentials.json
GOOGLE_SPREADSHEET_ID=paste_your_spreadsheet_id_here
```

---

## Step 5 — Configure your search targets

Edit `config/config.yaml` to match your business and location:

```yaml
search:
  business_types:
    - plumber
    - electrician
    - general contractor
  locations:
    - "Austin, TX"       # Change to your target city

filters:
  min_reviews_threshold: 20   # Leads with fewer than this many reviews
  max_rating: 4.0             # Leads with a rating below this
```

All filter thresholds are configurable — no code changes needed.

---

## Step 6 — Run the scraper

### Test run (no Sheets write)
```bash
python main.py --dry-run --source yellow_pages
```
Check the console output for qualified leads.

### Yellow Pages only
```bash
python main.py --source yellow_pages
```

### Google Maps only (opens a Chrome window)
```bash
python main.py --source google_maps
```

### Full run (both sources)
```bash
python main.py
```

### Verbose debug output
```bash
python main.py --log-level DEBUG --dry-run
```

Logs are saved to `logs/scraper_YYYYMMDD_HHMMSS.log` after every run.

---

## Proxy setup (optional)

If you get blocked, you can route requests through rotating proxies:

1. Create `config/proxies.txt` with one proxy per line:
   ```
   http://user:pass@host1:port
   http://user:pass@host2:port
   # Lines starting with # are comments
   ```

2. Enable proxies in `config/config.yaml`:
   ```yaml
   proxy:
     enabled: true
     proxy_file: config/proxies.txt
   ```

Proxies are tested automatically at startup; failed ones are skipped.

---

## Scheduling with Windows Task Scheduler

To run the scraper automatically every day:

1. Open **Task Scheduler** (search in Start Menu)
2. Click **Create Basic Task**
3. Set trigger: Daily at your preferred time
4. Action: **Start a program**
   - Program: `python`
   - Arguments: `C:\Users\Owner\Desktop\automation\main.py`
   - Start in: `C:\Users\Owner\Desktop\automation`
5. Finish → the task runs headlessly on schedule

---

## Troubleshooting

### `ModuleNotFoundError: No module named 'undetected_chromedriver'`
```bash
pip install undetected-chromedriver
```

### Chrome version mismatch error
`undetected-chromedriver` auto-downloads a matching ChromeDriver.
Make sure your Chrome browser is up to date:
`chrome://settings/help`

### `SpreadsheetNotFound` or `PERMISSION_DENIED`
- Double-check the spreadsheet ID in `.env`
- Confirm you shared the sheet with the **exact** Service Account email

### `Quota exceeded` from Sheets API
The free tier allows 300 requests/minute. The script batches writes, so
this should only occur if you run many concurrent instances. Wait 60s
and retry.

### Google Maps shows no results / CAPTCHAs
- Set `scraping.headless: false` (default) so Chrome looks more human
- Add proxies (see proxy setup above)
- Reduce `max_results_per_query` and increase delays

### Yellow Pages returns empty results
- Yellow Pages occasionally changes their HTML structure.
- Run with `--log-level DEBUG` to see the raw URLs being fetched.
- Check if the CSS selectors in `src/scrapers/yellow_pages.py` need updating.

---

## Project file structure

```
automation/
├── main.py                         CLI entry point
├── requirements.txt
├── .env                            Your secrets (never commit this)
├── .env.example                    Template
├── SETUP.md                        This file
├── config/
│   ├── config.yaml                 Search + filter settings
│   ├── credentials.json            Google Service Account key (your file)
│   └── proxies.txt                 Optional proxy list
├── src/
│   ├── filters.py                  Lead qualification logic
│   ├── scrapers/
│   │   ├── base_scraper.py         Shared HTTP + retry logic
│   │   ├── google_maps.py          Selenium scraper
│   │   └── yellow_pages.py         requests + BS4 scraper
│   ├── analyzers/
│   │   └── website_analyzer.py     Website quality scorer (0–100)
│   ├── integrations/
│   │   └── google_sheets.py        Sheets writer + deduplication
│   └── utils/
│       ├── rate_limiter.py         Token-bucket rate limiter
│       └── proxy_manager.py        Proxy pool manager
└── logs/                           Auto-created; one log file per run
```

---

## Future expansion ideas

| Feature | How to add |
|---|---|
| **Yelp scraper** | Add `src/scrapers/yelp.py` extending `BaseScraper` |
| **Email finder** | Call Hunter.io API after scraping; populate the `email` column |
| **Slack alerts** | Use `requests.post` to a Slack webhook when N new leads are found |
| **Google Places API** | Replace the Selenium scraper with the official Places Details API (needs billing) |
| **Email outreach** | Integrate with Mailchimp / SendGrid using qualified leads from Sheets |
| **Bing Maps / Apple Maps** | Add scrapers following the same `BaseScraper` pattern |
