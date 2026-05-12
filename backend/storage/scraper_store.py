"""
ScrapeGod Scraper Store
━━━━━━━━━━━━━━━━━━━━━━━
File-based storage for generated scrapers.
Saves scraper code, metadata, and execution history.
"""

from __future__ import annotations

import json
import logging
from datetime import datetime
from pathlib import Path

from core.schemas import GeneratedScraper, CaptureAnalysis, ScrapingStrategy

logger = logging.getLogger("scrapegod.storage.scraper_store")

SCRAPERS_DIR = Path("./data/scrapers")


class ScraperStore:
    """File-based storage for generated scrapers."""

    def __init__(self, base_dir: Path | None = None):
        self.base_dir = base_dir or SCRAPERS_DIR
        self.base_dir.mkdir(parents=True, exist_ok=True)
        logger.info(f"ScraperStore initialized: {self.base_dir}")

    def save(
        self,
        scraper: GeneratedScraper,
        analysis: CaptureAnalysis | None = None,
        strategy: ScrapingStrategy | None = None,
    ) -> Path:
        """
        Save a generated scraper and its metadata.
        Returns the path to the saved scraper file.
        """
        # Create directory for this capture
        capture_dir = self.base_dir / scraper.capture_id
        capture_dir.mkdir(parents=True, exist_ok=True)

        # Save the scraper code
        code_path = capture_dir / scraper.filename
        code_path.write_text(scraper.code, encoding="utf-8")

        # Save metadata
        metadata = {
            "capture_id": scraper.capture_id,
            "filename": scraper.filename,
            "dependencies": scraper.dependencies,
            "instructions": scraper.instructions,
            "confidence_score": scraper.confidence_score,
            "generated_at": scraper.generated_at.isoformat(),
            "has_error_handling": scraper.has_error_handling,
            "has_rate_limiting": scraper.has_rate_limiting,
            "has_retry_logic": scraper.has_retry_logic,
        }

        if analysis:
            metadata["analysis"] = {
                "domain": analysis.target_domain,
                "auth_type": analysis.auth_type.value,
                "pagination_type": analysis.pagination_type.value,
                "anti_detection": analysis.anti_detection_level.value,
                "endpoints": [ep.url for ep in analysis.data_endpoints],
            }
            # Marketplace info — used by the popup's Marketplace tab
            metadata["marketplace"] = analysis.marketplace
            metadata["is_id_driven"] = analysis.is_id_driven
            metadata["id_param_name"] = analysis.id_param_name
            metadata["id_url_template"] = analysis.id_url_template
            metadata["id_regex"] = analysis.id_regex

        if strategy:
            metadata["strategy"] = {
                "method": strategy.primary_method.value,
                "fallback": (
                    strategy.fallback_method.value
                    if strategy.fallback_method else None
                ),
                "packages": strategy.required_packages,
            }
            # Strategy may also carry these (forwarded from analysis)
            if strategy.is_id_driven:
                metadata.setdefault("marketplace", strategy.marketplace)
                metadata.setdefault("is_id_driven", True)
                metadata.setdefault("id_param_name", strategy.id_param_name)
                metadata.setdefault("id_url_template", strategy.id_url_template)
                metadata.setdefault("id_regex", strategy.id_regex)

        meta_path = capture_dir / "metadata.json"
        meta_path.write_text(
            json.dumps(metadata, indent=2),
            encoding="utf-8",
        )

        logger.info(f"Saved scraper to {code_path}")
        return code_path

    def load(self, capture_id: str) -> GeneratedScraper | None:
        """Load a previously saved scraper by capture ID."""
        capture_dir = self.base_dir / capture_id
        meta_path = capture_dir / "metadata.json"

        if not meta_path.exists():
            return None

        metadata = json.loads(meta_path.read_text(encoding="utf-8"))
        code_path = capture_dir / metadata["filename"]

        if not code_path.exists():
            return None

        return GeneratedScraper(
            capture_id=capture_id,
            code=code_path.read_text(encoding="utf-8"),
            filename=metadata["filename"],
            dependencies=metadata.get("dependencies", []),
            instructions=metadata.get("instructions"),
            confidence_score=metadata.get("confidence_score", 0.5),
        )

    def list_all(self) -> list[str]:
        """List all saved capture IDs."""
        return [
            d.name for d in self.base_dir.iterdir()
            if d.is_dir() and (d / "metadata.json").exists()
        ]

    def list_marketplaces(self) -> list[dict]:
        """
        Return the latest trained scraper for each detected marketplace.

        Each entry:
            {
                marketplace: 'amazon' | 'flipkart' | ...,
                capture_id: 'cap_xxx',
                domain: 'www.amazon.in',
                id_param_name: 'asin',
                id_url_template: 'https://www.amazon.in/dp/{id}',
                id_regex: '[A-Z0-9]{10}',
                generated_at: '2026-05-11T...',
            }
        """
        best: dict[str, dict] = {}
        for capture_id in self.list_all():
            meta_path = self.base_dir / capture_id / "metadata.json"
            try:
                meta = json.loads(meta_path.read_text(encoding="utf-8"))
            except Exception:
                continue
            mp = meta.get("marketplace")
            if not mp or not meta.get("is_id_driven"):
                continue
            generated_at = meta.get("generated_at", "")
            entry = {
                "marketplace": mp,
                "capture_id": capture_id,
                "domain": (meta.get("analysis") or {}).get("domain", ""),
                "id_param_name": meta.get("id_param_name"),
                "id_url_template": meta.get("id_url_template"),
                "id_regex": meta.get("id_regex"),
                "generated_at": generated_at,
            }
            prev = best.get(mp)
            if prev is None or (generated_at or "") > (prev.get("generated_at") or ""):
                best[mp] = entry
        return sorted(best.values(), key=lambda e: e["marketplace"])
