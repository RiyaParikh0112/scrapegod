"""
ScrapeGod LangGraph State
━━━━━━━━━━━━━━━━━━━━━━━━━
TypedDict state definition for LangGraph.
This is separate from the Pydantic PipelineState because LangGraph
requires TypedDict for its state graph.
"""

from __future__ import annotations

from typing import TypedDict, Annotated
from operator import add

from core.schemas import (
    NetworkCapture,
    IntentAnalysis,
    CaptureAnalysis,
    RAGContext,
    ScrapingStrategy,
    GeneratedScraper,
    DebugResult,
    AgentStatus,
)


class GraphState(TypedDict, total=False):
    """
    LangGraph state container.
    Each key maps to an agent's output.
    'total=False' makes all keys optional.
    """
    # Input (always present)
    network_capture: NetworkCapture

    # Agent outputs (populated as pipeline progresses)
    intent_analysis: IntentAnalysis | None
    capture_analysis: CaptureAnalysis | None
    rag_context: RAGContext | None
    scraping_strategy: ScrapingStrategy | None
    generated_scraper: GeneratedScraper | None
    debug_result: DebugResult | None

    # Pipeline control
    current_agent: str
    agent_statuses: dict[str, AgentStatus]
    errors: Annotated[list[str], add] # Errors accumulate via add reducer
    debug_attempts: int

    # Detected ID pattern (ASIN, FSN, Myntra style_id, …). Optional.
    _id_pattern: dict | None
