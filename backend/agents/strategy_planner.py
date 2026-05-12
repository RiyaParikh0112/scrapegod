"""
StrategyPlanner Agent
━━━━━━━━━━━━━━━━━━━━━
Decides the best scraping approach based on the capture analysis.
Uses RAG context from similar past scrapers to inform decisions.

Input:  CaptureAnalysis + RAGContext
Output: ScrapingStrategy
"""

from __future__ import annotations

import json
import logging

from agents.base import BaseAgent
from core.llm_client import LLMClient
from core.schemas import (
    CaptureAnalysis,
    IntentAnalysis,
    NetworkCapture,
    OutputFormat,
    RAGContext,
    ScrapingStrategy,
    AntiDetectionLevel,
    ScrapingMethod,
    ScraperMode,
)
from core.state import GraphState

logger = logging.getLogger("scrapegod.agents.strategy_planner")


class StrategyPlannerAgent(BaseAgent):
    """Decides the best scraping approach."""

    def __init__(self, llm_client: LLMClient | None = None):
        super().__init__(name="strategy_planner", llm_client=llm_client)

    async def execute(self, state: GraphState) -> dict:
        """
        Plan the scraping strategy based on analysis, intent, and RAG context.
        """
        analysis: CaptureAnalysis | None = state.get("capture_analysis")
        if analysis is None:
            raise ValueError("Cannot plan strategy — capture analysis is missing (upstream agent failed)")
        rag_context: RAGContext | None = state.get("rag_context")
        intent_analysis: IntentAnalysis | None = state.get("intent_analysis")
        capture: NetworkCapture = state["network_capture"]

        analysis_summary = self._build_analysis_summary(analysis)
        rag_summary = self._build_rag_summary(rag_context)
        intent_summary = self._build_intent_summary(intent_analysis)

        output_format = capture.output_format.value if capture.output_format else "json"
        scraper_mode = capture.scraper_mode.value if capture.scraper_mode else "one_shot"
        schedule_interval = capture.schedule_interval_seconds

        # The Chrome extension popup encodes the user's choice as a tag inside
        # user_notes (e.g. "[MODE: BUILD REUSABLE SCRAPER ENGINE]").  Honor it
        # so the generated scraper actually matches what the user clicked.
        notes_upper = (capture.user_notes or "").upper()
        if "[MODE: BUILD REUSABLE SCRAPER ENGINE]" in notes_upper or "BUILD SCRAPER ENGINE" in notes_upper:
            scraper_mode = "live"
        if "[MODE: QUICK ONE-TIME SCRAPE → CSV]" in notes_upper or "OUTPUT AS CSV" in notes_upper:
            output_format = "csv"
        elif "[MODE: QUICK ONE-TIME SCRAPE → JSON]" in notes_upper or "OUTPUT AS JSON" in notes_upper:
            output_format = "json"

        prompt = self.build_prompt(
            target_domain=analysis.target_domain,
            auth_type=analysis.auth_type.value,
            pagination_type=analysis.pagination_type.value,
            anti_detection_level=analysis.anti_detection_level.value,
            num_data_endpoints=len(analysis.data_endpoints),
            response_format=analysis.response_format or "unknown",
            analysis_summary=analysis_summary,
            rag_context=rag_summary,
            has_rate_limiting=analysis.has_rate_limiting,
            intent_summary=intent_summary,
            output_format=output_format,
            scraper_mode=scraper_mode,
            schedule_interval=schedule_interval or 300,
            is_multi_step=analysis.is_multi_step,
            flow_steps=" → ".join(analysis.flow_steps) if analysis.flow_steps else "None",
        )

        strategy = await self.llm.generate(
            agent_name=self.name,
            prompt=prompt,
            response_model=ScrapingStrategy,
            system_prompt=(
                "You are an expert web scraping strategist. "
                "Choose the simplest approach that will work reliably. "
                "Prefer Direct HTTP > curl_cffi > Playwright. "
                "Only escalate when necessary (e.g., heavy JS rendering, "
                "bot detection, or complex auth flows).\n\n"
                "IMPORTANT CONSIDERATIONS:\n"
                "- If the user wants a LIVE scraper, the code must support "
                "continuous polling with --watch mode\n"
                "- If multi-step flow (login→search→results), plan session management\n"
                "- Choose output format based on user preference (csv, json, sqlite)\n"
                "- For big sites with anti-detection, prefer curl_cffi or Playwright"
            ),
        )

        strategy.capture_id = analysis.capture_id

        if not strategy.target_endpoints and analysis.data_endpoints:
            strategy.target_endpoints = [
                ep.url for ep in analysis.data_endpoints
                if ep.is_data_endpoint
            ]

        strategy.output_format = output_format
        strategy.scraper_mode = ScraperMode(scraper_mode)
        strategy.schedule_interval_seconds = schedule_interval
        strategy.is_multi_step = analysis.is_multi_step
        strategy.flow_steps = analysis.flow_steps

        if strategy.is_multi_step and not strategy.session_management:
            if analysis.auth_type.value in ("cookie", "session"):
                strategy.session_management = "cookie_jar"
            elif analysis.auth_type.value == "bearer_token":
                strategy.session_management = "token_refresh"
            else:
                strategy.session_management = "browser_session"

        # Forward detected ID pattern (ASIN/FSN/Myntra/…) to the code generator
        if analysis.is_id_driven:
            strategy.is_id_driven = True
            strategy.id_param_name = analysis.id_param_name
            strategy.id_url_template = analysis.id_url_template
            strategy.id_regex = analysis.id_regex
            strategy.marketplace = analysis.marketplace

        logger.info(
            f"Strategy planned: method={strategy.primary_method.value}, "
            f"fallback={strategy.fallback_method}, "
            f"mode={strategy.scraper_mode.value}, "
            f"output={strategy.output_format}, "
            f"packages={strategy.required_packages}, "
            f"multi_step={strategy.is_multi_step}, "
            f"confidence={strategy.confidence_score:.2f}"
        )

        return {"scraping_strategy": strategy}

    def _build_intent_summary(self, intent_analysis: IntentAnalysis | None) -> str:
        if not intent_analysis:
            return "No specific intent — general data extraction."
        lines = [
            f"Goal: {intent_analysis.intent_summary}",
            f"Type: {intent_analysis.intent_type}",
            f"Expected fields: {', '.join(intent_analysis.data_fields_expected) or 'Not specified'}",
        ]
        if intent_analysis.multi_step_flow:
            lines.append(f"Multi-step flow: {' → '.join(intent_analysis.flow_steps)}")
        return "\n".join(lines)

    def _build_analysis_summary(self, analysis: CaptureAnalysis) -> str:
        """Summarize the capture analysis for the prompt."""
        lines = [
            f"Domain: {analysis.target_domain}",
            f"Auth: {analysis.auth_type.value}",
            f"  Details: {analysis.auth_details or 'N/A'}",
            f"Pagination: {analysis.pagination_type.value}",
            f"  Details: {analysis.pagination_details or 'N/A'}",
            f"Anti-Detection: {analysis.anti_detection_level.value}",
            f"  Notes: {analysis.anti_detection_notes or 'N/A'}",
            f"Rate Limiting: {analysis.has_rate_limiting}",
            f"Response Format: {analysis.response_format or 'unknown'}",
            f"Data Structure: {analysis.data_structure_preview or 'N/A'}",
            f"\nData Endpoints ({len(analysis.data_endpoints)}):",
        ]
        for ep in analysis.data_endpoints:
            lines.append(f"  - {ep.method} {ep.url}")
            if ep.notes:
                lines.append(f"    Notes: {ep.notes}")

        return "\n".join(lines)

    def _build_rag_summary(self, rag_context: RAGContext | None) -> str:
        """Summarize RAG results for the prompt."""
        if not rag_context or not rag_context.similar_scrapers:
            return "No similar past scrapers found."

        lines = [
            f"Found {len(rag_context.similar_scrapers)} similar scrapers "
            f"(avg score: {rag_context.retrieval_score:.2f}):"
        ]
        for doc in rag_context.similar_scrapers:
            lines.append(f"\n--- Similar scraper for {doc.domain} ---")
            lines.append(f"Strategy: {doc.strategy_used.value}")
            lines.append(f"Auth: {doc.auth_type.value}")
            lines.append(f"Success: {doc.was_successful}")
            # Show first 500 chars of code
            code_preview = doc.code[:500] + "..." if len(doc.code) > 500 else doc.code
            lines.append(f"Code:\n{code_preview}")

        return "\n".join(lines)
