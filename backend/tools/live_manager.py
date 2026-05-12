"""
ScrapeGod Live Scraper Manager
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
Manages continuously running scrapers that poll URLs at intervals
and detect/emit changes.

Features:
  - Start/stop live scrapers via API
  - APScheduler for interval execution
  - MD5 hash change detection (only saves/emits when data changes)
  - WebSocket change notifications
  - Persistent results in JSONL format (append-only log)

Architecture:
  POST /live/start  →  LiveManager.start_job(scraper_code, interval)
                              ↓
                   asyncio background loop
                              ↓
                   run scraper every N seconds
                              ↓
                   diff hash vs last run
                              ↓
                   if changed → save + emit WebSocket event
"""

from __future__ import annotations

import asyncio
import hashlib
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
from typing import Any, Callable

logger = logging.getLogger("scrapegod.live_manager")

LIVE_OUTPUT_DIR = Path("./data/live_outputs")
LIVE_OUTPUT_DIR.mkdir(parents=True, exist_ok=True)


class LiveJobStatus(str, Enum):
    STARTING = "starting"
    RUNNING = "running"
    PAUSED = "paused"
    STOPPED = "stopped"
    FAILED = "failed"


@dataclass
class LiveJob:
    job_id: str
    capture_id: str
    target_url: str
    interval_seconds: int
    status: LiveJobStatus = LiveJobStatus.STARTING
    runs_completed: int = 0
    changes_detected: int = 0
    last_run_at: str | None = None
    last_change_at: str | None = None
    last_hash: str | None = None
    output_path: str | None = None
    errors: list[str] = field(default_factory=list)
    started_at: str = field(default_factory=lambda: datetime.now().isoformat())
    stopped_at: str | None = None
    max_runs: int | None = None


# Global job store + task handles
_jobs: dict[str, LiveJob] = {}
_tasks: dict[str, asyncio.Task] = {}
_change_callbacks: list[Callable] = []  # WebSocket handlers attach here


