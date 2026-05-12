"""
ID-pattern detector.
━━━━━━━━━━━━━━━━━━━━
Looks at the captured URLs and figures out whether the site is "per-ID"
(every product/page has a stable identifier embedded in the URL).

If so, returns a `url_template` like "https://www.amazon.in/dp/{id}" plus
the `id_param_name` (e.g. "asin"). This is what the generated scraper uses
to expose `scrape(target)` — `target` is either the bare ID or a full URL.

Pure pattern matching, no LLM. Cheap, deterministic, easy to extend.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Iterable
from urllib.parse import urlparse


@dataclass
class IdPattern:
    """A detected per-ID URL structure for a marketplace/site."""
    id_param_name: str        # 'asin', 'fsn', 'style_id', 'item_id', ...
    id_regex: str             # how to validate an incoming ID
    url_template: str         # 'https://www.amazon.in/dp/{id}' (or {id_param_name})
    marketplace: str          # 'amazon' | 'flipkart' | 'myntra' | 'ajio' | 'generic'
    example: str | None = None

    def to_dict(self) -> dict:
        return {
            "id_param_name": self.id_param_name,
            "id_regex": self.id_regex,
            "url_template": self.url_template,
            "marketplace": self.marketplace,
            "example": self.example,
        }


# ━━━ Known marketplace patterns ━━━
# Order matters — first match wins.

_KNOWN_PATTERNS: list[tuple[re.Pattern, IdPattern]] = [
    # Amazon ASIN: /dp/B09XYZ1234 or /gp/product/B09XYZ1234
    (
        re.compile(r"amazon\.[a-z.]+/(?:[^/]+/)?(?:dp|gp/product)/([A-Z0-9]{10})", re.IGNORECASE),
        IdPattern(
            id_param_name="asin",
            id_regex=r"[A-Z0-9]{10}",
            url_template="https://www.amazon.in/dp/{id}",
            marketplace="amazon",
            example="B09XYZ1234",
        ),
    ),
    # Flipkart FSN — typically '?pid=ITME...' on /p/itm... pages
    (
        re.compile(r"flipkart\.com/[^?]+\?[^#]*\bpid=([A-Z0-9]{10,20})", re.IGNORECASE),
        IdPattern(
            id_param_name="pid",
            id_regex=r"[A-Z0-9]{10,20}",
            url_template="https://www.flipkart.com/p/itm?pid={id}",
            marketplace="flipkart",
            example="MOBGTWCTUWE3KVRD",
        ),
    ),
    # Flipkart product slug fallback: /p/itm + alnum slug
    (
        re.compile(r"flipkart\.com/[^/]+/p/(itm[a-z0-9]+)", re.IGNORECASE),
        IdPattern(
            id_param_name="fsn_slug",
            id_regex=r"itm[a-z0-9]{10,30}",
            url_template="https://www.flipkart.com/p/{id}",
            marketplace="flipkart",
            example="itm1234567890abcd",
        ),
    ),
    # Myntra style id: /{numeric_id}/buy
    (
        re.compile(r"myntra\.com/[^/]+/[^/]+/[^/]+/(\d{5,12})/buy", re.IGNORECASE),
        IdPattern(
            id_param_name="style_id",
            id_regex=r"\d{5,12}",
            url_template="https://www.myntra.com/{id}/buy",
            marketplace="myntra",
            example="12345678",
        ),
    ),
    # Myntra simpler: /{numeric_id} as last path segment
    (
        re.compile(r"myntra\.com/.+/(\d{6,12})(?:/|$)", re.IGNORECASE),
        IdPattern(
            id_param_name="style_id",
            id_regex=r"\d{6,12}",
            url_template="https://www.myntra.com/{id}/buy",
            marketplace="myntra",
            example="12345678",
        ),
    ),
    # AJIO: /p/{alnum_id}
    (
        re.compile(r"ajio\.com/p/(\d{5,12})", re.IGNORECASE),
        IdPattern(
            id_param_name="product_id",
            id_regex=r"\d{5,12}",
            url_template="https://www.ajio.com/p/{id}",
            marketplace="ajio",
            example="441234567",
        ),
    ),
    # Meesho: /product-name/p/{id}
    (
        re.compile(r"meesho\.com/[^/]+/p/([a-z0-9]{5,15})", re.IGNORECASE),
        IdPattern(
            id_param_name="product_id",
            id_regex=r"[a-z0-9]{5,15}",
            url_template="https://www.meesho.com/p/{id}",
            marketplace="meesho",
            example="abc123def",
        ),
    ),
    # eBay item id
    (
        re.compile(r"ebay\.[a-z.]+/itm/(?:[^/?]+/)?(\d{10,15})", re.IGNORECASE),
        IdPattern(
            id_param_name="item_id",
            id_regex=r"\d{10,15}",
            url_template="https://www.ebay.com/itm/{id}",
            marketplace="ebay",
            example="123456789012",
        ),
    ),
]


# ━━━ Generic detector — for sites we don't know ━━━

# Heuristic: if many URLs share a path template but differ in ONE segment
# that looks like an ID (alnum, 5-20 chars, not a slug-with-dashes), treat
# that segment as the ID.
_LOOKS_LIKE_ID = re.compile(r"^[A-Za-z0-9_-]{5,40}$")
_SLUGGY = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+){2,}$")  # excludes "my-product-name-here"


def _generic_detect(urls: Iterable[str]) -> IdPattern | None:
    """
    Try to infer a per-ID URL template from a bunch of URLs to the same host.
    We look for a path segment that:
      - varies between URLs that otherwise share the same template
      - looks like an ID (alnum, no extra dashes)
    """
    path_groups: dict[tuple[str, int, int], set[str]] = {}
    # group_key = (host, path_segment_count, varying_segment_index)

    parsed = [urlparse(u) for u in urls if u]
    parsed = [p for p in parsed if p.netloc and p.path]
    if len(parsed) < 3:
        return None

    # Bucket by (host, segment_count)
    by_shape: dict[tuple[str, int], list[list[str]]] = {}
    for p in parsed:
        segs = [s for s in p.path.split("/") if s]
        by_shape.setdefault((p.netloc, len(segs)), []).append(segs)

    for (host, seg_count), shapes in by_shape.items():
        if len(shapes) < 3 or seg_count == 0:
            continue
        for idx in range(seg_count):
            values_at_idx = {s[idx] for s in shapes}
            if len(values_at_idx) < 3:
                continue
            # all others must match
            others_match = all(
                len({s[j] for s in shapes}) <= 1
                for j in range(seg_count) if j != idx
            )
            if not others_match:
                continue
            # values must look like IDs
            id_like = [
                v for v in values_at_idx
                if _LOOKS_LIKE_ID.match(v) and not _SLUGGY.match(v)
            ]
            if len(id_like) < 3:
                continue
            # Build template
            template_segs = shapes[0].copy()
            template_segs[idx] = "{id}"
            template = f"https://{host}/" + "/".join(template_segs)
            return IdPattern(
                id_param_name="product_id",
                id_regex=r"[A-Za-z0-9_-]+",
                url_template=template,
                marketplace="generic",
                example=next(iter(id_like)),
            )
    return None


# ━━━ Public API ━━━

def detect(urls: Iterable[str]) -> IdPattern | None:
    """
    Inspect a batch of URLs and return the best-fit IdPattern, or None.
    """
    url_list = [u for u in urls if u]
    # 1. Try known marketplace patterns
    for regex, pattern in _KNOWN_PATTERNS:
        for u in url_list:
            if regex.search(u):
                return pattern
    # 2. Generic structural detection
    return _generic_detect(url_list)


def extract_id(url: str, pattern: IdPattern) -> str | None:
    """Pull the bare ID out of a URL using the detected pattern."""
    if pattern.marketplace == "generic":
        # Build a regex from the template
        tmpl = pattern.url_template.replace("{id}", "(?P<id>" + pattern.id_regex + ")")
        # Escape everything except our capture group
        escaped = re.escape(tmpl).replace(re.escape("(?P<id>" + pattern.id_regex + ")"),
                                          "(?P<id>" + pattern.id_regex + ")")
        m = re.search(escaped, url)
        return m.group("id") if m else None
    # For known patterns, find the original regex
    for regex, p in _KNOWN_PATTERNS:
        if p.marketplace == pattern.marketplace and p.id_param_name == pattern.id_param_name:
            m = regex.search(url)
            return m.group(1) if m else None
    return None
