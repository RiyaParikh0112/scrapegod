from __future__ import annotations

import csv
import io
import json
import logging
import os
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

from fastapi import APIRouter, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import PlainTextResponse, StreamingResponse

from core.config import settings
from core.llm_client import LLMClient
from core.schemas import (
    HealthResponse,
    NetworkCapture,
    PipelineResponse,
    GeneratedScraper,
)
from orchestration.graph import build_graph
from orchestration.router import determine_pipeline_status
from storage.scraper_store import ScraperStore

logger = logging.getLogger("scrapegod.api.routes")

router = APIRouter()

# Lazily initialized
_graph = None
_scraper_store = ScraperStore()


def get_graph():
    """Lazy initialization of the LangGraph workflow."""
    global _graph
    if _graph is None:
        _graph = build_graph()
    return _graph


# ━━━ Health Check ━━━

@router.get("/health")
async def health_check():
    """Health check — reports status of all LLM providers."""
    llm = LLMClient()
    provider_status = await llm.health_check()
    provider_capacity = llm.provider_status()

    any_ok = any(provider_status.values())
    return {
        "status": "ok" if any_ok else "degraded",
        "version": "2.0.0",
        "llm_mode": settings.llm.provider,
        "providers": {
            name: {
                "connected": ok,
                **provider_capacity.get(name, {}),
            }
            for name, ok in provider_status.items()
        },
        "rag_enabled": settings.agent.enable_rag,
        "debug_agent": settings.agent.enable_debugger,
    }


@router.get("/providers")
async def get_provider_status():
    """Live rate-limit capacity across all LLM providers."""
    llm = LLMClient()
    return {
        "mode": settings.llm.provider,
        "capacity": llm.provider_status(),
        "agent_routing": {
            "intent_analyzer":  "ollama (local)",
            "capture_analyzer": "nvidia → dashscope → ollama",
            "strategy_planner": "nvidia → dashscope → ollama",
            "code_generator":   "dashscope → nvidia → ollama",
            "debugger":         "dashscope → nvidia → ollama",
        },
    }


# ━━━ Main Pipeline ━━━

@router.post("/scrape", response_model=PipelineResponse)
async def run_pipeline(capture: NetworkCapture):
    """
    Main endpoint — receives a network capture from the Chrome Extension
    and runs the full multi-agent scraping pipeline.

    Returns the generated scraper code and metadata.
    """
    logger.info(
        f"Pipeline started: capture_id={capture.capture_id}, "
        f"domain={capture.target_domain}, "
        f"requests={len(capture.requests)}"
    )

    start_time = time.time()

    try:
        graph = get_graph()

        # Initialize state
        initial_state = {
            "network_capture": capture,
            "capture_analysis": None,
            "rag_context": None,
            "scraping_strategy": None,
            "generated_scraper": None,
            "debug_result": None,
            "current_agent": "starting",
            "agent_statuses": {},
            "errors": [],
            "debug_attempts": 0,
        }

        # Run the pipeline
        final_state = await graph.ainvoke(initial_state)

        elapsed = time.time() - start_time
        status = determine_pipeline_status(final_state)

        # Save the scraper if generated
        scraper = final_state.get("generated_scraper")
        if scraper:
            analysis = final_state.get("capture_analysis")
            strategy = final_state.get("scraping_strategy")
            _scraper_store.save(scraper, analysis, strategy)

        # Build response
        analysis = final_state.get("capture_analysis")
        strategy = final_state.get("scraping_strategy")

        response = PipelineResponse(
            capture_id=capture.capture_id,
            status=status,
            scraper=scraper,
            analysis_summary=(
                f"Auth: {analysis.auth_type.value}, "
                f"Pagination: {analysis.pagination_type.value}, "
                f"Endpoints: {len(analysis.data_endpoints)}"
                if analysis else None
            ),
            strategy_summary=(
                f"Method: {strategy.primary_method.value}, "
                f"Packages: {strategy.required_packages}"
                + (f", marketplace={strategy.marketplace}, template={strategy.id_url_template}" if strategy.is_id_driven else "")
                if strategy else None
            ),
            errors=final_state.get("errors", []),
            processing_time_seconds=round(elapsed, 2),
        )

        logger.info(
            f"Pipeline complete: status={status}, "
            f"time={elapsed:.2f}s"
        )
        return response

    except Exception as e:
        elapsed = time.time() - start_time
        logger.error(f"Pipeline crashed: {e}")
        raise HTTPException(
            status_code=500,
            detail={
                "error": str(e),
                "capture_id": capture.capture_id,
                "processing_time_seconds": round(elapsed, 2),
            },
        )


# ━━━ Scraper Management ━━━

