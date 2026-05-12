# ScrapeGod

A Chrome extension for bulk-scraping Indian marketplaces using your logged-in browser session. Paste a list of product IDs, get a CSV. No API keys, no proxies, no cloud — everything runs locally.

---

## What it does

ScrapeGod has two modes:

**Marketplace tab** — bulk scrape supported sites by product ID. Paste hundreds of ASINs / FSNs / Style IDs / Item IDs, click Run, download a CSV. Uses your browser cookies so you get the same prices, availability, and content you'd see logged in.

**Capture tab** — point it at any website, browse around, and the extension captures the network traffic. A local Python + LLM backend (Ollama) analyzes the requests and generates a reusable scraper for that site.

---

## Supported marketplaces

| Site | ID type | Delay |
|------|---------|-------|
| Amazon.in | ASIN | 800ms |
| Flipkart | FSN | 600ms |
| Myntra | Style ID | 1000ms |
| Zepto | Product ID | 1500ms |
| Swiggy Instamart | Item ID | 1200ms |

---

## Quick start — extension only

> Most users only need this. No Python, no backend, no API keys.

**1. Load the extension**

```
chrome://extensions/ → Developer mode ON → Load unpacked
```

Select the `scrapegod-extension/` folder.

**2. Open a marketplace and sign in**

Go to amazon.in / flipkart.com / etc. and sign in to your account.

**3. Open the ScrapeGod side panel**

Click the ScrapeGod icon in your toolbar → switch to the **MARKETPLACE** tab.

**4. Pick a site, paste IDs, click Run**

```
SITE: Amazon
IDs:  B0CHX3QBCH
      B09G9FPHY6
      B0D4GKWQTQ

→ RUN ON THIS TAB
```

**5. Download the CSV**

When done, click **DOWNLOAD CSV**. The file saves to your Downloads folder as `amazon-2026-05-12.csv`.

---

## CSV columns

### Amazon
`ASIN, Status, ParseMissed, Title, Brand, Price, MRP, Rating, ReviewCount, Availability, Bullets, CountryOfOrigin, Manufacturer, Packer, Importer, ItemWeight, Dimensions, Material, Color, Pattern, BestSellersRank, DateFirstAvailable, GenericName, NetQuantity, Description, SubCategory, Image1–10, AllDetails, Error`

### Flipkart
`FSN, Status, ParseMissed, Title, Brand, Price, MRP, Currency, Rating, ReviewCount, Availability, Seller, Offers, Highlights, Description, Color, Material, Dimensions, Weight, CountryOfOrigin, Manufacturer, Packer, Importer, SKU, GTIN, Category, SubCategory, Image1–10, AllSpecs, Error`

### Myntra
`StyleID, Status, Title, Brand, Price, MRP, BaseColour, Gender, ArticleType, Category, Rating, RatingCount, Description, StyleNote, MaterialsCare, Manufacturer, CountryOfOrigin, Material, Pattern, Occasion, Fit, Image1–8, AllAttributes, Error`

### Zepto
`ProductID, Status, Title, Brand, Description, ImageCount, Image1–8, Error`

### Swiggy Instamart
`ItemID, Status, ParseMissed, Name, Brand, Price, MRP, Discount, Quantity, UnitSize, InStock, Category, SubCategory, Description, CountryOfOrigin, Manufacturer, Importer, FSSAILicence, Image1–8, Error`

---

## Status codes

| Status | Meaning |
|--------|---------|
| `ok` | All key fields extracted |
| `ok_partial` | Got most fields, missed one minor one (check `ParseMissed`) |
| `partial` | Missed 2+ key fields — use DEBUG ONE to investigate |
| `error` | HTTP failure (404, 503, AUTH, etc.) — check `Error` column |

---

## Debugging a failed ID

1. Paste just that one ID into the textarea
2. Click **DEBUG ONE**
3. The panel shows every field extracted inline

Share the output with whoever maintains the scraper — they can add the missing selector.

---

## Optional: Python backend (for the Capture tab)

