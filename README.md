# MMC (Malaysian Medical Council) Doctor Scraper

This project is a Python web scraper for extracting **registered doctor information** from the Malaysian Medical Council (MMC) website:

> [https://merits.mmc.gov.my/search](https://merits.mmc.gov.my/search)

The scraper is designed for **large-scale data extraction** using **concurrent processing**, while supporting a safe test mode and configurable crawling speed.

## What This Scraper Does

It collects:

* Doctor full name
* Qualification and graduation institution
* Provisional registration number and date
* Full registration number and date
* Place(s) of practice with APC details

Output formats:

* **JSON** 
* **CSV** 

## High-Level Data Flow (Concurrent Processing)

```
main()
  ↓
scrape_all_doctors()
  ↓
PHASE 1 (concurrent)
_get_all_doctor_links_fast()
  └─ ThreadPoolExecutor
      └─ fetch_and_extract(page_url)
          → [doctor_detail_urls]
  ↓
[ALL doctor_detail_urls]
  ↓
PHASE 2 (concurrent, batched)
_parse_doctors_concurrent(batch_links)
  └─ ThreadPoolExecutor
      └─ _parse_single_doctor_with_delay(doctor_url)
          └─ parse_doctor_details(doctor_url)
              → {doctor_data}
  ↓
[doctor_data dictionaries]
  ↓
_save_to_csv() / JSON
```

## Execution Modes

### Test Mode (scrape first 3 doctors)

Use this to verify scraping logic and output format.

```bash
python mmc_scraper.py --test
```

### Full Scrape (default settings)

```bash
python mmc_scraper.py
```

* Workers: `10`
* Delay: `0.5s`

### Full Scrape (safer: fewer workers, slower)

Recommended to reduce IP blocking risk.

```bash
python mmc_scraper.py --workers 5 --delay 1.0
```

### Full Scrape (faster, higher risk)

Uses higher concurrency. **May trigger rate limiting or IP blocking.**

```bash
python mmc_scraper.py --fast
```

* Workers: `20`
* Delay: `0.5s`

## Notes & Warnings

* This scraper makes **many concurrent requests** to a government website.
* Always test with `--test` before running a full scrape.
* Use slower settings (`--workers 5 --delay 1.0`) for long-running or production jobs.
* Website structure changes may require selector updates.

## Output

Files are saved to the configured MMC directory:

* `mmc_doctors.json`
* `mmc_doctors.csv`

Nested fields such as `place_of_practice` are serialized as JSON strings in CSV.

## Requirements

* Python 3.8+
* requests
* beautifulsoup4
* pandas

## Disclaimer

This project is a rough script with successful test output. Further validation and tuning may be required before proceeding to a full scrape, which can take many hours to complete in order to obtain the latest data.