@router.post("/marketplaces/import")
async def import_existing_scraper(
    marketplace: str = Form(..., description="amazon | flipkart | myntra | ajio | meesho | ebay | <custom slug>"),
    url_template: str = Form(..., description="URL template with {id}, e.g. https://www.amazon.in/dp/{id}"),
    id_param_name: str = Form(default="id", description="asin | fsn | style_id | id"),
    id_regex: str = Form(default=r"[A-Za-z0-9_-]+"),
    domain: str | None = Form(default=None),
    python_file: UploadFile = File(..., description="Pre-built .py scraper that exposes scrape(target)"),
):
    """
    Register a pre-built scraper as a marketplace entry.

    Use this when you already have a working script with the right cookies /
    headers / API endpoints baked in. ScrapeGod will store it and the
    Marketplace tab will mark it READY for batch CSV uploads.

    The script SHOULD expose `scrape(target)` returning a dict/list — if it
    doesn't, the contract helpers (scrape_many, main) are auto-injected so
    the batch runner can still call it.
    """
    if not python_file.filename or not python_file.filename.endswith(".py"):
        raise HTTPException(status_code=400, detail="Upload must be a .py file")
    if "{id}" not in url_template:
        raise HTTPException(status_code=400, detail="url_template must contain {id} placeholder")

    raw_code = (await python_file.read()).decode("utf-8", errors="replace")

    # AST-validate so we don't store broken Python
    import ast as _ast
    try:
        _ast.parse(raw_code)
    except SyntaxError as e:
        raise HTTPException(status_code=400, detail=f"Python file has syntax errors: {e}")

    # Auto-inject scrape_many + main if missing (so /batch/start-csv works against this)
    from agents.code_generator import CodeGeneratorAgent
    from core.schemas import ScrapingStrategy as _Strat, ScrapingMethod as _SM, ScraperMode as _Mode, AntiDetectionLevel as _ADL

    capture_id = f"imported_{marketplace}_{int(time.time())}"
    safe_domain = (domain or marketplace).replace(".", "_")

    # Make a minimal strategy so post-process can run
    stub_strategy = _Strat(
        capture_id=capture_id,
        primary_method=_SM.DIRECT_HTTP,
        scraper_mode=_Mode.ONE_SHOT,
        anti_detection_level=_ADL.LOW,
        is_id_driven=True,
        id_param_name=id_param_name,
        id_url_template=url_template,
        id_regex=id_regex,
        marketplace=marketplace,
    )
    gen = CodeGeneratorAgent.__new__(CodeGeneratorAgent)
    patched_code = gen._post_process_code(raw_code, stub_strategy)

    from core.schemas import GeneratedScraper as _GS, CaptureAnalysis as _CA, AuthType, PaginationType, AntiDetectionLevel
    scraper_obj = _GS(
        capture_id=capture_id,
        code=patched_code,
        filename=f"scraper_{safe_domain}.py",
        dependencies=[],
        instructions=f"Imported pre-built scraper for {marketplace}. Use --target ID or --ids CSV.",
        confidence_score=0.95,
    )
    analysis_obj = _CA(
        capture_id=capture_id,
        target_domain=domain or f"{marketplace}.local",
        auth_type=AuthType.UNKNOWN,
        pagination_type=PaginationType.UNKNOWN,
        anti_detection_level=AntiDetectionLevel.LOW,
        is_id_driven=True,
        id_param_name=id_param_name,
        id_url_template=url_template,
        id_regex=id_regex,
        marketplace=marketplace,
    )

    _scraper_store.save(scraper_obj, analysis_obj, stub_strategy)
    logger.info(f"Imported scraper {capture_id} for marketplace={marketplace}")

    return {
        "ok": True,
        "capture_id": capture_id,
        "marketplace": marketplace,
        "url_template": url_template,
        "id_param_name": id_param_name,
        "filename": scraper_obj.filename,
        "contract_injected": "def scrape_many(" in patched_code and "def main(" in patched_code,
    }


@router.get("/scrapers")
async def list_scrapers():
    """List all saved scrapers."""
    return {"scrapers": _scraper_store.list_all()}


# ━━━ Marketplaces ━━━
# A "marketplace scraper" is a saved per-ID scraper for a recognized site
# (Amazon, Flipkart, Myntra, AJIO, Meesho, eBay, or a generic ID-driven site).
# Train once via the capture flow; then batch any CSV of IDs against it.

# Display metadata for the popup's Marketplace tab.
_MARKETPLACE_PRESETS = {
    "amazon":   {"label": "Amazon",   "color": "#ff9900", "example_id": "B09XYZ1234"},
    "flipkart": {"label": "Flipkart", "color": "#2874f0", "example_id": "MOBGTWCTUWE3KVRD"},
    "myntra":   {"label": "Myntra",   "color": "#ff3f6c", "example_id": "12345678"},
    "ajio":     {"label": "AJIO",     "color": "#1c1c1c", "example_id": "441234567"},
    "meesho":   {"label": "Meesho",   "color": "#9d2ab3", "example_id": "abc123def"},
    "ebay":     {"label": "eBay",     "color": "#e53238", "example_id": "123456789012"},
    "generic":  {"label": "Generic",  "color": "#76b900", "example_id": ""},
}


