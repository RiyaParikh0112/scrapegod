"""
ScrapeGod LLM Client — backward-compatible shim.
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
The real implementation is now in core/llm_router.py.
All agents still import `from core.llm_client import LLMClient` — this shim
makes that work without touching any agent code.
"""

from core.llm_router import LLMRouter as LLMClient, LLMRouterError as LLMClientError

__all__ = ["LLMClient", "LLMClientError"]
