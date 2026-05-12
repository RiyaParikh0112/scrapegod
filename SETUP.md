# ScrapeGod — Setup Guide

A Chrome extension for bulk-scraping marketplaces using your logged-in browser session.
Built for Amazon, Flipkart, Myntra, Zepto — paste a list of IDs, get a CSV.

---

## What's in the bundle

```
scrapegod-team-bundle/
├── scrapegod-extension-*.zip      ← The Chrome extension (required)
├── scrapegod-backend-*.zip        ← Optional Python backend (advanced users)
└── SETUP.md                       ← This file
```

| File | What it does | Required? |
|------|--------------|-----------|
| `scrapegod-extension-*.zip` | The Chrome extension UI + marketplace scrapers | **Yes** |
| `scrapegod-backend-*.zip`   | Python LLM backend for building scrapers for NEW sites | Only for advanced "Capture tab" use |

**Most users only need the extension.** Skip the backend section unless you want to reverse-engineer a site that isn't already supported.

---

## Part 1 — Install the extension (5 minutes)

### Prerequisites
- Google Chrome (or any Chromium-based browser: Edge, Brave, Arc)
- That's it

### Steps

**1. Unzip the extension**

Unzip `scrapegod-extension-*.zip` somewhere stable on your computer.
A good location:
- Mac/Linux: `~/scrapegod-extension/`
- Windows: `C:\Users\<you>\scrapegod-extension\`

**Don't delete this folder** — Chrome reads from it every time you reload the extension.

**2. Open Chrome's extensions page**

Type into the address bar (or copy-paste):
```
chrome://extensions/
```

**3. Enable Developer mode**

In the top-right corner of the extensions page, toggle **Developer mode** to **ON**.

You'll see three new buttons appear: `Load unpacked`, `Pack extension`, `Update`.

**4. Load the extension**

Click **Load unpacked** → in the file picker, navigate to and select the unzipped `scrapegod-extension` folder → click Open.

The ScrapeGod card appears on the page. Verify:
- ✅ Toggle is ON (blue)
- ✅ No red error banner
- ✅ Version shown: `0.1.0`

**5. Pin it to your toolbar**

- Click the puzzle-piece icon in the top-right of Chrome
- Find **ScrapeGod** in the list
- Click the pin icon next to it

You should now see the ScrapeGod logo in your toolbar.

---

## Part 2 — Using the Marketplace tab (the main feature)

This is the workflow for 95% of users. **No Python, no API keys, no setup beyond Chrome.**

### Quick walkthrough (Amazon example)

**1. Open the marketplace and sign in**

Open a new tab → go to `https://www.amazon.in/` → sign in with your account.

> **Why signed in?** The extension runs your scraper inside the same tab, using your browser cookies. Logged-in requests bypass anti-bot, get the right prices, and avoid CAPTCHAs.

**2. Open the ScrapeGod side panel**

Click the ScrapeGod icon in your toolbar. A side panel opens on the right.

**3. Switch to the MARKETPLACE tab**

At the top, click **MARKETPLACE** (next to CAPTURE).

**4. Pick the site**

From the **SITE** dropdown, choose your marketplace:
- Amazon
- Flipkart
- Myntra
- Zepto

The form auto-adjusts (e.g. asks for "ASIN" for Amazon, "FSN" for Flipkart, "Style ID" for Myntra, "Product ID" for Zepto).

**5. Add your IDs — three ways**

| Method | How |
|--------|-----|
| Paste | Type/paste IDs into the textarea — one per line, or comma-separated |
| Upload | Click the CSV file picker and select a `.csv` or `.txt` file (first column is auto-extracted) |
| Both | Upload to start, then paste extras |

The counter below shows `N IDs ready`.

**6. Click RUN ON THIS TAB**

The extension injects its scraper into your active marketplace tab. You'll see live progress:

```
▸ 25/300 ok=24 partial=0 fail=1 queued=275
▸ 50/300 ok=48 partial=1 fail=1 queued=250
...
```

**7. Download the CSV**

