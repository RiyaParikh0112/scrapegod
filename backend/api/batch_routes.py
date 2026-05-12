"""
ScrapeGod Batch API Routes
━━━━━━━━━━━━━━━━━━━━━━━━━━
Endpoints for bulk ASIN/FSN scraping from CSV input.

POST /batch/start        — upload CSV + scraper, start batch job
GET  /batch/{job_id}     — job status + progress
GET  /batch/{job_id}/download  — download output CSV
GET  /batch/jobs         — list all batch jobs
"""

from __future__ import annotations

import logging
from pathlib import Path

from fastapi import APIRouter, HTTPException, Query, UploadFile, File, Form
from fastapi.responses import FileResponse
from pydantic import BaseModel

from tools.batch_runner import BatchRunner, BatchJob, BatchStatus
from storage.scraper_store import ScraperStore

logger = logging.getLogger("scrapegod.api.batch")
router = APIRouter(prefix="/batch", tags=["batch"])

_runner = BatchRunner()
_store = ScraperStore()


# ━━━ Request / Response Models ━━━

class BatchStartRequest(BaseModel):
    capture_id: str
    """ID of the existing generated scraper to reuse."""

    id_column: str = "id"
    """Column name in the CSV that holds the product ID (e.g. 'asin', 'fsn')."""

    url_template: str
    """URL template with {id} placeholder. e.g. 'https://flipkart.com/p/{id}'"""

    output_format: str = "csv"
    """Output format: 'csv' | 'json' | 'both'"""

    concurrency: int = 3
    """Max parallel scrapers (keep low to avoid IP bans). Max: 10."""

    delay_between_seconds: float = 1.5
    """Minimum delay between each request (seconds)."""

    id_list: list[str] | None = None
    """Alternatively pass IDs directly instead of uploading CSV."""


class BatchStatusResponse(BaseModel):
    job_id: str
    status: str
    total_rows: int
    completed_rows: int
    failed_rows: int
    progress_pct: float
    output_path: str | None
    errors: list[str]
    started_at: str
    completed_at: str | None


# ━━━ Routes ━━━

@router.post("/start", response_model=BatchStatusResponse)
async def start_batch(request: BatchStartRequest):
    """
    Start a batch scraping job.

    Requires a previously generated scraper (by capture_id).
    Pass either id_list directly OR upload a CSV via /batch/start-csv.
    """
    if not request.id_list:
        raise HTTPException(
            status_code=400,
            detail="id_list is required. Use /batch/start-csv to upload a CSV file."
        )

    # Load the saved scraper code
    scraper = _store.load(request.capture_id)
    if not scraper:
        raise HTTPException(
            status_code=404,
            detail=f"Scraper '{request.capture_id}' not found. Run /scrape first."
        )

    concurrency = min(request.concurrency, 10)  # Safety cap

    job = await _runner.start_job(
        scraper_code=scraper.code,
        id_list=request.id_list,
        url_template=request.url_template,
        id_column=request.id_column,
        output_format=request.output_format,
        concurrency=concurrency,
        delay_between_seconds=request.delay_between_seconds,
    )

    logger.info(
        f"Batch started: job={job.job_id}, "
        f"items={len(request.id_list)}, concurrency={concurrency}"
    )

    return _job_to_response(job)


@router.post("/start-csv", response_model=BatchStatusResponse)
async def start_batch_csv(
    capture_id: str = Form(...),
    id_column: str = Form(default="id"),
    url_template: str = Form(...),
    output_format: str = Form(default="csv"),
    concurrency: int = Form(default=3),
    delay_between_seconds: float = Form(default=1.5),
    csv_file: UploadFile = File(...),
):
    """
    Start a batch job by uploading a CSV file.

    The CSV must have a column matching id_column (e.g. 'asin' or 'fsn').
    Each row will be scraped using the generated scraper for capture_id.

    Example CSV:
        asin,product_name
        B09XZ1234,Samsung TV
        B08QR3456,Sony Headphones
    """
    # Load scraper
    scraper = _store.load(capture_id)
    if not scraper:
        raise HTTPException(
            status_code=404,
            detail=f"Scraper '{capture_id}' not found. Run /scrape first."
        )

    # Parse CSV
    content = (await csv_file.read()).decode("utf-8")
    id_list = BatchRunner.parse_csv_ids(content, id_column)

    if not id_list:
        raise HTTPException(
            status_code=400,
            detail=f"No IDs found in column '{id_column}'. Check your CSV."
        )

    concurrency = min(concurrency, 10)

    job = await _runner.start_job(
        scraper_code=scraper.code,
        id_list=id_list,
        url_template=url_template,
        id_column=id_column,
        output_format=output_format,
        concurrency=concurrency,
        delay_between_seconds=delay_between_seconds,
    )

    logger.info(
        f"Batch CSV started: job={job.job_id}, "
        f"items={len(id_list)}, file={csv_file.filename}"
    )

    return _job_to_response(job)


@router.get("/jobs", response_model=list[BatchStatusResponse])
async def list_batch_jobs():
    """List all batch jobs (running + completed)."""
    return [_job_to_response(j) for j in BatchRunner.list_jobs()]


@router.get("/{job_id}", response_model=BatchStatusResponse)
async def get_batch_status(job_id: str):
    """Get the status and progress of a batch job."""
    job = BatchRunner.get_status(job_id)
    if not job:
        raise HTTPException(status_code=404, detail=f"Batch job '{job_id}' not found")
    return _job_to_response(job)


@router.get("/{job_id}/download")
async def download_batch_results(job_id: str):
    """Download the merged output CSV/JSON from a completed batch job."""
    job = BatchRunner.get_status(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")
    if job.status != BatchStatus.DONE:
        raise HTTPException(
            status_code=400,
            detail=f"Job is {job.status.value}. Wait for it to complete."
        )
    if not job.output_path or not Path(job.output_path).exists():
        raise HTTPException(status_code=404, detail="Output file not found")

    path = Path(job.output_path)
    media_type = "text/csv" if path.suffix == ".csv" else "application/json"
    return FileResponse(
        path=str(path),
        media_type=media_type,
        filename=path.name,
    )


# ━━━ Helper ━━━

def _job_to_response(job: BatchJob) -> BatchStatusResponse:
    return BatchStatusResponse(
        job_id=job.job_id,
        status=job.status.value,
        total_rows=job.total_rows,
        completed_rows=job.completed_rows,
        failed_rows=job.failed_rows,
        progress_pct=job.progress_pct,
        output_path=job.output_path,
        errors=job.errors[-10:],  # Last 10 errors only
        started_at=job.started_at,
        completed_at=job.completed_at,
    )
