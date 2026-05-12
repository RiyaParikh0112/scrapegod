"""
ScrapeGod Configuration
━━━━━━━━━━━━━━━━━━━━━━━
Central configuration for the entire system.
All model names, endpoints, timeouts, and feature flags live here.
NEVER hard-code model names or URLs in agent files.

Usage:
    from core.config import settings
    model = settings.default_model
"""

from __future__ import annotations

import os
from typing import Literal
from pydantic_settings import BaseSettings
from pydantic import Field


class LLMProviderSettings(BaseSettings):
    """Global LLM provider selection."""

    provider: str = Field(
        default="auto",
        description="LLM provider: auto | nvidia | dashscope | ollama. "
                    "auto = smart per-agent routing with fallback.",
    )

    class Config:
        env_prefix = "LLM_"
        env_file = ".env"
        env_file_encoding = "utf-8"
        extra = "ignore"


class NvidiaSettings(BaseSettings):
    """NVIDIA NIM API configuration (OpenAI-compatible)."""

    api_key: str = Field(
        default="",
        description="NVIDIA NIM API key (nvapi-xxx)",
    )
    base_url: str = Field(
        default="https://integrate.api.nvidia.com/v1",
        description="NVIDIA NIM base URL",
    )
    default_model: str = Field(
        default="meta/llama-3.3-70b-instruct",
        description="Default model for analysis tasks",
    )
    code_model: str = Field(
        default="deepseek-ai/deepseek-coder-v2-instruct",
        description="Model override for code generation tasks",
    )
    rpm_limit: int = Field(
        default=60,
        description="Max requests per minute (check your NVIDIA tier)",
    )

    class Config:
        env_prefix = "NVIDIA_"
        env_file = ".env"
        env_file_encoding = "utf-8"
        extra = "ignore"


class DashScopeSettings(BaseSettings):
    """Alibaba DashScope (Qwen) API configuration (OpenAI-compatible)."""

    api_key: str = Field(
        default="",
        description="DashScope API key (sk-xxx)",
    )
    base_url: str = Field(
        default="https://dashscope.aliyuncs.com/compatible-mode/v1",
        description="DashScope OpenAI-compatible endpoint",
    )
    default_model: str = Field(
        default="qwen-plus",
        description="Default model for general tasks",
    )
    code_model: str = Field(
        default="qwen2.5-coder-32b-instruct",
        description="Model for code generation tasks (best Qwen coder)",
    )
    rpm_limit: int = Field(
        default=30,
        description="Max requests per minute for DashScope tier",
    )

    class Config:
        env_prefix = "DASHSCOPE_"
        env_file = ".env"
        env_file_encoding = "utf-8"
        extra = "ignore"


class OllamaSettings(BaseSettings):
    """Ollama LLM runner configuration."""

    base_url: str = Field(
        default="http://localhost:11434",
        description="Ollama API base URL",
    )
    default_model: str = Field(
        default="qwen2.5-coder:3b",
        description="Default model for all agents. Override per-agent below.",
    )
    # Per-agent model overrides (None = use default_model)
    capture_analyzer_model: str | None = Field(
        default=None,
        description="Model override for CaptureAnalyzer agent",
    )
    strategy_planner_model: str | None = Field(
        default=None,
        description="Model override for StrategyPlanner agent",
    )
    code_generator_model: str | None = Field(
        default=None,
        description="Model override for CodeGenerator agent (recommend 7B+)",
    )
    debugger_model: str | None = Field(
        default=None,
        description="Model override for Debugger agent",
    )
    temperature: float = Field(
        default=0.1,
        description="Default temperature. Low = deterministic output.",
    )
    request_timeout: int = Field(
        default=120,
        description="Timeout in seconds for LLM requests",
    )
    max_retries: int = Field(
        default=3,
        description="Max retries on LLM failure",
    )

    class Config:
        env_prefix = "OLLAMA_"
        env_file = ".env"
        env_file_encoding = "utf-8"
        extra = "ignore"


class RAGSettings(BaseSettings):
    """Vector store / RAG configuration."""

    provider: Literal["chromadb", "lancedb"] = Field(
        default="chromadb",
        description="Vector store backend",
    )
    collection_name: str = Field(
        default="scrapegod_scrapers",
        description="Collection name for stored scrapers",
    )
    persist_directory: str = Field(
        default="./data/chromadb",
        description="Directory for persistent vector storage",
    )
    top_k: int = Field(
        default=3,
        description="Number of similar scrapers to retrieve",
    )
    embedding_model: str = Field(
        default="nomic-embed-text",
        description="Ollama embedding model for RAG",
    )

    class Config:
        env_prefix = "RAG_"
        env_file = ".env"
        env_file_encoding = "utf-8"
        extra = "ignore"


class APISettings(BaseSettings):
    """FastAPI server configuration."""

    host: str = Field(default="0.0.0.0")
    port: int = Field(default=8000)
    cors_origins: list[str] = Field(
        default=["http://localhost:*", "chrome-extension://*"],
        description="Allowed CORS origins (extension + local dev)",
    )
    debug: bool = Field(default=True)

    class Config:
        env_prefix = "API_"
        env_file = ".env"
        env_file_encoding = "utf-8"
        extra = "ignore"


class AgentSettings(BaseSettings):
    """Agent behavior configuration."""

    max_debug_retries: int = Field(
        default=3,
        description="Max self-debug loop iterations before failing",
    )
    enable_rag: bool = Field(
        default=True,
        description="Enable RAG retrieval of past scrapers",
    )
    enable_debugger: bool = Field(
        default=True,
        description="Enable the self-debug agent loop",
    )
    code_execution_timeout: int = Field(
        default=30,
        description="Timeout for sandboxed code validation (seconds)",
    )

    class Config:
        env_prefix = "AGENT_"
        env_file = ".env"
        env_file_encoding = "utf-8"
        extra = "ignore"


class Settings(BaseSettings):
    """Root settings — aggregates all sub-settings."""

    llm: LLMProviderSettings = Field(default_factory=LLMProviderSettings)
    nvidia: NvidiaSettings = Field(default_factory=NvidiaSettings)
    dashscope: DashScopeSettings = Field(default_factory=DashScopeSettings)
    ollama: OllamaSettings = Field(default_factory=OllamaSettings)
    rag: RAGSettings = Field(default_factory=RAGSettings)
    api: APISettings = Field(default_factory=APISettings)
    agent: AgentSettings = Field(default_factory=AgentSettings)

    class Config:
        env_file = ".env"
        env_file_encoding = "utf-8"


# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
# Singleton — import this everywhere
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
settings = Settings()


def get_model_for_agent(agent_name: str) -> str:
    """
    Resolve which model an agent should use.
    Checks per-agent override first, then falls back to default.

    Args:
        agent_name: One of 'capture_analyzer', 'strategy_planner',
                    'code_generator', 'debugger'

    Returns:
        Model name string (e.g., 'qwen2.5-coder:3b')
    """
    override_map = {
        "capture_analyzer": settings.ollama.capture_analyzer_model,
        "strategy_planner": settings.ollama.strategy_planner_model,
        "code_generator": settings.ollama.code_generator_model,
        "debugger": settings.ollama.debugger_model,
    }
    override = override_map.get(agent_name)
    return override if override else settings.ollama.default_model