When done, the **DOWNLOAD CSV** button appears. Click it → CSV saves to your Downloads folder as `amazon-2026-05-11.csv` (or whichever marketplace + today's date).

The CSV has columns like:
```
ASIN, Status, ParseMissed, Title, Brand, Price, MRP, Rating, ReviewCount,
Availability, Bullets, Country, Manufacturer, Material, Color, Images, ...
```

---

## Part 3 — Status codes in your CSV

Every row has a `Status` column. Here's what each value means:

| Status | Meaning | What to do |
|--------|---------|------------|
| `ok` | Everything extracted cleanly | ✅ |
| `ok_partial` | Got most fields, missed one minor one (check `ParseMissed`) | ✅ — usually fine |
| `partial` | Missed 2+ key fields (title / price / images) | Use **DEBUG ONE** on that ID to investigate |
| `error` | HTTP failure or page not loadable (404, 503, AUTH, etc.) | Check `Error` column for the reason |

The `ParseMissed` column lists which specific fields the parser couldn't extract. Example: `parseMissed: price,mrp` means the listing didn't show a regular price (maybe it was out of stock, or has a coupon-only price).

---

## Part 4 — DEBUG ONE — finding why a specific ID failed

If you see rows with `status=partial` and want to know why:

1. Paste that one failing ID into the IDs textarea (delete the others)
2. Click the **DEBUG ONE** button (below RUN)
3. The result panel shows every field that was extracted, inline

Example output:
```
━━━ DEBUG: B0GM774FHK ━━━
status:        partial
parser missed: price,mrp,rating

Extracted fields:
  title                Apple iPhone 15 (Black, 128 GB)
  brand                Apple
  price
  mrp
  description          Get the iPhone 15 with...
  images               [8] e.g. https://m.media-amazon.com/images/I/...
```

Share this output with whoever maintains the tool — they can fix the regex for that specific product type.

---

## Part 5 — Troubleshooting

### "Button is disabled" / nothing happens when I click RUN
You need an open tab on the right marketplace, signed in, **in the same Chrome window** as the side panel. Open `amazon.in` / `flipkart.com` / etc. → sign in → come back and click RUN.

### "AUTH (HTTP 401)" or "Sign-in required"
Your session expired. Open the marketplace in a fresh tab, sign in again, then re-run.

### "HTTP 503" / "CAPTCHA" / "BLOCKED"
The marketplace is throttling you. Solutions in order of severity:
1. Wait 5–10 minutes, then try a smaller batch (10–20 IDs)
2. Manually click around a few products in the same tab — refreshes your "human" fingerprint
3. If it keeps blocking, lower concurrency (advanced — edit the source)

### Many rows come back as `partial`
The marketplace served a layout the parser doesn't fully cover yet. Use DEBUG ONE on a failing ID — paste the output and share it with whoever maintains the tool to add new fallback selectors.

### Chrome shows "Disable developer mode extensions" warning
That's a normal warning for any extension installed via "Load unpacked" (not from the Chrome Web Store). Just click the X to dismiss. It reappears every Chrome update.

### Extension disappears after restarting Chrome
Two possible causes:
1. You **moved or deleted the unzipped folder** — re-extract somewhere stable, then `Load unpacked` again
2. Chrome auto-disabled it after an update — go to `chrome://extensions/` and toggle it back on

### CSV is missing columns I expected
Different products have different attribute sets — e.g. fashion items have "Material" and "Fabric", electronics have "Item Weight" and "Dimensions". Empty columns are normal; the parser includes all possible columns so the CSV stays consistent across runs.

---

## Part 6 — Updating the extension

When you receive a new version of the bundle:

1. **Delete the old `scrapegod-extension` folder**
2. **Unzip the new** `scrapegod-extension-*.zip` to the same location
3. Go to `chrome://extensions/`
4. Find the ScrapeGod card → click the **circular reload icon** (↻)

That's it — no need to remove and re-add the extension.

---

## Part 7 — (Optional) Backend setup for the Capture tab

> **Skip this section if you only use the Marketplace tab.** The Marketplace tab works fully without any backend.

The **Capture tab** is for advanced users who want to reverse-engineer a NEW site (not Amazon/Flipkart/Myntra/Zepto). It captures network requests in the browser, sends them to a Python backend that uses an LLM to build a custom scraper.

### Requirements
- Python 3.11 or newer
- One of:
  - **Ollama** (local LLM, free, no signup) — recommended
  - An NVIDIA NIM or DashScope API key (cloud, faster, free tiers exist)

### Setup with Ollama (fully local, no accounts)

```bash
# 1. Install Ollama from https://ollama.ai/download
#    Run the installer and verify with:
ollama --version

# 2. Pull a code-generation model (one-time, ~2 GB)
ollama pull qwen2.5-coder:3b

# 3. Unzip backend + install Python dependencies
unzip scrapegod-backend-*.zip
cd backend
python3 -m venv venv

# Mac/Linux:
source venv/bin/activate
# Windows:
venv\Scripts\activate

pip install -r requirements.txt

# 4. Copy the example .env (no API keys → uses Ollama only)
cp .env.example .env       # Mac/Linux
copy .env.example .env     # Windows

# 5. Start the server
python run.py
```

Server listens on `http://localhost:8000`. Verify with:
```bash
curl http://localhost:8000/api/v1/health
```

You should see `{"status":"ok",...,"providers":{"ollama":{"connected":true,...}}}`.

### Optional: cloud LLMs for higher quality
If you have a free NVIDIA NIM or DashScope API key, edit `.env`:

```ini
NVIDIA_API_KEY=nvapi-…
DASHSCOPE_API_KEY=sk-…
```

The backend will try cloud first, fall back to Ollama on rate-limit or failure.

Get free keys:
- NVIDIA NIM: <https://build.nvidia.com/>
- DashScope: <https://dashscope.aliyun.com/>

### Using the Capture tab

1. Backend must be running (`python run.py`)
2. Open a new site in Chrome
3. ScrapeGod → **CAPTURE** tab
4. Click **START CAPTURE** → browse around (reload the page, search, click products)
5. Click **STOP**
6. Pick a mode (e.g. BUILD SCRAPER) → click the button
7. The backend analyzes the captured XHR/fetch calls and generates a scraper
8. The scraper appears in the result panel — click TEST RUN to verify, then download

---

## Part 8 — Security & privacy

- **Everything runs locally.** The extension talks to:
  - The marketplace site (Amazon/Flipkart/etc.) — using YOUR cookies, as if you were browsing
  - `localhost:8000` — only for the Capture tab, only if you've started the backend
- **No data is sent to any third-party server** by the extension itself.
- The extension reads:
  - The active tab's URL (to verify you're on the right marketplace)
  - Your cookies for the marketplace (to inject sessions into the scraper)
  - Nothing else
