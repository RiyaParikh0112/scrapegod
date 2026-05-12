"""
ScrapeGod Batch Runner
━━━━━━━━━━━━━━━━━━━━━━
Runs a generated scraper across multiple product IDs (ASIN/FSN/etc.)
and merges all results into a single CSV/JSON output.

Key design:
  - Reads input CSV with ASIN/FSN column
  - Reuses ONE generated scraper (not regenerated per row)
  - Executes scraper for each product URL concurrently
  - Controlled concurrency via asyncio.Semaphore
  - Outputs merged CSV + per-run JSON

Usage (from API):
    runner = BatchRunner()
    job = await runner.start_job(request)
    status = runner.get_status(job.job_id)
"""

from __future__ import annotations

import asyncio
import csv
import hashlib
import io
import json
import logging
import os
import subprocess
import sys
import tempfile
import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from pathlib import Path
from typing import Any

logger = logging.getLogger("scrapegod.batch_runner")

BATCH_OUTPUT_DIR = Path("./data/batch_outputs")
BATCH_OUTPUT_DIR.mkdir(parents=True, exist_ok=True)


class BatchStatus(str, Enum):
    PENDING = "pending"
    RUNNING = "running"
    DONE = "done"
    FAILED = "failed"


@dataclass
class BatchJob:
    job_id: str
    status: BatchStatus = BatchStatus.PENDING
    total_rows: int = 0
    completed_rows: int = 0
    failed_rows: int = 0
    output_path: str | None = None
    errors: list[str] = field(default_factory=list)
    started_at: str = field(default_factory=lambda: datetime.now().isoformat())
    completed_at: str | None = None

    @property
    def progress_pct(self) -> float:
        if self.total_rows == 0:
            return 0.0
        return round((self.completed_rows / self.total_rows) * 100, 1)


# In-memory job store
_jobs: dict[str, BatchJob] = {}