class LiveScraperManager:
    """
    Manages all live scraper jobs.
    """

    def register_change_callback(self, callback: Callable) -> None:
        """Register a function to call when any live scraper detects a change."""
        _change_callbacks.append(callback)

    async def start_job(
        self,
        scraper_code: str,
        capture_id: str,
        target_url: str,
        interval_seconds: int = 60,
        change_detection: bool = True,
        max_runs: int | None = None,
    ) -> LiveJob:
        """
        Start a new live scraping job.

        Args:
            scraper_code:      Generated Python scraper code
            capture_id:        ID of the original capture (for tracking)
            target_url:        URL to scrape repeatedly
            interval_seconds:  How often to run (default: 60s)
            change_detection:  If True, only save/notify when data changes
            max_runs:          Stop after N runs (None = run forever)
        """
        job_id = f"live_{uuid.uuid4().hex[:10]}"
        output_path = LIVE_OUTPUT_DIR / f"{job_id}.jsonl"

        job = LiveJob(
            job_id=job_id,
            capture_id=capture_id,
            target_url=target_url,
            interval_seconds=interval_seconds,
            output_path=str(output_path),
            max_runs=max_runs,
        )
        _jobs[job_id] = job

        # Launch background task
        task = asyncio.create_task(
            self._run_loop(job, scraper_code, change_detection)
        )
        _tasks[job_id] = task

        logger.info(
            f"Live job {job_id} started — "
            f"url={target_url}, interval={interval_seconds}s"
        )
        return job

    async def stop_job(self, job_id: str) -> bool:
        """Stop a running live job."""
        job = _jobs.get(job_id)
        if not job:
            return False

        task = _tasks.get(job_id)
        if task and not task.done():
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass

        job.status = LiveJobStatus.STOPPED
        job.stopped_at = datetime.now().isoformat()
        logger.info(f"Live job {job_id} stopped")
        return True

    async def _run_loop(
        self,
        job: LiveJob,
        scraper_code: str,
        change_detection: bool,
    ) -> None:
        """Main polling loop for a live job."""
        job.status = LiveJobStatus.RUNNING
        output_path = Path(job.output_path)

        while True:
            # Check max runs
            if job.max_runs and job.runs_completed >= job.max_runs:
                logger.info(f"[{job.job_id}] Max runs ({job.max_runs}) reached — stopping")
                job.status = LiveJobStatus.STOPPED
                job.stopped_at = datetime.now().isoformat()
                break

            run_start = time.monotonic()
            try:
                data = await self._execute_scraper(scraper_code, job.target_url)
                job.runs_completed += 1
                job.last_run_at = datetime.now().isoformat()

                # Change detection
                data_str = json.dumps(data, sort_keys=True, default=str)
                current_hash = hashlib.md5(data_str.encode()).hexdigest()
                changed = (job.last_hash is None) or (current_hash != job.last_hash)

                if changed or not change_detection:
                    job.last_hash = current_hash
                    job.changes_detected += 1
                    job.last_change_at = datetime.now().isoformat()

                    # Append to JSONL output
                    record = {
                        "run": job.runs_completed,
                        "timestamp": job.last_run_at,
                        "changed": changed,
                        "hash": current_hash,
                        "data": data,
                    }
                    with open(output_path, "a", encoding="utf-8") as f:
                        f.write(json.dumps(record, default=str) + "\n")

                    # Notify all registered WebSocket handlers
                    await self._emit_change(job, data, changed)

                    if changed:
                        logger.info(
                            f"[{job.job_id}] Change detected! "
                            f"run={job.runs_completed}, hash={current_hash[:8]}"
                        )
                    else:
                        logger.debug(f"[{job.job_id}] Run {job.runs_completed} — no change")
                else:
                    logger.debug(
                        f"[{job.job_id}] Run {job.runs_completed} — no change (skipped save)"
                    )

            except asyncio.CancelledError:
                logger.info(f"[{job.job_id}] Loop cancelled")
                break

            except Exception as e:
                logger.error(f"[{job.job_id}] Scraper error: {e}")
                job.errors.append(f"[{datetime.now().isoformat()}] {str(e)[:150]}")
                if len(job.errors) > 100:
                    job.errors = job.errors[-50:]  # Keep last 50 errors

            # Sleep until next interval (account for execution time)
            elapsed = time.monotonic() - run_start
            sleep_time = max(0, job.interval_seconds - elapsed)
            try:
                await asyncio.sleep(sleep_time)
            except asyncio.CancelledError:
                break

    async def _execute_scraper(self, scraper_code: str, target_url: str) -> dict[str, Any]:
        """Execute scraper code and return result dict."""
        patched = self._patch_for_live(scraper_code, target_url)

        with tempfile.NamedTemporaryFile(
            mode="w", suffix=".py", delete=False, dir="/tmp"
        ) as f:
            f.write(patched)
            tmp_path = f.name

        try:
            proc = await asyncio.create_subprocess_exec(
                sys.executable, tmp_path,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                env={**os.environ, "LIVE_TARGET_URL": target_url},
            )
            try:
                stdout, stderr = await asyncio.wait_for(
                    proc.communicate(), timeout=55.0
                )
            except asyncio.TimeoutError:
                proc.kill()
                raise TimeoutError(f"Scraper timed out")

            if proc.returncode != 0:
                raise RuntimeError(f"Exit {proc.returncode}: {stderr.decode()[:200]}")

            output = stdout.decode().strip()
            if not output:
                return {"status": "empty_output", "url": target_url}

            # Parse JSON from output
            try:
                return json.loads(output)
            except json.JSONDecodeError:
                for line in reversed(output.split("\n")):
                    line = line.strip()
                    if line.startswith("{"):
                        try:
                            return json.loads(line)
                        except Exception:
                            pass
                return {"raw_output": output[:500]}
        finally:
            try:
                os.unlink(tmp_path)
            except Exception:
                pass

    def _patch_for_live(self, code: str, target_url: str) -> str:
        """Patch scraper code for live mode: inject URL override + JSON stdout output."""
        patch_header = f"""
import os as _os, json as _json, sys as _sys
_LIVE_URL = _os.environ.get("LIVE_TARGET_URL", {repr(target_url)})
"""
        patch_footer = """

if __name__ == "__main__":
    try:
        result = None
        import asyncio as _asyncio, inspect as _inspect
        for _fn in ["scrape", "main", "run", "fetch_data", "scrape_product"]:
            _f = globals().get(_fn)
            if callable(_f):
                if _inspect.iscoroutinefunction(_f):
                    result = _asyncio.run(_f())
                else:
                    result = _f()
                break
        if result is None:
            result = {"status": "no_result", "url": _LIVE_URL}
        if isinstance(result, list):
            result = result[0] if result else {}
        if not isinstance(result, dict):
            result = {"value": str(result)}
        print(_json.dumps(result))
    except Exception as _e:
        print(_json.dumps({"error": str(_e), "url": _LIVE_URL}))
        _sys.exit(1)
"""
        # Remove existing __main__ block
        lines = code.split("\n")
        filtered, skip = [], False
        for line in lines:
            if 'if __name__ ==' in line:
                skip = True
            if not skip:
                filtered.append(line)

        return patch_header + "\n".join(filtered) + patch_footer

    async def _emit_change(
        self, job: LiveJob, data: dict, changed: bool
    ) -> None:
        """Notify registered callbacks of a change."""
        event = {
            "job_id": job.job_id,
            "capture_id": job.capture_id,
            "run": job.runs_completed,
            "timestamp": job.last_run_at,
            "changed": changed,
            "data": data,
        }
        for callback in _change_callbacks:
            try:
                if asyncio.iscoroutinefunction(callback):
                    await callback(event)
                else:
                    callback(event)
            except Exception as e:
                logger.warning(f"Change callback error: {e}")

    @staticmethod
    def get_job(job_id: str) -> LiveJob | None:
        return _jobs.get(job_id)

    @staticmethod
    def list_jobs() -> list[LiveJob]:
        return list(_jobs.values())

    @staticmethod
    def get_recent_data(job_id: str, limit: int = 10) -> list[dict]:
        """Read last N records from the JSONL output."""
        job = _jobs.get(job_id)
        if not job or not job.output_path:
            return []
        path = Path(job.output_path)
        if not path.exists():
            return []
        lines = path.read_text().strip().split("\n")
        records = []
        for line in reversed(lines):
            line = line.strip()
            if line:
                try:
                    records.append(json.loads(line))
                except Exception:
                    pass
            if len(records) >= limit:
                break
        return records
