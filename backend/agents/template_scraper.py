"""
Template-based ID-driven scraper generator.
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
Why this exists:
  Asking an LLM to write a full ~250-line scraper from scratch produces
  half-broken code (undefined NameErrors, missing scrape(), wrong CLI).

  This module flips that around: we write the scaffold ourselves
  (imports, fetch logic, retry, CLI, scrape_many, main, output writing),
  and we ask the LLM for ONE small thing — the body of `_parse(raw, target)`
  that turns a raw HTML/JSON response into a dict of product fields.

  Cookies + headers from the actual capture are baked in.

Result: scrapers that always load, always have the right contract, and
fail loudly with a useful error inside _parse() if selectors are wrong.
"""

from __future__ import annotations

import json
import logging

from core.schemas import (
    CaptureAnalysis,
    NetworkCapture,
    ScrapingStrategy,
)

logger = logging.getLogger("scrapegod.agents.template_scraper")


# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
# The static template — every {{...}} is filled in by Python, never by an LLM
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

_TEMPLATE = r'''"""
ScrapeGod Templated Scraper — {{MARKETPLACE_LABEL}}
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
Target domain: {{TARGET_DOMAIN}}
ID param:      {{ID_PARAM_NAME}}  ({{ID_REGEX}})
URL template:  {{URL_TEMPLATE}}

Usage:
  python {{FILENAME}} --target B09XYZ1234
  python {{FILENAME}} --ids B09A,B09B,B09C
  python {{FILENAME}} --input asins.csv --format csv

From another tool:
  from {{MODULE_NAME}} import scrape
  data = scrape("B09XYZ1234")
"""

from __future__ import annotations

import argparse
import csv
import json
import logging
import os
import random
import re
import sys
import time
from datetime import datetime
from typing import Any

{{FETCH_IMPORTS}}

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(message)s",
)
log = logging.getLogger("scraper")

# ━━━ Configuration ━━━
URL_TEMPLATE = {{URL_TEMPLATE_REPR}}
DEFAULT_URL  = {{DEFAULT_URL_REPR}}
ID_PARAM     = {{ID_PARAM_REPR}}
TIMEOUT_SECONDS = 30

HEADERS = {{HEADERS_DICT}}
COOKIES = {{COOKIES_DICT}}

# Proxy (set PROXY_URL env var to enable)
_PROXY_URL = os.environ.get("PROXY_URL", "")
PROXIES = {"http": _PROXY_URL, "https": _PROXY_URL} if _PROXY_URL else None


# ━━━ ID/URL helpers ━━━

def _to_url(target: str | None) -> str:
    """Accept either a bare ID or a full URL. Returns a full URL."""
    if not target:
        return DEFAULT_URL
    if isinstance(target, str) and target.startswith("http"):
        return target
    return URL_TEMPLATE.format(id=target)


def _to_id(target: str | None) -> str | None:
    """Best-effort: get the ID out of a target (URL or bare ID)."""
    if not target:
        return None
    if not target.startswith("http"):
        return target
    m = re.search({{ID_REGEX_REPR}}, target)
    return m.group(0) if m else None


# ━━━ Fetch (retry built in) ━━━

{{FETCH_BLOCK}}


# ━━━ Parser — LLM-generated body for site-specific selectors ━━━
# This is the ONLY part that the LLM is responsible for. Everything else
# in this file is static scaffolding that the harness guarantees.

def _parse(raw: str, target: str | None) -> dict[str, Any]:
    """Extract product fields from one fetched response."""
{{PARSE_BODY}}


# ━━━ Public API ━━━

def scrape(target: str | None = None) -> dict[str, Any]:
    """Scrape a single target (ID or URL). Never raises — returns _error on failure."""
    url = _to_url(target)
    item_id = _to_id(target)
    try:
        raw = _fetch(url)
    except Exception as e:
        log.warning(f"[fetch] {target}: {e}")
        return {"_error": f"fetch: {e}", "_target": target, "_url": url, ID_PARAM: item_id}
    try:
        result = _parse(raw, target) or {}
    except Exception as e:
        log.warning(f"[parse] {target}: {e}")
        return {"_error": f"parse: {e}", "_target": target, "_url": url, ID_PARAM: item_id}
    if not isinstance(result, dict):
        result = {"_value": result}
    result.setdefault("_target", target)
    result.setdefault("_url", url)
    if item_id is not None:
        result.setdefault(ID_PARAM, item_id)
    return result


def scrape_many(targets: list[str]) -> list[dict[str, Any]]:
    """Scrape each target with a small delay. Returns a list of result dicts."""
    out: list[dict[str, Any]] = []
    for i, t in enumerate(targets or []):
        log.info(f"[{i+1}/{len(targets)}] {t}")
        out.append(scrape(t))
        time.sleep(random.uniform(0.8, 1.8))
    return out


# ━━━ CLI ━━━

def _load_targets_from_file(path: str) -> list[str]:
    text = open(path, encoding="utf-8").read()
    if path.endswith(".json"):
        arr = json.loads(text)
        return [str(x) for x in (arr if isinstance(arr, list) else [arr])]
    if path.endswith(".csv"):
        out: list[str] = []
        rd = csv.DictReader(text.splitlines())
        for row in rd:
            v = (row.get(ID_PARAM) or row.get("id") or row.get("asin")
                 or row.get("fsn") or row.get("style_id"))
            if v is None and row:
                v = next(iter(row.values()))
            if v and str(v).strip():
                out.append(str(v).strip())
        return out
    return [ln.strip() for ln in text.splitlines() if ln.strip()]


def _save_outputs(data: list[dict[str, Any]], output_prefix: str, fmt: str) -> None:
    if not data:
        log.warning("No data to save")
        return
    if fmt in ("json", "both"):
        path = output_prefix + ".json"
        with open(path, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2, ensure_ascii=False, default=str)
        log.info(f"Saved {len(data)} rows → {path}")
    if fmt in ("csv", "both"):
        keys: list[str] = []
        for row in data:
            if isinstance(row, dict):
                for k in row:
                    if k not in keys:
                        keys.append(k)
        path = output_prefix + ".csv"
        with open(path, "w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=keys, extrasaction="ignore")
            w.writeheader()
            for row in data:
                if isinstance(row, dict):
                    w.writerow({k: ("" if v is None else v) for k, v in row.items()})
        log.info(f"Saved {len(data)} rows → {path}")


def main():
    p = argparse.ArgumentParser(description="Scraper for {{MARKETPLACE_LABEL}}")
    p.add_argument("--target", help="One ID or URL")
    p.add_argument("--ids", help="Comma-separated IDs/URLs")
    p.add_argument("--input", help="File of IDs (txt, csv with '" + ID_PARAM + "' column, or json)")
    p.add_argument("--output", default=None, help="Output filename prefix")
    p.add_argument("--format", choices=["json", "csv", "both"], default="both")
    args = p.parse_args()

    targets: list[str] = []
    if args.target:
        targets.append(args.target)
    if args.ids:
        targets.extend([x.strip() for x in args.ids.split(",") if x.strip()])
    if args.input:
        targets.extend(_load_targets_from_file(args.input))

    if targets:
        data = scrape_many(targets)
    else:
        single = scrape()
        data = [single] if single else []

    stem = args.output or f"{{TARGET_DOMAIN_SAFE}}_" + datetime.now().strftime("%Y%m%d_%H%M%S")
    _save_outputs(data, stem, args.format)

    ok = sum(1 for d in data if isinstance(d, dict) and not d.get("_error"))
    print(json.dumps({"count": len(data), "ok": ok, "output": stem}, default=str))


if __name__ == "__main__":
    main()
'''


# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
# Fetch-block variants (chosen by anti-detection level)
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

_FETCH_HTTPX = '''import httpx
from tenacity import retry, stop_after_attempt, wait_exponential

@retry(stop=stop_after_attempt(3), wait=wait_exponential(multiplier=1, min=2, max=10), reraise=True)
def _fetch(url: str) -> str:
    with httpx.Client(headers=HEADERS, cookies=COOKIES, follow_redirects=True,
                      timeout=TIMEOUT_SECONDS, proxy=PROXIES["http"] if PROXIES else None) as c:
        r = c.get(url)
        r.raise_for_status()
        return r.text
'''

_FETCH_CURL_CFFI = '''from curl_cffi.requests import Session as _CurlSession
from tenacity import retry, stop_after_attempt, wait_exponential

@retry(stop=stop_after_attempt(3), wait=wait_exponential(multiplier=1, min=2, max=10), reraise=True)
def _fetch(url: str) -> str:
    s = _CurlSession(impersonate="chrome", headers=HEADERS, cookies=COOKIES, timeout=TIMEOUT_SECONDS)
    if PROXIES:
        s.proxies = PROXIES
    r = s.get(url, allow_redirects=True)
    r.raise_for_status()
    return r.text
'''

_FETCH_IMPORTS_HTTPX = "import httpx\nfrom tenacity import retry, stop_after_attempt, wait_exponential"
_FETCH_IMPORTS_CURL  = "from curl_cffi.requests import Session as _CurlSession\nfrom tenacity import retry, stop_after_attempt, wait_exponential"


# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
# A safe, generic _parse() body the LLM will be asked to replace.
# Until the LLM fills it in, this fallback still extracts useful stuff
# (title, JSON-LD product schema, prices via regex) so a scraper never
# returns completely empty.
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

_DEFAULT_PARSE_BODY = '''    # Generic fallback parser — handles JSON-LD + common product attributes.
    # The LLM-generated parser overrides this in real scrapers.
    out: dict[str, Any] = {}
    try:
        from lxml import html as _lh
        tree = _lh.fromstring(raw)
        # JSON-LD product schema (the gold standard when sites expose it)
        for s in tree.xpath('//script[@type="application/ld+json"]/text()'):
            try:
                ld = json.loads(s)
            except Exception:
                continue
            blobs = ld if isinstance(ld, list) else [ld]
            for b in blobs:
                if not isinstance(b, dict):
                    continue
                if b.get("@type") in ("Product", ["Product"]):
                    out.setdefault("title", b.get("name"))
                    out.setdefault("brand", (b.get("brand") or {}).get("name") if isinstance(b.get("brand"), dict) else b.get("brand"))
                    out.setdefault("description", b.get("description"))
                    offers = b.get("offers") or {}
                    if isinstance(offers, dict):
                        out.setdefault("price", offers.get("price"))
                        out.setdefault("currency", offers.get("priceCurrency"))
                        out.setdefault("availability", offers.get("availability"))
                    out.setdefault("rating", (b.get("aggregateRating") or {}).get("ratingValue"))
                    out.setdefault("review_count", (b.get("aggregateRating") or {}).get("reviewCount"))
                    imgs = b.get("image")
                    if imgs:
                        out.setdefault("images", imgs if isinstance(imgs, list) else [imgs])
        # Page title fallback
        if not out.get("title"):
            t = tree.xpath("//title/text()")
            if t:
                out["title"] = t[0].strip()
        # Open Graph fallbacks
        og = {}
        for m in tree.xpath('//meta[starts-with(@property,"og:")]'):
            og[m.get("property")] = m.get("content")
        if og.get("og:title") and not out.get("title"): out["title"] = og["og:title"]
        if og.get("og:image") and not out.get("images"): out["images"] = [og["og:image"]]
        if og.get("og:description") and not out.get("description"): out["description"] = og["og:description"]
    except Exception as e:
        out["_parse_warning"] = str(e)
    return out
'''


# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
# Public API
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

def _safe_dict_literal(d: dict) -> str:
    """Render a dict as a Python literal that's safe to embed in source."""
    return json.dumps(d, ensure_ascii=False, indent=4) if d else "{}"


def _pick_fetch_block(anti_detection: str) -> tuple[str, str]:
    """Choose httpx vs curl_cffi based on anti-detection level."""
    if anti_detection in ("medium", "high", "extreme"):
        return _FETCH_IMPORTS_CURL, _FETCH_CURL_CFFI
    return _FETCH_IMPORTS_HTTPX, _FETCH_HTTPX


def _collect_headers(capture: NetworkCapture, analysis: CaptureAnalysis) -> dict[str, str]:
    """
    Build the headers dict from the actual captured traffic.
    Picks the data-endpoint headers if present; else the most common headers.
    """
    keep = {
        "user-agent", "accept", "accept-language", "accept-encoding",
        "referer", "origin", "authorization", "x-csrf-token",
        "x-requested-with", "x-api-key", "content-type",
    }
    # Prefer the headers attached to the analysis's data endpoints
    headers: dict[str, str] = {}
    for ep in analysis.data_endpoints:
        for h in ep.required_headers:
            if h.name.lower() in keep:
                headers[h.name] = h.value
    if not headers:
        # Fall back to the first request's important headers
        for req in capture.requests[:3]:
            for h in req.headers:
                if h.name.lower() in keep and h.name not in headers:
                    headers[h.name] = h.value
    # Always supply a UA
    headers.setdefault(
        "User-Agent",
        capture.user_agent or "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                              "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    )
    headers.setdefault("Accept-Language", "en-US,en;q=0.9")
    return headers


def _collect_cookies(capture: NetworkCapture) -> dict[str, str]:
    return {c.name: c.value for c in capture.cookies}


