"""
ScrapeGod RAG Retriever Tool
━━━━━━━━━━━━━━━━━━━━━━━━━━━━
Retrieves similar past scrapers from the vector store.
Used by StrategyPlanner and CodeGenerator to inform decisions.
"""

from __future__ import annotations

import logging

from core.config import settings
from core.schemas import RAGContext, NetworkCapture, CaptureAnalysis
from storage.vector_store import VectorStore

logger = logging.getLogger("scrapegod.tools.rag_retriever")


class RAGRetriever:
    """Retrieves similar past scrapers from ChromaDB."""

    def __init__(self, vector_store: VectorStore | None = None):
        self.store = vector_store or VectorStore()

    def retrieve(
        self,
        capture: NetworkCapture | None = None,
        analysis: CaptureAnalysis | None = None,
        query: str | None = None,
    ) -> RAGContext:
        """
        Retrieve similar scrapers based on domain and analysis.

        Args:
            capture: Network capture (uses domain for search)
            analysis: Capture analysis (uses auth/pagination for context)
            query: Direct search query (overrides auto-built query)

        Returns:
            RAGContext with similar scrapers
        """
        if not settings.agent.enable_rag:
            logger.info("RAG disabled in config")
            return RAGContext(query_domain="disabled")

        # Build search query
        if query:
            search_query = query
        else:
            parts = []
            if capture:
                parts.append(f"Domain: {capture.target_domain}")
                if capture.target_data_description:
                    parts.append(f"Data: {capture.target_data_description}")
            if analysis:
                parts.append(f"Auth: {analysis.auth_type.value}")
                parts.append(f"Pagination: {analysis.pagination_type.value}")
                parts.append(f"Anti-detection: {analysis.anti_detection_level.value}")
            search_query = "\n".join(parts) if parts else "web scraper"

        domain = capture.target_domain if capture else "unknown"

        # Search vector store
        similar = self.store.search(search_query)

        # Calculate average similarity score
        avg_score = 0.0
        if similar:
            # ChromaDB returns in order of similarity
            # Assign decreasing scores
            scores = [1.0 - (i * 0.2) for i in range(len(similar))]
            avg_score = sum(scores) / len(scores)

        context = RAGContext(
            query_domain=domain,
            similar_scrapers=similar,
            retrieval_score=avg_score,
        )

        logger.info(
            f"RAG retrieved {len(similar)} similar scrapers for {domain}"
        )
        return context