- **Don't share `.env` files with API keys.** Each user should generate their own.

---

## FAQ

**Q: Will this get my account banned?**
A: Same risk as if you were browsing manually. The extension uses YOUR session and respects per-request delays (Amazon 800ms, Flipkart 600ms, Myntra 1000ms, Zepto 1500ms). Don't run massive batches (10k+ IDs) in one go — split them up.

**Q: Can I run multiple marketplaces at once?**
A: Each marketplace needs its own browser tab. You can have Amazon scraping in one window and Flipkart in another — they run independently.

**Q: Does it work on the Chrome mobile app?**
A: No. Chrome on mobile doesn't support extensions.

**Q: Can I customize what fields are extracted?**
A: Yes — edit `extension/src/scrapers/<site>.ts`, rebuild with `npm run build`. The parsing logic lives there.

**Q: How do I add a new site?**
A: Two paths:
- Write a `.ts` file in `extension/src/scrapers/` following the Myntra/Amazon pattern, register it in `background.ts` (developer flow)
- OR use the Capture tab + Python backend to reverse-engineer it automatically (advanced)

**Q: Where are the generated CSVs saved?**
A: Wherever Chrome saves your downloads (usually `~/Downloads/` on Mac/Linux, `C:\Users\<you>\Downloads\` on Windows). The filename is `<marketplace>-YYYY-MM-DD.csv`.

---

## Support

- **Found a parser bug?** Use DEBUG ONE → send the output to whoever owns this tool.
- **HTTP failures?** Check that you're logged into the marketplace and that requests aren't being blocked.
- **Need a new marketplace?** Open a request with whoever maintains this.

---

*Bundle generated automatically by `make-team-bundle.sh`. Last updated when you ran it.*
