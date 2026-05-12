"""
IntentAnalyzer Agent
━━━━━━━━━━━━━━━━━━━
First agent in the pipeline. Understands the user's GOAL and intelligently
filters network captures to only relevant requests.

This is the key differentiator: instead of sending 200+ requests to the LLM,
we send only the 10-20 that actually matter for the user's intent.

Input: NetworkCapture (with scraping_intent field)
Output: IntentAnalysis (filtered requests + intent understanding)
"""

from __future__ import annotations

import json
import logging
import re

from agents.base import BaseAgent
from core.llm_client import LLMClient
from core.schemas import (
    IntentAnalysis,
    NetworkCapture,
    CapturedRequest,
)
from core.state import GraphState

logger = logging.getLogger("scrapegod.agents.intent_analyzer")


class IntentAnalyzerAgent(BaseAgent):
    """Understands user intent and filters network captures to relevant requests."""

    def __init__(self, llm_client: LLMClient | None = None):
        super().__init__(name="intent_analyzer", llm_client=llm_client)

    async def execute(self, state: GraphState) -> dict:
        capture: NetworkCapture = state["network_capture"]

        intent = capture.scraping_intent or capture.target_data_description or ""
        if not intent:
            logger.info("No scraping intent provided — passing all requests through")
            return {
                "intent_analysis": IntentAnalysis(
                    capture_id=capture.capture_id,
                    intent_summary="No specific intent — extract all available data",
                    intent_type="data_extraction",
                    relevant_keywords=[],
                    irrelevant_url_patterns=[],
                    filtered_request_indices=list(range(len(capture.requests))),
                    data_fields_expected=[],
                    multi_step_flow=False,
                    flow_steps=[],
                    confidence_score=0.3,
                ),
            }

        request_summaries = self._build_request_summaries(capture.requests)

        prompt = self.build_prompt(
            target_url=capture.target_url,
            target_domain=capture.target_domain,
            scraping_intent=intent,
            user_notes=capture.user_notes or "None",
            total_requests=len(capture.requests),
            request_summaries=request_summaries,
        )

        intent_result = await self.llm.generate(
            agent_name=self.name,
            prompt=prompt,
            response_model=IntentAnalysis,
            system_prompt=(
                "You are an expert at understanding web scraping goals and identifying "
                "which HTTP requests are relevant to that goal. "
                "Given a user's intent and a list of captured network requests, "
                "identify ONLY the requests that contain data the user cares about. "
                "Filter out analytics, ads, static assets, and noise. "
                "Be generous — if unsure, include it. Better to include 5 extra than miss the key one."
            ),
        )

        intent_result.capture_id = capture.capture_id

        if not intent_result.filtered_request_indices:
            all_indices = list(range(len(capture.requests)))
            intent_result.filtered_request_indices = all_indices
            logger.warning("IntentAnalyzer returned no filtered indices — using all requests")

        logger.info(
            f"Intent analysis: type={intent_result.intent_type}, "
            f"filtered {len(intent_result.filtered_request_indices)}/{len(capture.requests)} requests, "
            f"multi_step={intent_result.multi_step_flow}, "
            f"fields={intent_result.data_fields_expected}, "
            f"confidence={intent_result.confidence_score:.2f}"
        )

        return {"intent_analysis": intent_result}

    def _build_request_summaries(self, requests: list[CapturedRequest]) -> str:
        lines = []
        for i, req in enumerate(requests):
            entry = f"[{i}] {req.method} {req.url}"
            if req.content_type:
                entry += f"  (content-type: {req.content_type})"
            important_headers = [
                h for h in req.headers
                if h.name.lower() in {
                    "authorization", "cookie", "x-api-key",
                    "x-csrf-token", "content-type", "accept",
                }
            ]
            if important_headers:
                header_names = [h.name for h in important_headers[:3]]
                entry += f"  headers: {', '.join(header_names)}"
            if req.body:
                body_preview = req.body[:200]
                entry += f"  body: {body_preview}"
            lines.append(entry)
        return "\n".join(lines)
