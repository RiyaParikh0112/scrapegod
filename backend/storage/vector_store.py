"""
ScrapeGod Vector Store
━━━━━━━━━━━━━━━━━━━━━━
ChromaDB interface for storing and retrieving scrapers.
Supports embedding via Ollama's embedding models.
"""

from __future__ import annotations

import json
import logging
from pathlib import Path

import chromadb
from chromadb.config import Settings as ChromaSettings

from core.config import settings
from core.schemas import RAGDocument, ScrapingMethod, AuthType

logger = logging.getLogger("scrapegod.storage.vector_store")


class VectorStore:
    """ChromaDB-backed vector store for scraper RAG."""

    def __init__(self):
        persist_dir = Path(settings.rag.persist_directory)
        persist_dir.mkdir(parents=True, exist_ok=True)

        self._client = chromadb.PersistentClient(
            path=str(persist_dir),
            settings=ChromaSettings(anonymized_telemetry=False),
        )
        self._collection = self._client.get_or_create_collection(
            name=settings.rag.collection_name,
            metadata={"hnsw:space": "cosine"},
        )
        logger.info(
            f"VectorStore initialized: collection='{settings.rag.collection_name}', "
            f"docs={self._collection.count()}"
        )

    def add_scraper(self, doc: RAGDocument) -> None:
        """Store a scraper document for future retrieval."""
        # Build a searchable document string
        document_text = (
            f"Domain: {doc.domain}\n"
            f"Strategy: {doc.strategy_used.value}\n"
            f"Auth: {doc.auth_type.value}\n"
            f"Success: {doc.was_successful}\n"
            f"Code:\n{doc.code[:3000]}"  # Limit code size for embedding
        )

        metadata = {
            "domain": doc.domain,
            "strategy": doc.strategy_used.value,
            "auth_type": doc.auth_type.value,
            "was_successful": doc.was_successful,
            "created_at": doc.created_at.isoformat(),
        }
        # Add any extra metadata
        for k, v in doc.metadata.items():
            if isinstance(v, (str, int, float, bool)):
                metadata[k] = v

        self._collection.upsert(
            ids=[doc.doc_id],
            documents=[document_text],
            metadatas=[metadata],
        )
        logger.info(f"Stored scraper: id={doc.doc_id}, domain={doc.domain}")

    def search(self, query: str, top_k: int | None = None) -> list[RAGDocument]:
        """Search for similar scrapers."""
        k = top_k or settings.rag.top_k

        if self._collection.count() == 0:
            logger.info("Vector store is empty — no results")
            return []

        results = self._collection.query(
            query_texts=[query],
            n_results=min(k, self._collection.count()),
        )

        documents = []
        if results and results["ids"] and results["ids"][0]:
            for i, doc_id in enumerate(results["ids"][0]):
                metadata = results["metadatas"][0][i] if results["metadatas"] else {}
                doc_text = results["documents"][0][i] if results["documents"] else ""

                # Extract code from the document text
                code = ""
                if "Code:\n" in doc_text:
                    code = doc_text.split("Code:\n", 1)[1]

                try:
                    doc = RAGDocument(
                        doc_id=doc_id,
                        domain=metadata.get("domain", "unknown"),
                        code=code,
                        strategy_used=ScrapingMethod(
                            metadata.get("strategy", "direct_http")
                        ),
                        auth_type=AuthType(
                            metadata.get("auth_type", "none")
                        ),
                        was_successful=metadata.get("was_successful", True),
                    )
                    documents.append(doc)
                except Exception as e:
                    logger.warning(f"Failed to parse RAG document {doc_id}: {e}")

        logger.info(f"RAG search returned {len(documents)} results")
        return documents

    @property
    def count(self) -> int:
        """Number of documents in the store."""
        return self._collection.count()