def render_template(
    capture: NetworkCapture,
    analysis: CaptureAnalysis,
    strategy: ScrapingStrategy,
    parse_body: str | None = None,
) -> str:
    """
    Render the full scraper file. Pass `parse_body` to inject an LLM-generated
    selectors block, or omit it to fall back to the generic JSON-LD parser.
    """
    url_template = strategy.id_url_template or analysis.id_url_template or capture.target_url
    id_param = strategy.id_param_name or analysis.id_param_name or "id"
    id_regex = strategy.id_regex or analysis.id_regex or r"[A-Za-z0-9_-]+"
    marketplace = (strategy.marketplace or analysis.marketplace or "site").lower()

    # Pick a sensible default URL — try to substitute an example ID if the template needs one
    example = "B09XYZ1234" if marketplace == "amazon" else ""
    if "{id}" in url_template and example:
        default_url = url_template.replace("{id}", example)
    else:
        default_url = capture.target_url

    fetch_imports, fetch_block = _pick_fetch_block(
        (strategy.anti_detection_level or analysis.anti_detection_level).value
        if (strategy.anti_detection_level or analysis.anti_detection_level) else "low"
    )

    headers = _collect_headers(capture, analysis)
    cookies = _collect_cookies(capture)

    safe_domain = (capture.target_domain or "scraper").replace(".", "_")

    body = parse_body or _DEFAULT_PARSE_BODY
    # Defensive: normalize indentation. We expect the caller (CodeGenerator
    # ._extract_parse_body or _DEFAULT_PARSE_BODY) to have already indented
    # the body by 4 spaces. If the first non-blank line has zero indent,
    # dedent + re-indent uniformly so we don't shift relative levels.
    import textwrap as _tw
    _stripped = body.lstrip("\n")
    if _stripped and not _stripped.startswith((" ", "\t")):
        body = _tw.indent(_tw.dedent(body).rstrip(), "    ") + "\n"

    replacements = {
        "{{MARKETPLACE_LABEL}}": marketplace.title(),
        "{{TARGET_DOMAIN}}":     capture.target_domain or "",
        "{{TARGET_DOMAIN_SAFE}}": safe_domain,
        "{{ID_PARAM_NAME}}":     id_param,
        "{{ID_REGEX}}":          id_regex,
        "{{URL_TEMPLATE}}":      url_template,
        "{{URL_TEMPLATE_REPR}}": repr(url_template),
        "{{DEFAULT_URL_REPR}}":  repr(default_url),
        "{{ID_PARAM_REPR}}":     repr(id_param),
        "{{ID_REGEX_REPR}}":     repr(id_regex),
        "{{HEADERS_DICT}}":      _safe_dict_literal(headers),
        "{{COOKIES_DICT}}":      _safe_dict_literal(cookies),
        "{{FETCH_IMPORTS}}":     fetch_imports,
        "{{FETCH_BLOCK}}":       fetch_block,
        "{{PARSE_BODY}}":        body,
        "{{FILENAME}}":          f"scraper_{safe_domain}.py",
        "{{MODULE_NAME}}":       f"scraper_{safe_domain}",
    }

    out = _TEMPLATE
    for k, v in replacements.items():
        out = out.replace(k, v)
    return out


# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
# LLM prompt for the _parse() body ONLY (small, focused, easy)
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

PARSE_FN_PROMPT = """You are writing the BODY of a single Python function called `_parse`.

The signature is fixed and PROVIDED by the caller:
    def _parse(raw: str, target: str | None) -> dict[str, Any]:
        ...your code goes here, indented 4 spaces...

`raw` is the HTTP response body string (HTML or JSON) for one product page.
`target` is the bare ID or URL the caller passed (use it as fallback when fields are missing).

You MUST:
  - Return a single dict mapping field name → value (strings, numbers, lists are OK).
  - Use try/except around every individual extraction. Never raise.
  - Use lxml.html.fromstring(raw) if HTML, or json.loads(raw) if JSON.
  - Include AT LEAST: title, price, currency, mrp/list_price (if shown), discount_pct,
    rating, review_count, availability, brand, seller, all images (list), description,
    breadcrumbs, specifications (key/value dict), and JSON-LD product fields when present.
  - Be exhaustive — when in doubt, include it.

You MUST NOT:
  - Define module-level imports (they're already present).
  - Reference variables that aren't defined (URL_TEMPLATE, HEADERS, etc. ARE defined
    at module scope and available).
  - Define a different function — only write the body of _parse.

Output ONLY the function body, starting with 4 spaces of indentation. No markdown.
No "def _parse" line. No explanations.

CAPTURE INFO:
  Domain:    {target_domain}
  Marketplace: {marketplace}
  Sample HTML/JSON (first 4000 chars):
  ----
  {sample_body}
  ----
  Fields the user wants: {fields_wanted}
"""
