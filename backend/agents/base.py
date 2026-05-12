"""
ScrapeGod Base Agent
━━━━━━━━━━━━━━━━━━━━
Abstract base class that all agents implement.
Ensures consistent interface and makes agents swappable.

Every agent:
1. Has a name (used for model resolution)
2. Loads its prompt template from prompts/ directory
3. Implements execute() which takes state and returns updated state
4. Can be used as a LangGraph node (via __call__)
"""

from __future__ import annotations

import logging
from abc import ABC, abstractmethod
from pathlib import Path
from typing import Any

from core.llm_client import LLMClient
from core.state import GraphState

logger = logging.getLogger("scrapegod.agents")

# Resolve prompts directory relative to this file
PROMPTS_DIR = Path(__file__).parent.parent / "prompts"


class BaseAgent(ABC):
    """
    Abstract base agent. All ScrapeGod agents inherit from this.

    Subclasses must implement:
        - execute(state: GraphState) -> dict
    """

    def __init__(self, name: str, llm_client: LLMClient | None = None):
        """
        Args:
            name: Agent identifier (must match config and prompt file names)
            llm_client: Shared LLM client instance (created if not provided)
        """
        self.name = name
        self.llm = llm_client or LLMClient()
        self._prompt_template: str | None = None
        logger.info(f"Agent '{self.name}' initialized")

    @property
    def prompt_template(self) -> str:
        """Lazily load the prompt template from the prompts/ directory."""
        if self._prompt_template is None:
            prompt_path = PROMPTS_DIR / f"{self.name}.txt"
            if prompt_path.exists():
                self._prompt_template = prompt_path.read_text(encoding="utf-8")
                logger.debug(f"Loaded prompt template from {prompt_path}")
            else:
                logger.warning(
                    f"No prompt template found at {prompt_path}, "
                    f"using empty template"
                )
                self._prompt_template = ""
        return self._prompt_template

    def build_prompt(self, **kwargs: Any) -> str:
        """
        Build the final prompt by formatting the template with kwargs.
        Simple str.format() — keeps it compatible with small models.
        """
        template = self.prompt_template
        if not template:
            return str(kwargs)

        try:
            return template.format(**kwargs)
        except KeyError as e:
            logger.warning(f"Missing prompt variable: {e}, using raw kwargs")
            return template + "\n\n" + str(kwargs)

    @abstractmethod
    async def execute(self, state: GraphState) -> dict:
        """
        Execute the agent's logic.

        Args:
            state: Current LangGraph state

        Returns:
            Dict of state updates (merged into GraphState)
        """
        ...

    async def __call__(self, state: GraphState) -> dict:
        """
        LangGraph node interface.
        Wraps execute() with logging and error handling.
        """
        from core.schemas import AgentStatus

        logger.info(f"▶ Agent '{self.name}' starting")

        try:
            result = await self.execute(state)
            result.setdefault("agent_statuses", {})
            result["agent_statuses"][self.name] = AgentStatus.SUCCESS
            result["current_agent"] = self.name
            logger.info(f"✓ Agent '{self.name}' completed successfully")
            return result

        except Exception as e:
            logger.error(f"✗ Agent '{self.name}' failed: {e}")
            return {
                "current_agent": self.name,
                "agent_statuses": {self.name: AgentStatus.FAILED},
                "errors": [f"[{self.name}] {str(e)}"],
            }
