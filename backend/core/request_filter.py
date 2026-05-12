"""
Deterministic request pre-filter.
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
Trims the ~200 captured requests down to the handful that could plausibly
return data the user wants — BEFORE any LLM is called.

Pure pattern matching — no LLM, no network. Fast and cheap.
Removes: analytics, ads, error reporting, static assets (js/css/img/fonts/video),
prefetch/beacons, browser internals, well-known third-party services.

Anything that looks like a JSON/HTML data endpoint on the target domain is kept.
"""

from __future__ import annotations

import re
from urllib.parse import urlparse

from core.schemas import CapturedRequest

# ━━━ Drop rules ━━━

# Host substrings that are almost always noise
_NOISE_HOST_SUBSTRINGS = (
    "google-analytics", "googletagmanager", "googleadservices",
    "doubleclick", "googlesyndication", "google.com/pagead",
    "facebook.com/tr", "facebook.net", "connect.facebook.net",
    "hotjar", "fullstory", "mouseflow", "logrocket",
    "segment.io", "segment.com",
    "mixpanel", "amplitude", "heap.io", "kissmetrics",
    "sentry.io", "bugsnag", "rollbar",
    "intercom", "drift.com", "crisp.chat", "tawk.to",
    "newrelic", "datadoghq",
    "branch.io", "appsflyer",
    "cloudflareinsights",
    "adservice", "adsystem", "adnxs", "criteo", "taboola", "outbrain",
    "scorecardresearch", "quantserve", "chartbeat",
    "snapchat.com/tr", "tiktok.com/i18n/pixel",
    "linkedin.com/li", "px.ads.linkedin",
    "youtube.com/api/stats", "youtubei.googleapis.com/youtubei/v1/log_event",
    "pinterest.com/ct", "bing.com/bat",
    "clarity.ms", "yandex.ru/metrika",
)

# File extensions to drop (mostly static assets)
_NOISE_EXTENSIONS = (
    ".js", ".mjs", ".jsx",
    ".css", ".scss",
    ".png", ".jpg", ".jpeg", ".gif", ".svg", ".webp", ".ico", ".bmp",
    ".woff", ".woff2", ".ttf", ".otf", ".eot",
    ".mp4", ".webm", ".mp3", ".m4a", ".ogg", ".wav", ".mov",
    ".pdf", ".zip",
    ".map",
)

# URL path patterns that are typically noise
_NOISE_PATH_REGEX = re.compile(
    r"(?:"
    r"/beacon|/collect/?|/track/?|/pixel|/telemetry|/metrics|/instrument"
    r"|/log_event|/log/(?:event|impression)|/heartbeat"
    r"|/csp[-_]report|/error[-_]report"
    r"|/sw\.js|/service[-_]worker"
    r"|/__webpack_hmr|/hot[-_]reload"
    r"|/_next/static|/_nuxt/static"
    r"|/favicon|/manifest\.json|/robots\.txt|/sitemap"
    r")",
    re.IGNORECASE,
)

# Content-Types that are noise (even if extension can't be inferred)
_NOISE_CONTENT_TYPE_PREFIXES = (
    "image/",
    "font/",
    "audio/",
    "video/",
    "text/css",
    "application/javascript",
    "text/javascript",
    "application/x-javascript",
)

# Strong "keep" signals — these usually carry data
_DATA_CONTENT_TYPE_PREFIXES = (
    "application/json",
    "application/graphql",
    "application/xml",
    "text/xml",
    "text/html",
    "text/plain",
    "application/x-www-form-urlencoded",
    "multipart/form-data",
    "application/ld+json",
)


def _has_noise_extension(url: str) -> bool:
    path = urlparse(url).path.lower()
    # Strip query string before checking
    return any(path.endswith(ext) for ext in _NOISE_EXTENSIONS)


def _is_noise_host(url: str) -> bool:
    netloc = urlparse(url).netloc.lower()
    full = url.lower()
    return any(needle in full or needle in netloc for needle in _NOISE_HOST_SUBSTRINGS)


def _is_noise_path(url: str) -> bool:
    path = urlparse(url).path
    return bool(_NOISE_PATH_REGEX.search(path))


def _looks_like_data(req: CapturedRequest) -> bool:
    """Strong positive signals — keep regardless of other rules."""
    if req.method.upper() in {"POST", "PUT", "PATCH"}:
        # Mutations are almost always data-relevant (login, search, etc.)
        return True
    ct = (req.content_type or "").lower()
    if any(ct.startswith(p) for p in _DATA_CONTENT_TYPE_PREFIXES):
        return True
    path = urlparse(req.url).path.lower()
    if any(token in path for token in ("/api/", "/graphql", "/v1/", "/v2/", "/v3/", "/ajax/", "/search", "/query", "/list", "/feed", "/data")):
        return True
    return False


def filter_requests(
    requests: list[CapturedRequest],
    *,
    target_domain: str | None = None,
    max_keep: int = 60,
) -> tuple[list[int], list[str]]:
    """
    Apply deterministic filtering.

    Returns:
        (kept_indices, drop_reasons_for_debug)

    kept_indices is the list of indices into the original `requests` list.
    Order is preserved. At most `max_keep` indices are returned.
    """
    kept: list[int] = []
    debug: list[str] = []

    for i, req in enumerate(requests):
        # 1. Strong data signal — keep first, regardless
        if _looks_like_data(req):
            kept.append(i)
            continue

        # 2. Drop by host (analytics, ads, tracking)
        if _is_noise_host(req.url):
            continue

        # 3. Drop by extension (.js, .css, .png, fonts...)
        if _has_noise_extension(req.url):
            continue

        # 4. Drop by content-type
        ct = (req.content_type or "").lower()
        if ct and any(ct.startswith(p) for p in _NOISE_CONTENT_TYPE_PREFIXES):
            continue

        # 5. Drop noise paths (beacons, sw, hmr, etc.)
        if _is_noise_path(req.url):
            continue

        # 6. Prefer same-domain requests when no other signal
        if target_domain:
            netloc = urlparse(req.url).netloc.lower()
            if target_domain.lower() not in netloc:
                # Third-party with no data signal — almost certainly noise
                continue

        kept.append(i)

    debug.append(f"pre-filter: {len(requests)} → {len(kept)} requests")

    # Cap. Prefer keeping POST/PUT and same-domain.
    if len(kept) > max_keep:
        def _priority(idx: int) -> tuple[int, int]:
            r = requests[idx]
            mutation = 0 if r.method.upper() in {"POST", "PUT", "PATCH"} else 1
            same_domain = 0
            if target_domain and target_domain.lower() in urlparse(r.url).netloc.lower():
                same_domain = 0
            else:
                same_domain = 1
            return (mutation, same_domain)

        kept_sorted = sorted(kept, key=_priority)[:max_keep]
        # Restore original order
        kept = sorted(kept_sorted)
        debug.append(f"pre-filter: capped at {max_keep}")

    return kept, debug