@router.get("/marketplaces")
async def list_marketplaces():
    """
    List all marketplaces. For each, indicate whether a scraper has been
    trained, and if so, the capture_id + URL template needed to run a batch.

    Response:
      [
        {marketplace, label, color, trained: bool, capture_id?, id_url_template?,
         id_param_name?, id_regex?, example_id, domain?, generated_at?}
      ]
    """
    trained = {e["marketplace"]: e for e in _scraper_store.list_marketplaces()}

    rows = []
    # 1. Known marketplaces — always included, with status
    for slug, preset in _MARKETPLACE_PRESETS.items():
        if slug == "generic":
            continue  # handled below if any "generic" scrapers exist
        entry = trained.get(slug)
        rows.append({
            "marketplace": slug,
            "label": preset["label"],
            "color": preset["color"],
            "example_id": preset["example_id"],
            "trained": entry is not None,
            "capture_id": entry["capture_id"] if entry else None,
            "id_url_template": entry["id_url_template"] if entry else None,
            "id_param_name": entry["id_param_name"] if entry else None,
            "id_regex": entry["id_regex"] if entry else None,
            "domain": entry["domain"] if entry else None,
            "generated_at": entry["generated_at"] if entry else None,
        })
    # 2. Any generic ID-driven scrapers (custom domains)
    for slug, entry in trained.items():
        if slug == "generic" or slug not in _MARKETPLACE_PRESETS:
            preset = _MARKETPLACE_PRESETS["generic"]
            rows.append({
                "marketplace": slug,
                "label": entry["domain"] or "Generic",
                "color": preset["color"],
                "example_id": preset["example_id"],
                "trained": True,
                "capture_id": entry["capture_id"],
                "id_url_template": entry["id_url_template"],
                "id_param_name": entry["id_param_name"],
                "id_regex": entry["id_regex"],
                "domain": entry["domain"],
                "generated_at": entry["generated_at"],
            })
    return {"marketplaces": rows}


@router.get("/scrapers/{capture_id}", response_model=GeneratedScraper)
async def get_scraper(capture_id: str):
    """Get a specific saved scraper by capture ID."""
    scraper = _scraper_store.load(capture_id)
    if not scraper:
        raise HTTPException(status_code=404, detail="Scraper not found")
    return scraper


# ━━━ Run Scraper ━━━

@router.post("/scrapers/{capture_id}/test")
async def test_scraper(capture_id: str, target: str | None = Query(default=None)):
    """
    Dry-run a saved scraper against ONE target and return the result inline.
    Used by the popup to confirm a freshly-built scraper actually works.

    Without ?target=, uses the captured page's default URL.
    """
    scraper_dir = _scraper_store.base_dir / capture_id
    if not scraper_dir.exists():
        raise HTTPException(status_code=404, detail="Scraper not found")

    py_files = list(scraper_dir.glob("scraper_*.py"))
    if not py_files:
        raise HTTPException(status_code=404, detail="No scraper script found")

    script_path = py_files[0]
    cmd = [sys.executable, script_path.name, "--format", "json"]
    if target:
        cmd += ["--target", target]

    try:
        result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=90,
            cwd=str(scraper_dir),
        )
        # Parse the trailing JSON summary line from main()
        summary: dict = {}
        for line in reversed((result.stdout or "").splitlines()):
            line = line.strip()
            if line.startswith("{") and line.endswith("}"):
                try:
                    summary = json.loads(line)
                    break
                except Exception:
                    pass

        # Find the JSON output file
        output_data = None
        if summary.get("output"):
            out_file = scraper_dir / (summary["output"] + ".json")
            if out_file.exists():
                try:
                    output_data = json.loads(out_file.read_text(encoding="utf-8"))
                except Exception:
                    pass

        # Quality signal: how many fields came back from the first row
        sample = None
        fields_extracted = 0
        if isinstance(output_data, list) and output_data:
            sample = output_data[0]
            if isinstance(sample, dict):
                fields_extracted = sum(
                    1 for k, v in sample.items()
                    if not k.startswith("_") and v not in (None, "", [], {})
                )

        ok = (result.returncode == 0) and (summary.get("ok", 0) > 0)
        return {
            "ok": ok,
            "return_code": result.returncode,
            "target": target,
            "fields_extracted": fields_extracted,
            "summary": summary,
            "sample": sample,
            "stdout_tail": (result.stdout or "")[-1500:],
            "stderr_tail": (result.stderr or "")[-1500:],
        }
    except subprocess.TimeoutExpired:
        return {"ok": False, "error": "test timed out after 90s"}
    except Exception as e:
        return {"ok": False, "error": str(e)}


