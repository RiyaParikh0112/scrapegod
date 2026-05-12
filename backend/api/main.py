"""
ScrapeGod FastAPI Application
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
Main application entry point.
Configures CORS, lifespan events, and includes all API routes.
"""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from api.routes import router as core_router
from api.batch_routes import router as batch_router
from api.live_routes import router as live_router
from core.config import settings
from core.llm_client import LLMClient

# Configure logging
logging.basicConfig(
    level=logging.DEBUG if settings.api.debug else logging.INFO,
    format="%(asctime)s | %(name)-35s | %(levelname)-7s | %(message)s",
    datefmt="%H:%M:%S",
)
logger = logging.getLogger("scrapegod.api")


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Application lifespan — startup and shutdown events."""
    logger.info("━" * 60)
    logger.info("🕷️  ScrapeGod v2 Backend Starting...")
    logger.info(f"   LLM Mode:      {settings.llm.provider}")
    logger.info(f"   Ollama Model:  {settings.ollama.default_model}")
    logger.info(f"   NVIDIA:        {'✓ configured' if settings.nvidia.api_key else '✗ not configured'}")
    logger.info(f"   DashScope:     {'✓ configured' if settings.dashscope.api_key else '✗ not configured'}")
    logger.info(f"   RAG:           {'enabled' if settings.agent.enable_rag else 'disabled'}")
    logger.info(f"   Debug Agent:   {'enabled' if settings.agent.enable_debugger else 'disabled'}")
    logger.info("━" * 60)

    # Check provider connectivity
    llm = LLMClient()
    provider_status = await llm.health_check()
    for provider, ok in provider_status.items():
        icon = "✓" if ok else "✗"
        logger.info(f"   {icon} {provider.capitalize()} provider: {'ok' if ok else 'not reachable'}")

    active = [p for p, ok in provider_status.items() if ok]
    if not active:
        logger.warning("⚠  No LLM providers reachable — LLM calls will fail!")
    else:
        logger.info(f"   Active providers: {', '.join(active)}")

    logger.info("━" * 60)
    yield

    logger.info("ScrapeGod Backend shutting down")


def create_app() -> FastAPI:
    """Create and configure the FastAPI application."""
    app = FastAPI(
        title="ScrapeGod API",
        description=(
            "AI-powered web scraping agent system. "
            "Supports one-shot generation, batch CSV scraping, and live monitoring."
        ),
        version="2.0.0",
        lifespan=lifespan,
        docs_url="/docs",
        redoc_url="/redoc",
    )

    # CORS — allow Chrome Extension and local dev
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],  # Tighten in production
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    # Include all routers
    app.include_router(core_router,  prefix="/api/v1")
    app.include_router(batch_router, prefix="/api/v1")
    app.include_router(live_router,  prefix="/api/v1")

    return app


# Create the app instance
app = create_app()
