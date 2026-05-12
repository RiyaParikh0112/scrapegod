"""
ScrapeGod Live Scraper API Routes
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
Endpoints to manage continuously running live scrapers.

POST   /live/start           — start a live scraper job
DELETE /live/{job_id}/stop   — stop a running job
GET    /live/{job_id}        — job status + stats
GET    /live/{job_id}/data   — recent scraped data (last N records)
GET    /live/jobs            — list all live jobs
WS     /live/{job_id}/ws     — WebSocket: receive change events in real-time
"""

from __future__ import annotations

import json
import logging
from pathlib import Path

from fastapi import APIRouter, HTTPException, WebSocket, WebSocketDisconnect, Query
from pydantic import BaseModel

from storage.scraper_store import ScraperStore
from tools.live_manager import LiveScraperManager, LiveJob, LiveJobStatus

logger = logging.getLogger("scrapegod.api.live")
router = APIRouter(prefix="/live", tags=["live"])

_manager = LiveScraperManager()
_store = ScraperStore()

# Active WebSocket connections per job
_ws_clients: dict[str, list[WebSocket]] = {}


# ━━━ Register WebSocket change callback ━━━

async def _ws_change_broadcast(event: dict) -> None:
    """Broadcast change events to all WebSocket clients watching this job."""
    job_id = event.get("job_id", "")
    clients = _ws_clients.get(job_id, [])
    dead = []
    for ws in clients:
        try:
            await ws.send_json(event)
        except Exception:
            dead.append(ws)
    for ws in dead:
        clients.remove(ws)


_manager.register_change_callback(_ws_change_broadcast)


# ━━━ Request / Response Models ━━━

class LiveStartRequest(BaseModel):
    capture_id: str
    """ID of the existing generated scraper to run live."""

    interval_seconds: int = 60
    """How often to run the scraper (seconds). Min: 10."""

    change_detection: bool = True
    """Only save/notify when the scraped data changes."""

    max_runs: int | None = None
    """Stop after N runs. None = run forever until stopped."""


class LiveStatusResponse(BaseModel):
    job_id: str
    capture_id: str
    target_url: str
    status: str
    interval_seconds: int
    runs_completed: int
    changes_detected: int
    last_run_at: str | None
    last_change_at: str | None
    output_path: str | None
    errors: list[str]
    started_at: str
    stopped_at: str | None


# ━━━ Routes ━━━

@router.post("/start", response_model=LiveStatusResponse)
async def start_live(request: LiveStartRequest):
    """
    Start a live scraper for an existing capture.

    The scraper will run every `interval_seconds` seconds.
    When data changes, it saves to JSONL and notifies WebSocket clients.
    """
    scraper = _store.load(request.capture_id)
    if not scraper:
        raise HTTPException(
            status_code=404,
            detail=f"Scraper '{request.capture_id}' not found. Run /scrape first."
        )

    interval = max(10, request.interval_seconds)  # Minimum 10s

    # Infer target URL from scraper metadata
    meta_path = _store.base_dir / request.capture_id / "metadata.json"
    target_url = "unknown"
    if meta_path.exists():
        try:
            meta = json.loads(meta_path.read_text())
            target_url = meta.get("target_url", "unknown")
        except Exception:
            pass

    job = await _manager.start_job(
        scraper_code=scraper.code,
        capture_id=request.capture_id,
        target_url=target_url,
        interval_seconds=interval,
        change_detection=request.change_detection,
        max_runs=request.max_runs,
    )

    logger.info(
        f"Live job {job.job_id} started — "
        f"capture={request.capture_id}, interval={interval}s"
    )
    return _job_to_response(job)


@router.delete("/{job_id}/stop", response_model=LiveStatusResponse)
async def stop_live(job_id: str):
    """Stop a running live scraper job."""
    job = LiveScraperManager.get_job(job_id)
    if not job:
        raise HTTPException(status_code=404, detail=f"Live job '{job_id}' not found")

    stopped = await _manager.stop_job(job_id)
    if not stopped:
        raise HTTPException(status_code=400, detail="Failed to stop job")

    return _job_to_response(LiveScraperManager.get_job(job_id))


@router.get("/jobs", response_model=list[LiveStatusResponse])
async def list_live_jobs():
    """List all live scraper jobs (running + stopped)."""
    return [_job_to_response(j) for j in LiveScraperManager.list_jobs()]


@router.get("/{job_id}", response_model=LiveStatusResponse)
async def get_live_status(job_id: str):
    """Get status and stats for a live scraper job."""
    job = LiveScraperManager.get_job(job_id)
    if not job:
        raise HTTPException(status_code=404, detail=f"Live job '{job_id}' not found")
    return _job_to_response(job)


@router.get("/{job_id}/data")
async def get_live_data(
    job_id: str,
    limit: int = Query(default=10, ge=1, le=100),
    changes_only: bool = Query(default=False),
):
    """
    Get the most recent scraped data for a live job.

    Returns the last `limit` records from the JSONL output file.
    Set changes_only=true to only return records where data changed.
    """
    job = LiveScraperManager.get_job(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")

    records = LiveScraperManager.get_recent_data(job_id, limit=limit * 2)

    if changes_only:
        records = [r for r in records if r.get("changed", True)]

    return {
        "job_id": job_id,
        "total_runs": job.runs_completed,
        "changes_detected": job.changes_detected,
        "records": records[:limit],
    }


@router.websocket("/{job_id}/ws")
async def live_websocket(websocket: WebSocket, job_id: str):
    """
    WebSocket endpoint — receive real-time change events for a live job.

    Connect and wait. When the scraper detects a data change,
    you'll receive a JSON event:
    {
        "job_id": "live_xxx",
        "run": 42,
        "timestamp": "2026-05-11T...",
        "changed": true,
        "data": { ...scraped data... }
    }
    """
    job = LiveScraperManager.get_job(job_id)
    if not job:
        await websocket.close(code=4004, reason="Job not found")
        return

    await websocket.accept()
    logger.info(f"WebSocket connected to live job {job_id}")

    if job_id not in _ws_clients:
        _ws_clients[job_id] = []
    _ws_clients[job_id].append(websocket)

    # Send current status immediately
    await websocket.send_json({
        "type": "connected",
        "job_id": job_id,
        "status": job.status.value,
        "runs_completed": job.runs_completed,
        "changes_detected": job.changes_detected,
    })

    try:
        while True:
            # Keep alive — wait for disconnect
            data = await websocket.receive_text()
            if data == "ping":
                await websocket.send_text("pong")
    except WebSocketDisconnect:
        logger.info(f"WebSocket disconnected from live job {job_id}")
        if job_id in _ws_clients:
            try:
                _ws_clients[job_id].remove(websocket)
            except ValueError:
                pass


# ━━━ Helper ━━━

def _job_to_response(job: LiveJob) -> LiveStatusResponse:
    return LiveStatusResponse(
        job_id=job.job_id,
        capture_id=job.capture_id,
        target_url=job.target_url,
        status=job.status.value,
        interval_seconds=job.interval_seconds,
        runs_completed=job.runs_completed,
        changes_detected=job.changes_detected,
        last_run_at=job.last_run_at,
        last_change_at=job.last_change_at,
        output_path=job.output_path,
        errors=job.errors[-5:],
        started_at=job.started_at,
        stopped_at=job.stopped_at,
    )
