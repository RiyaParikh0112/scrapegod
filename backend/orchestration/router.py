"""
ScrapeGod Router
━━━━━━━━━━━━━━━━
Decision routing logic for the LangGraph pipeline.
Pure functions that examine state and return routing decisions.
"""

from __future__ import annotations

from core.config import settings
from core.schemas import AgentStatus
from core.state import GraphState


def should_debug(state: GraphState) -> bool:
    """
    Decide if we should enter the debug loop.

    Returns True if:
    - Debugger is enabled in config
    - Debug attempts haven't exceeded max retries
    - There are validation errors to fix
    """
    if not settings.agent.enable_debugger:
        return False

    debug_attempts = state.get("debug_attempts", 0)
    if debug_attempts >= settings.agent.max_debug_retries:
        return False

    # Check if validator failed
    validator_status = state.get("agent_statuses", {}).get("validator")
    if validator_status != AgentStatus.FAILED:
        return False

    # Check if there are errors to debug
    errors = state.get("errors", [])
    if not errors:
        return False

    return True


def should_store_to_rag(state: GraphState) -> bool:
    """
    Decide if we should store the result in RAG.

    Returns True if:
    - RAG is enabled
    - We have a generated scraper
    - Validation passed (or we're storing for reference anyway)
    """
    if not settings.agent.enable_rag:
        return False

    scraper = state.get("generated_scraper")
    if not scraper:
        return False

    # Only store successful scrapers
    validator_status = state.get("agent_statuses", {}).get("validator")
    return validator_status == AgentStatus.SUCCESS


def determine_pipeline_status(state: GraphState) -> str:
    """
    Determine the final pipeline status.

    Returns: "success", "partial", or "failed"
    """
    statuses = state.get("agent_statuses", {})

    # Check critical agents
    critical = {"capture_analyzer", "strategy_planner", "code_generator"}
    critical_failed = any(
        statuses.get(a) == AgentStatus.FAILED for a in critical
    )

    if critical_failed:
        return "failed"

    validator_ok = statuses.get("validator") == AgentStatus.SUCCESS
    has_scraper = state.get("generated_scraper") is not None

    if has_scraper and validator_ok:
        return "success"
    elif has_scraper:
        return "partial"
    else:
        return "failed"
