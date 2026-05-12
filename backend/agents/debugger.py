"""
Debugger Agent
━━━━━━━━━━━━━━
Self-healing loop: takes error + code → suggests/applies fixes.
Limited to N retries (configurable) before recommending fallback.

Input:  DebugRequest (code, error, context)
Output: DebugResult (fixed code, explanation)
"""

from __future__ import annotations

import logging

from agents.base import BaseAgent
from core.llm_client import LLMClient
from core.schemas import (
    DebugRequest,
    DebugResult,
    GeneratedScraper,
)
from core.state import GraphState
from core.config import settings

logger = logging.getLogger("scrapegod.agents.debugger")


class DebuggerAgent(BaseAgent):
    """Takes failing scraper code + error and produces a fix."""

    def __init__(self, llm_client: LLMClient | None = None):
        super().__init__(name="debugger", llm_client=llm_client)

    async def execute(self, state: GraphState) -> dict:
        """
        Debug the failing scraper code.
        This is called from the orchestration layer when validation fails.
        """
        debug_req = state.get("_debug_request")
        if not debug_req:
            # Build debug request from state
            scraper: GeneratedScraper | None = state.get("generated_scraper")
            errors = state.get("errors", [])
            if not scraper or not errors:
                return {
                    "errors": ["DebuggerAgent called without error context"],
                }
            debug_req = DebugRequest(
                capture_id=scraper.capture_id,
                code=scraper.code,
                error_message=errors[-1] if errors else "Unknown error",
                attempt_number=state.get("debug_attempts", 0) + 1,
            )

        prompt = self.build_prompt(
            code=debug_req.code,
            error_message=debug_req.error_message,
            error_type=debug_req.error_type or "Unknown",
            attempt_number=debug_req.attempt_number,
            context=debug_req.context or "No additional context",
        )

        result = await self.llm.generate(
            agent_name=self.name,
            prompt=prompt,
            response_model=DebugResult,
            system_prompt=(
                "You are an expert Python debugger. "
                "Analyze the error, identify the root cause, and fix the code. "
                "Return the COMPLETE fixed code, not just the changed lines. "
                "Be specific about what you changed and why."
            ),
        )

        result.capture_id = debug_req.capture_id

        # Check if we should suggest fallback
        max_retries = settings.agent.max_debug_retries
        if debug_req.attempt_number >= max_retries:
            result.suggest_fallback = True
            result.should_retry = False
            logger.warning(
                f"Max debug retries ({max_retries}) reached. "
                f"Suggesting fallback method."
            )

        # Update the generated scraper with fixed code
        current_scraper = state.get("generated_scraper")
        updated_scraper = None
        if current_scraper and result.should_retry:
            updated_scraper = current_scraper.model_copy(
                update={"code": result.fixed_code}
            )

        logger.info(
            f"Debug result: retry={result.should_retry}, "
            f"fallback={result.suggest_fallback}, "
            f"changes={len(result.changes_made)}"
        )

        return {
            "debug_result": result,
            "debug_attempts": debug_req.attempt_number,
            **({"generated_scraper": updated_scraper} if updated_scraper else {}),
        }