The Capture tab can reverse-engineer **any** site. It requires a local Python backend with an LLM.

### Install

```bash
cd scrapegoat-extension/
chmod +x install-backend.sh
./install-backend.sh
```

This installs Python dependencies, sets up a virtual environment, and pulls the `qwen2.5-coder:3b` model via Ollama (~2 GB, one-time).

### Start

```bash
./start-backend.sh
```

Verify: `curl http://localhost:8000/api/v1/health`

### LLM options

| Provider | How to enable |
|----------|--------------|
| Ollama (local, free) | Installed by default — runs `qwen2.5-coder:3b` |
| NVIDIA NIM (cloud) | Add `NVIDIA_API_KEY=nvapi-…` to `backend/.env` |
| DashScope (cloud) | Add `DASHSCOPE_API_KEY=sk-…` to `backend/.env` |

Cloud providers are used first when configured; falls back to Ollama on rate-limit.

### Using the Capture tab

1. Backend running (`./start-backend.sh`)
2. Open any site in Chrome
3. ScrapeGod → **CAPTURE** tab → **START CAPTURE**
4. Browse around the site — search, click products, scroll
5. **STOP** → pick a mode → click Generate
6. The backend builds a scraper; click **TEST RUN** to verify, then download

---

## Troubleshooting

**Button is disabled / nothing happens on Run**
You need an open, signed-in tab on the right marketplace in the same Chrome window. Open the site, sign in, come back and click Run.

**AUTH (HTTP 401)**
Session expired. Open the marketplace, sign in again, re-run.

**BLOCKED (HTTP 503 / CAPTCHA)**
Swiggy / Amazon is throttling. Wait 5–10 minutes, then try a smaller batch (10–20 IDs). Manually click around a few products to reset your "human" fingerprint.

**Many `partial` rows**
The site served a layout the parser doesn't fully cover. Use DEBUG ONE on a failing ID and share the output.

**"Disable developer mode extensions" warning in Chrome**
Normal for any extension installed via Load unpacked. Click X to dismiss.

**Extension disappears after Chrome restart**
Either the folder was moved/deleted, or Chrome auto-disabled it after an update. Go to `chrome://extensions/` and toggle it back on.

---

## Updating

When you get a new version:

1. Replace the `scrapegod-extension/` folder with the new one
2. `chrome://extensions/` → ScrapeGod card → click **↻**

---

## Architecture

```
scrapegod-extension/          ← Chrome extension (required)
  manifest.json
  dist/
    background.js             ← Service worker: marketplace registry + capture logic
    content.js                ← Page bridge: relays postMessage → background
    popup/popup.js            ← Side panel UI
  src/popup/
    popup.html / popup.css

backend/                      ← Python backend (optional, Capture tab only)
  run.py                      ← Uvicorn entrypoint
  api/                        ← FastAPI routes
  agents/                     ← LangGraph agents (capture_analyzer, code_generator, etc.)
  data/scrapers/              ← Generated scrapers saved here
```

The extension never phones home. Traffic goes only to:
- The marketplace site (using your session cookies)
- `localhost:8000` (only for the Capture tab, only if you started the backend)

---

## Privacy & risk

- All scraping uses your own browser session — same cookies, same IP, same as manual browsing.
- Per-request delays match each site's tolerance (Amazon 800ms, Flipkart 600ms, Myntra 1s, Zepto 1.5s, Swiggy 1.2s). Don't run 10k+ ID batches in one go — split into smaller runs.
- No data is sent to any third-party server by the extension.

---

## Adding a new marketplace

**Developer path:** add a function `scrapeXxx(ids, options)` to `dist/background.js` following the Amazon/Flipkart pattern, then register it in the `MARKETPLACES` object.

**No-code path:** use the Capture tab + Python backend. Browse the target site while capturing, then let the LLM generate a scraper automatically.

---

## Support

- Parser bug → use DEBUG ONE → share the output
- HTTP failures → check you're signed in and not being throttled
- New marketplace request → open an issue