@router.post("/scrapers/{capture_id}/run")
async def run_scraper(
    capture_id: str,
    target: str | None = Query(default=None, description="Optional ID or URL to scrape (uses the scraper's --target flag)"),
    ids: str | None = Query(default=None, description="Comma-separated IDs/URLs (uses --ids)"),
):
    """
    Execute a saved scraper and return its output.
    Runs the Python script in a subprocess with a timeout.

    Optional query params:
      - target=B09XYZ1234     → scrape one ID (calls the script with --target)
      - ids=B09A,B09B,B09C    → scrape many (calls the script with --ids)
    """
    scraper_dir = _scraper_store.base_dir / capture_id
    if not scraper_dir.exists():
        raise HTTPException(status_code=404, detail="Scraper not found")

    # Find the .py file
    py_files = list(scraper_dir.glob("scraper_*.py"))
    if not py_files:
        raise HTTPException(status_code=404, detail="No scraper script found")

    script_path = py_files[0]
    logger.info(f"Running scraper: {script_path} (target={target}, ids={ids})")

    cmd = [sys.executable, script_path.name]
    if target:
        cmd += ["--target", target]
    if ids:
        cmd += ["--ids", ids]

    try:
        result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=120,  # 2 minute timeout
            cwd=str(scraper_dir),
        )

        # Find output files (JSON/CSV)
        output_files = list(scraper_dir.glob("*.json"))
        output_files += list(scraper_dir.glob("*.csv"))
        # Exclude metadata.json
        output_files = [f for f in output_files if f.name != "metadata.json"]

        output_data = None
        output_file = None
        if output_files:
            output_file = output_files[0].name
            try:
                with open(output_files[0]) as f:
                    if output_files[0].suffix == ".json":
                        output_data = json.load(f)
                    else:
                        output_data = f.read()
            except Exception:
                pass

        return {
            "success": result.returncode == 0,
            "stdout": result.stdout[-2000:] if result.stdout else "",
            "stderr": result.stderr[-1000:] if result.stderr else "",
            "return_code": result.returncode,
            "output_file": output_file,
            "output_data": output_data,
        }

    except subprocess.TimeoutExpired:
        return {
            "success": False,
            "stdout": "",
            "stderr": "Scraper timed out after 120 seconds",
            "return_code": -1,
            "output_file": None,
            "output_data": None,
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


# ━━━ Convert / Download Results ━━━

@router.get("/scrapers/{capture_id}/results")
async def get_results(
    capture_id: str,
    format: str = Query(default="json", description="Output format: json or csv"),
):
    """
    Get scraper results in JSON or CSV format.
    Automatically finds the output file from a scraper run.
    """
    scraper_dir = _scraper_store.base_dir / capture_id
    if not scraper_dir.exists():
        raise HTTPException(status_code=404, detail="Scraper not found")

    # Find JSON output files (exclude metadata.json)
    json_files = [
        f for f in scraper_dir.glob("*.json")
        if f.name != "metadata.json"
    ]

    if not json_files:
        raise HTTPException(
            status_code=404,
            detail="No results found. Run the scraper first."
        )

    result_file = json_files[0]

    with open(result_file, "r", encoding="utf-8") as f:
        data = json.load(f)

    # Get the products/items list
    items = []
    if isinstance(data, list):
        items = data
    elif isinstance(data, dict):
        # Look for common list keys
        for key in ["products", "items", "data", "results"]:
            if key in data and isinstance(data[key], list):
                items = data[key]
                break
        if not items:
            items = [data]

    if format.lower() == "csv":
        # Convert to CSV
        if not items:
            raise HTTPException(status_code=404, detail="No data to convert")

        # Get all unique keys from all items
        all_keys = []
        for item in items:
            for k in item.keys():
                if k not in all_keys:
                    all_keys.append(k)

        output = io.StringIO()
        writer = csv.DictWriter(output, fieldnames=all_keys)
        writer.writeheader()
        for item in items:
            writer.writerow(item)

        csv_content = output.getvalue()

        # Also save CSV to disk
        csv_filename = f"{result_file.stem}.csv"
        csv_path = scraper_dir / csv_filename
        with open(csv_path, "w", encoding="utf-8") as f:
            f.write(csv_content)

        return StreamingResponse(
            io.BytesIO(csv_content.encode("utf-8")),
            media_type="text/csv",
            headers={
                "Content-Disposition": f'attachment; filename="{result_file.stem}.csv"'
            },
        )
    else:
        return data