class BatchRunner:
    """
    Batch scraping engine — runs a scraper across a list of product IDs.
    """

    async def start_job(
        self,
        scraper_code: str,
        id_list: list[str],
        url_template: str,
        id_column: str = "id",
        output_format: str = "csv",
        concurrency: int = 3,
        delay_between_seconds: float = 1.0,
        extra_fields: dict[str, str] | None = None,
    ) -> BatchJob:
        """
        Start a batch job.

        Args:
            scraper_code:   Python code of the generated scraper
            id_list:        List of product IDs (ASINs, FSNs, etc.)
            url_template:   URL template like "https://flipkart.com/p/{id}"
            id_column:      Name for the ID column in output CSV
            output_format:  "csv" | "json" | "both"
            concurrency:    Max parallel scrapers running at once
            delay_between_seconds: Minimum delay between each request
            extra_fields:   Any extra metadata columns to add to output rows
        """
        job_id = f"batch_{uuid.uuid4().hex[:12]}"
        job = BatchJob(job_id=job_id, total_rows=len(id_list))
        _jobs[job_id] = job

        logger.info(
            f"Batch job {job_id} started — {len(id_list)} items, "
            f"concurrency={concurrency}"
        )

        # Run in background
        asyncio.create_task(
            self._run_batch(
                job=job,
                scraper_code=scraper_code,
                id_list=id_list,
                url_template=url_template,
                id_column=id_column,
                output_format=output_format,
                concurrency=concurrency,
                delay_between_seconds=delay_between_seconds,
                extra_fields=extra_fields or {},
            )
        )

        return job

    async def _run_batch(
        self,
        job: BatchJob,
        scraper_code: str,
        id_list: list[str],
        url_template: str,
        id_column: str,
        output_format: str,
        concurrency: int,
        delay_between_seconds: float,
        extra_fields: dict[str, str],
    ) -> None:
        """Internal: execute all scraping tasks with controlled concurrency."""
        job.status = BatchStatus.RUNNING
        semaphore = asyncio.Semaphore(concurrency)
        all_results: list[dict[str, Any]] = []
        lock = asyncio.Lock()

        async def scrape_one(product_id: str, idx: int) -> None:
            async with semaphore:
                url = url_template.format(id=product_id, **{id_column: product_id})
                logger.info(f"[Batch {job.job_id}] [{idx}/{job.total_rows}] Scraping {url}")

                try:
                    result = await self._run_scraper_for_url(
                        scraper_code=scraper_code,
                        target_url=url,
                        product_id=product_id,
                    )

                    row = {
                        id_column: product_id,
                        "url": url,
                        **extra_fields,
                        **result,
                    }

                    async with lock:
                        all_results.append(row)
                        job.completed_rows += 1

                except Exception as e:
                    logger.warning(f"[Batch {job.job_id}] Failed for {product_id}: {e}")
                    async with lock:
                        job.failed_rows += 1
                        job.errors.append(f"{product_id}: {str(e)[:100]}")

                # Rate limiting delay
                await asyncio.sleep(delay_between_seconds)

        # Run all tasks
        tasks = [scrape_one(pid, i + 1) for i, pid in enumerate(id_list)]
        await asyncio.gather(*tasks, return_exceptions=True)

        # Save output
        try:
            output_path = await self._save_results(
                job_id=job.job_id,
                results=all_results,
                output_format=output_format,
            )
            job.output_path = str(output_path)
            job.status = BatchStatus.DONE
        except Exception as e:
            job.status = BatchStatus.FAILED
            job.errors.append(f"Output save failed: {e}")

        job.completed_at = datetime.now().isoformat()
        logger.info(
            f"Batch {job.job_id} complete — "
            f"{job.completed_rows} ok, {job.failed_rows} failed"
        )

    async def _run_scraper_for_url(
        self,
        scraper_code: str,
        target_url: str,
        product_id: str,
    ) -> dict[str, Any]:
        """
        Execute the scraper code for a single URL.

        Strategy:
        1. Write a patched version of the scraper that accepts TARGET_URL env var
        2. Run it in a subprocess (isolated, safe)
        3. Read its JSON output from stdout
        """
        # Inject URL override into the scraper
        patched_code = self._patch_scraper_for_batch(scraper_code, target_url)

        # Write to temp file
        with tempfile.NamedTemporaryFile(
            mode="w", suffix=".py", delete=False, dir="/tmp"
        ) as f:
            f.write(patched_code)
            tmp_path = f.name

        try:
            # Run with timeout
            proc = await asyncio.create_subprocess_exec(
                sys.executable, tmp_path,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                env={**os.environ, "BATCH_TARGET_URL": target_url, "BATCH_PRODUCT_ID": product_id},
            )

            try:
                stdout, stderr = await asyncio.wait_for(
                    proc.communicate(), timeout=60.0
                )
            except asyncio.TimeoutError:
                proc.kill()
                raise TimeoutError(f"Scraper timed out for {target_url}")

            if proc.returncode != 0:
                raise RuntimeError(
                    f"Scraper exited {proc.returncode}: "
                    f"{stderr.decode()[:200]}"
                )

            # Try to parse JSON output
            output = stdout.decode().strip()
            if output:
                # Find last JSON object in output
                try:
                    return json.loads(output)
                except json.JSONDecodeError:
                    # Try to find JSON within output
                    for line in reversed(output.split("\n")):
                        line = line.strip()
                        if line.startswith("{") and line.endswith("}"):
                            try:
                                return json.loads(line)
                            except Exception:
                                pass
            return {"raw_output": output[:500], "product_id": product_id}

        finally:
            try:
                os.unlink(tmp_path)
            except Exception:
                pass

    def _patch_scraper_for_batch(self, code: str, target_url: str) -> str:
        """
        Patch the generated scraper to:
        1. Accept TARGET_URL from environment
        2. Print results as JSON to stdout
        """
        patch_header = f"""
import os as _os
import json as _json
import sys as _sys

# Batch mode: override target URL
_BATCH_URL = _os.environ.get("BATCH_TARGET_URL", {repr(target_url)})
_BATCH_ID = _os.environ.get("BATCH_PRODUCT_ID", "")

"""
        patch_footer = """

# ━━━ Batch output wrapper ━━━
if __name__ == "__main__":
    try:
        # Try common function names generated by ScrapeGod
        result = None
        for _fn_name in ["scrape", "main", "run", "scrape_product", "fetch_data"]:
            if _fn_name in dir():
                _fn = locals().get(_fn_name) or globals().get(_fn_name)
                if callable(_fn):
                    import asyncio as _asyncio
                    import inspect as _inspect
                    if _inspect.iscoroutinefunction(_fn):
                        result = _asyncio.run(_fn())
                    else:
                        result = _fn()
                    break

        if result is None:
            result = {"product_id": _BATCH_ID, "url": _BATCH_URL, "status": "no_result"}

        # Normalize result to dict
        if isinstance(result, list):
            result = result[0] if result else {}
        if not isinstance(result, dict):
            result = {"value": str(result)}

        result["_product_id"] = _BATCH_ID
        result["_url"] = _BATCH_URL
        print(_json.dumps(result))
    except Exception as _e:
        print(_json.dumps({"error": str(_e), "product_id": _BATCH_ID, "url": _BATCH_URL}))
        _sys.exit(1)
"""
        # Remove existing __main__ block to avoid conflicts
        lines = code.split("\n")
        filtered = []
        skip = False
        for line in lines:
            if 'if __name__ == "__main__"' in line or "if __name__ == '__main__'" in line:
                skip = True
            if not skip:
                filtered.append(line)

        clean_code = "\n".join(filtered)

        # Replace hardcoded URL references with the batch URL variable
        # Common patterns in generated code
        clean_code = clean_code.replace(
            f'"{target_url}"', '_BATCH_URL'
        ).replace(
            f"'{target_url}'", '_BATCH_URL'
        )

        return patch_header + clean_code + patch_footer

    async def _save_results(
        self,
        job_id: str,
        results: list[dict[str, Any]],
        output_format: str,
    ) -> Path:
        """Save batch results to CSV/JSON files."""
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        base_path = BATCH_OUTPUT_DIR / f"{job_id}_{timestamp}"

        if not results:
            logger.warning(f"Batch {job_id}: No results to save")

        if output_format in ("csv", "both"):
            csv_path = base_path.with_suffix(".csv")
            if results:
                all_keys = list(
                    dict.fromkeys(k for row in results for k in row.keys())
                )
                with open(csv_path, "w", newline="", encoding="utf-8") as f:
                    writer = csv.DictWriter(f, fieldnames=all_keys, extrasaction="ignore")
                    writer.writeheader()
                    writer.writerows(results)
            else:
                csv_path.write_text("no_data\n")
            logger.info(f"Batch CSV saved: {csv_path}")

        if output_format in ("json", "both"):
            json_path = base_path.with_suffix(".json")
            json_path.write_text(
                json.dumps(results, indent=2, ensure_ascii=False, default=str)
            )
            logger.info(f"Batch JSON saved: {json_path}")

        # Return primary output path
        if output_format == "json":
            return base_path.with_suffix(".json")
        return base_path.with_suffix(".csv")

    @staticmethod
    def get_status(job_id: str) -> BatchJob | None:
        return _jobs.get(job_id)

    @staticmethod
    def list_jobs() -> list[BatchJob]:
        return list(_jobs.values())

    @staticmethod
    def parse_csv_ids(csv_content: str, id_column: str) -> list[str]:
        """Parse a CSV string and extract the ID column values."""
        reader = csv.DictReader(io.StringIO(csv_content))
        ids = []
        for row in reader:
            val = row.get(id_column, "").strip()
            if val:
                ids.append(val)
        return ids
