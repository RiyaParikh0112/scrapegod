"""
CaptureAnalyzer Agent
━━━━━━━━━━━━━━━━━━━━━
Analyzes network captures from the Chrome Extension.
Identifies: auth type, pagination, data endpoints, anti-detection needs.

Input:  NetworkCapture (from extension)
Output: CaptureAnalysis (structured understanding)
"""

from __future__ import annotations

import json
import logging

from agents.base import BaseAgent
from core.llm_client import LLMClient
from core.schemas import (
    CaptureAnalysis,
    CapturedHeader,
    CapturedRequest,
    IntentAnalysis,
    NetworkCapture,
)
from core.state import GraphState

logger = logging.getLogger("scrapegod.agents.capture_analyzer")


class CaptureAnalyzerAgent(BaseAgent):
    """Understands network captures and identifies patterns."""

    def __init__(self, llm_client: LLMClient | None = None):
        super().__init__(name="capture_analyzer", llm_client=llm_client)

    async def execute(self, state: GraphState) -> dict:
        """
        Analyze the network capture and produce a CaptureAnalysis.
        Uses intent_analysis (if available) to focus on relevant requests only.
        """
        capture: NetworkCapture = state["network_capture"]
        intent_analysis: IntentAnalysis | None = state.get("intent_analysis")

        filtered_requests = self._get_filtered_requests(capture, intent_analysis)
        capture_summary = self._build_capture_summary(capture, filtered_requests)

        intent_context = ""
        if intent_analysis:
            intent_context = (
                f"\n\nUSER'S GOAL: {intent_analysis.intent_summary}\n"
                f"INTENT TYPE: {intent_analysis.intent_type}\n"
                f"EXPECTED DATA FIELDS: {', '.join(intent_analysis.data_fields_expected) or 'Not specified'}\n"
                f"MULTI-STEP FLOW: {'Yes — steps: ' + ' → '.join(intent_analysis.flow_steps) if intent_analysis.multi_step_flow else 'No'}\n"
            )

        prompt = self.build_prompt(
            target_url=capture.target_url,
            target_domain=capture.target_domain,
            num_requests=len(capture.requests),
            num_relevant=len(filtered_requests),
            capture_summary=capture_summary,
            user_notes=capture.user_notes or "No user notes provided",
            target_data=capture.target_data_description or "Not specified",
            intent_context=intent_context,
        )

        analysis = await self.llm.generate(
            agent_name=self.name,
            prompt=prompt,
            response_model=CaptureAnalysis,
            system_prompt=(
                "You are an expert network traffic analyzer. "
                "Analyze HTTP captures to identify authentication, "
                "pagination, data endpoints, and anti-detection needs. "
                "Focus on requests that are RELEVANT to the user's goal. "
                "If the user wants a live/continuous scraper, note which endpoints "
                "can be polled repeatedly for fresh data. "
                "If the site requires login or multi-step flows, identify that clearly. "
                "Be precise and specific in your analysis."
            ),
        )

        analysis.capture_id = capture.capture_id
        analysis.target_domain = capture.target_domain

        if intent_analysis:
            analysis.intent_summary = intent_analysis.intent_summary
            analysis.is_multi_step = intent_analysis.multi_step_flow
            analysis.flow_steps = intent_analysis.flow_steps

        # Propagate ID-pattern info detected in the pre-filter node
        id_pattern = state.get("_id_pattern")
        if id_pattern:
            analysis.is_id_driven = True
            analysis.id_param_name = id_pattern.get("id_param_name")
            analysis.id_url_template = id_pattern.get("url_template")
            analysis.id_regex = id_pattern.get("id_regex")
            analysis.marketplace = id_pattern.get("marketplace")

        logger.info(
            f"Analysis complete: auth={analysis.auth_type.value}, "
            f"pagination={analysis.pagination_type.value}, "
            f"endpoints={len(analysis.data_endpoints)}, "
            f"multi_step={analysis.is_multi_step}, "
            f"confidence={analysis.confidence_score:.2f}"
        )

        return {"capture_analysis": analysis}

    def _get_filtered_requests(
        self,
        capture: NetworkCapture,
        intent_analysis: IntentAnalysis | None,
    ) -> list[tuple[int, CapturedRequest]]:
        # Hard cap on what we hand the LLM (token budget).
        # Pre-filter + intent should already have trimmed; this is a final safety net.
        MAX_TO_LLM = 60

        if intent_analysis and intent_analysis.filtered_request_indices:
            filtered: list[tuple[int, CapturedRequest]] = []
            for idx in intent_analysis.filtered_request_indices:
                if 0 <= idx < len(capture.requests):
                    filtered.append((idx, capture.requests[idx]))
            return filtered[:MAX_TO_LLM]

        # Fallback: no pre-filter ran — use everything up to the cap.
        return list(enumerate(capture.requests))[:MAX_TO_LLM]

    def _build_capture_summary(
        self,
        capture: NetworkCapture,
        filtered_requests: list[tuple[int, CapturedRequest]] | None = None,
    ) -> str:
        """
        Build a concise summary of the capture for the prompt.
        Uses filtered requests when available to reduce noise.
        """
        lines = []

        if filtered_requests is None:
            filtered_requests = list(enumerate(capture.requests))[:60]

        lines.append(f"=== CAPTURED REQUESTS ({len(capture.requests)} total, showing {len(filtered_requests)} relevant) ===")
        for orig_idx, req in filtered_requests:
            lines.append(f"\n--- Request [{orig_idx}] ---")
            lines.append(f"URL: {req.url}")
            lines.append(f"Method: {req.method}")
            if req.content_type:
                lines.append(f"Content-Type: {req.content_type}")

            important_headers = [
                h for h in req.headers
                if h.name.lower() in {
                    "authorization", "cookie", "x-api-key",
                    "x-csrf-token", "x-requested-with",
                    "content-type", "accept", "referer",
                }
            ]
            if important_headers:
                lines.append("Key Headers:")
                for h in important_headers:
                    val = h.value[:100] + "..." if len(h.value) > 100 else h.value
                    lines.append(f" {h.name}: {val}")

            if req.body:
                body_preview = req.body[:300]
                lines.append(f"Body: {body_preview}")

        if capture.responses:
            lines.append(f"\n=== RESPONSES ({len(capture.responses)} total) ===")
            for i, resp in enumerate(capture.responses[:10]):
                lines.append(f"Response {i+1}: status={resp.status_code}")
                if resp.content_type:
                    lines.append(f" Content-Type: {resp.content_type}")
                if resp.body_preview:
                    preview = resp.body_preview[:500]
                    lines.append(f" Body preview: {preview}")

        if capture.cookies:
            lines.append(f"\n=== COOKIES ({len(capture.cookies)}) ===")
            for c in capture.cookies[:10]:
                lines.append(f" {c.name} (domain={c.domain}, secure={c.secure})")

        return "\n".join(lines)
