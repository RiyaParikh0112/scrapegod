"""
ScrapeGod LLM Router
━━━━━━━━━━━━━━━━━━━━
Multi-provider LLM routing with rate-limit-aware load balancing.

Providers (priority order):
  1. NVIDIA NIM  — large models (llama-3.3-70b, etc.)
  2. DashScope   — Qwen coder models (best for code gen)
  3. Ollama      — always-available local fallback

Routing strategy:
  - Each agent can be pinned to a provider via env var
  - In "auto" mode: assigns by task type (analysis→NVIDIA, code→DashScope)
  - If a provider returns 429/rate-limit → transparently falls to next
  - Tracks per-provider request counts to stay under limits

Usage:
    from core.llm_router import LLMRouter
    router = LLMRouter()
    result = await router.generate("code_generator", prompt, CodeSchema)
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
from enum import Enum
from typing import TypeVar, Type, Any, get_origin, get_args, Union

from pydantic import BaseModel, ValidationError

from core.config import settings

logger = logging.getLogger("scrapegod.llm_router")

T = TypeVar("T", bound=BaseModel)


class ProviderName(str, Enum):
    NVIDIA = "nvidia"
    DASHSCOPE = "dashscope"
    OLLAMA = "ollama"
    AUTO = "auto"


class RateLimitError(Exception):
    """Raised when a provider hits its rate limit."""
    pass


class LLMRouterError(Exception):
    """Raised when ALL providers fail."""
    pass


# ━━━ Per-provider rate limit buckets ━━━

class RateLimitBucket:
    """Simple sliding-window rate limiter per provider."""

    def __init__(self, requests_per_minute: int):
        self.rpm = requests_per_minute
        self._timestamps: list[float] = []
        self._lock = asyncio.Lock()

    async def acquire(self) -> bool:
        """Returns True if request allowed, False if rate-limited."""
        async with self._lock:
            now = time.monotonic()
            # Remove timestamps older than 60s
            self._timestamps = [t for t in self._timestamps if now - t < 60.0]
            if len(self._timestamps) >= self.rpm:
                return False
            self._timestamps.append(now)
            return True

    def available_capacity(self) -> int:
        """How many requests we can still make this minute."""
        now = time.monotonic()
        recent = [t for t in self._timestamps if now - t < 60.0]
        return max(0, self.rpm - len(recent))


# ━━━ Agent → provider assignment ━━━

# Default provider per agent (can be overridden via env)
_AGENT_PROVIDER_MAP = {
    "intent_analyzer":   ProviderName.OLLAMA,     # cheap, simple task
    "capture_analyzer":  ProviderName.NVIDIA,     # needs reasoning
    "strategy_planner":  ProviderName.NVIDIA,     # needs reasoning
    "code_generator":    ProviderName.DASHSCOPE,  # best at code
    "debugger":          ProviderName.DASHSCOPE,  # best at code
}

# Fallback chain if primary provider fails
_FALLBACK_CHAIN = {
    ProviderName.NVIDIA:    [ProviderName.DASHSCOPE, ProviderName.OLLAMA],
    ProviderName.DASHSCOPE: [ProviderName.NVIDIA,    ProviderName.OLLAMA],
    ProviderName.OLLAMA:    [ProviderName.NVIDIA,    ProviderName.DASHSCOPE],
}


def _build_simple_example(model_class: Type[BaseModel]) -> dict:
    """Build a simple flat example JSON (works better than JSON Schema for LLMs)."""
    example = {}
    try:
        for field_name, field_info in model_class.model_fields.items():
            annotation = field_info.annotation
            origin = get_origin(annotation)
            if origin is Union:
                args = get_args(annotation)
                annotation = next((a for a in args if a is not type(None)), str)

            if annotation is str or annotation == str:
                if "id" in field_name:
                    example[field_name] = "example_id"
                elif "url" in field_name:
                    example[field_name] = "https://example.com/api/data"
                elif "domain" in field_name:
                    example[field_name] = "example.com"
                elif "type" in field_name or "method" in field_name or "format" in field_name:
                    example[field_name] = "unknown"
                else:
                    example[field_name] = f"describe {field_name}"
            elif annotation is int or annotation == int:
                example[field_name] = 0
            elif annotation is float or annotation == float:
                example[field_name] = 0.7 if ("score" in field_name or "confidence" in field_name) else 1.0
            elif annotation is bool or annotation == bool:
                example[field_name] = False
            elif annotation is list or get_origin(annotation) is list:
                example[field_name] = []
            elif annotation is dict or get_origin(annotation) is dict:
                example[field_name] = {}
            elif hasattr(annotation, "__members__"):
                members = list(annotation.__members__.values())
                example[field_name] = members[0].value if members else "unknown"
            else:
                example[field_name] = None
    except Exception as e:
        logger.warning(f"Error building example for {model_class.__name__}: {e}")
        example = {"error": "fill in fields"}
    return example


def _build_schema_instruction(response_model: Type[BaseModel]) -> str:
    """Build the JSON schema instruction appended to prompts."""
    example = _build_simple_example(response_model)
    field_descriptions = []
    for fname, finfo in response_model.model_fields.items():
        desc = finfo.description or ""
        annotation = finfo.annotation
        if hasattr(annotation, "__members__"):
            values = [m.value for m in annotation.__members__.values()]
            desc += f" (options: {', '.join(str(v) for v in values[:6])})"
        req_str = "REQUIRED" if finfo.is_required() else "optional"
        field_descriptions.append(f"  - {fname} ({req_str}): {desc}")

    fields_doc = "\n".join(field_descriptions[:20])
    return (
        f"\n\nRespond with a JSON object. Fields:\n"
        f"{fields_doc}\n\n"
        f"Example format:\n"
        f"{json.dumps(example, indent=2)}\n\n"
        f"Fill in ALL fields based on your analysis. "
        f"Respond ONLY with a JSON object, no other text."
    )


def _extract_json(text: str) -> dict:
    """Extract JSON from LLM response (handles markdown code blocks and stray text)."""
    text = (text or "").strip()
    if not text:
        raise json.JSONDecodeError("Empty response", text, 0)
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        pass
    if "```json" in text:
        start = text.index("```json") + 7
        try:
            end = text.index("```", start)
            return json.loads(text[start:end].strip())
        except (ValueError, json.JSONDecodeError):
            pass
    if "```" in text:
        start = text.index("```") + 3
        try:
            end = text.index("```", start)
            return json.loads(text[start:end].strip())
        except (ValueError, json.JSONDecodeError):
            pass
    brace_start = text.find("{")
    brace_end = text.rfind("}") + 1
    if brace_start != -1 and brace_end > brace_start:
        return json.loads(text[brace_start:brace_end])
    raise json.JSONDecodeError("Could not extract JSON", text, 0)


# ━━━ Provider Clients ━━━

class _OllamaProvider:
    """Wraps the Ollama async client."""

    name = ProviderName.OLLAMA

    def __init__(self):
        import ollama
        self._client = ollama.AsyncClient(host=settings.ollama.base_url)
        self._bucket = RateLimitBucket(requests_per_minute=999)  # effectively unlimited
        logger.info(f"OllamaProvider initialized — {settings.ollama.base_url}")

    def _model_for_agent(self, agent_name: str) -> str:
        overrides = {
            "capture_analyzer": settings.ollama.capture_analyzer_model,
            "strategy_planner": settings.ollama.strategy_planner_model,
            "code_generator":   settings.ollama.code_generator_model,
            "debugger":         settings.ollama.debugger_model,
        }
        override = overrides.get(agent_name)
        return override if override else settings.ollama.default_model

    async def chat(self, agent_name: str, messages: list[dict], json_mode: bool = True, temperature: float = 0.1) -> str:
        if not await self._bucket.acquire():
            raise RateLimitError("Ollama rate limit (shouldn't happen)")

        model = self._model_for_agent(agent_name)
        kwargs: dict[str, Any] = {
            "model": model,
            "messages": messages,
            "options": {"temperature": temperature, "num_predict": 8192},
        }
        if json_mode:
            kwargs["format"] = "json"
            kwargs["options"]["num_predict"] = 4096

        response = await self._client.chat(**kwargs)
        return response["message"]["content"]

    async def health_check(self) -> bool:
        try:
            await self._client.list()
            return True
        except Exception:
            return False


class _OpenAICompatProvider:
    """
    Generic OpenAI-compatible provider (NVIDIA NIM, DashScope, etc.).
    Both NVIDIA and DashScope expose an OpenAI-compatible API.
    """

    def __init__(self, name: ProviderName, base_url: str, api_key: str,
                 default_model: str, code_model: str, rpm_limit: int,
                 agent_model_map: dict[str, str] | None = None):
        import openai
        self.name = name
        self._client = openai.AsyncOpenAI(base_url=base_url, api_key=api_key)
        self._default_model = default_model
        self._code_model = code_model
        self._agent_model_map = agent_model_map or {}
        self._bucket = RateLimitBucket(requests_per_minute=rpm_limit)
        logger.info(f"{name.value} provider initialized — {base_url}, rpm={rpm_limit}")

    def _model_for_agent(self, agent_name: str) -> str:
        if agent_name in self._agent_model_map:
            return self._agent_model_map[agent_name]
        if agent_name in ("code_generator", "debugger"):
            return self._code_model
        return self._default_model

    async def chat(self, agent_name: str, messages: list[dict], json_mode: bool = True, temperature: float = 0.1) -> str:
        if not await self._bucket.acquire():
            raise RateLimitError(f"{self.name.value} rate limit hit ({self._bucket.rpm} RPM)")

        model = self._model_for_agent(agent_name)
        kwargs: dict[str, Any] = {
            "model": model,
            "messages": messages,
            "temperature": temperature,
            "max_tokens": 8192,
        }
        if json_mode:
            kwargs["response_format"] = {"type": "json_object"}
            kwargs["max_tokens"] = 4096

        try:
            response = await self._client.chat.completions.create(**kwargs)
            return response.choices[0].message.content or ""
        except Exception as e:
            err_str = str(e).lower()
            if "429" in err_str or "rate limit" in err_str or "too many" in err_str:
                raise RateLimitError(f"{self.name.value}: {e}")
            raise


# ━━━ Main Router ━━━

class LLMRouter:
    """
    Unified LLM router — supports NVIDIA NIM, DashScope (Qwen), and Ollama.

    Drop-in replacement for the old LLMClient.
    All existing agents call:
        router.generate(agent_name, prompt, ResponseModel)
        router.generate_raw(agent_name, prompt)
    """

    def __init__(self):
        self._providers: dict[ProviderName, Any] = {}
        self._init_providers()
        logger.info(
            f"LLMRouter initialized — active providers: "
            f"{list(self._providers.keys())}, mode={settings.llm.provider}"
        )

    def _init_providers(self):
        """Initialize whichever providers are configured."""
        # Always init Ollama (local fallback — no API key needed)
        try:
            self._providers[ProviderName.OLLAMA] = _OllamaProvider()
        except Exception as e:
            logger.warning(f"Ollama init failed (not critical): {e}")

        # NVIDIA NIM
        if settings.nvidia.api_key:
            try:
                self._providers[ProviderName.NVIDIA] = _OpenAICompatProvider(
                    name=ProviderName.NVIDIA,
                    base_url=settings.nvidia.base_url,
                    api_key=settings.nvidia.api_key,
                    default_model=settings.nvidia.default_model,
                    code_model=settings.nvidia.code_model,
                    rpm_limit=settings.nvidia.rpm_limit,
                )
            except Exception as e:
                logger.warning(f"NVIDIA provider init failed: {e}")
        else:
            logger.info("NVIDIA API key not set — skipping")

        # DashScope (Qwen)
        if settings.dashscope.api_key:
            try:
                self._providers[ProviderName.DASHSCOPE] = _OpenAICompatProvider(
                    name=ProviderName.DASHSCOPE,
                    base_url=settings.dashscope.base_url,
                    api_key=settings.dashscope.api_key,
                    default_model=settings.dashscope.default_model,
                    code_model=settings.dashscope.code_model,
                    rpm_limit=settings.dashscope.rpm_limit,
                )
            except Exception as e:
                logger.warning(f"DashScope provider init failed: {e}")
        else:
            logger.info("DashScope API key not set — skipping")

    def _resolve_provider(self, agent_name: str) -> ProviderName:
        """
        Decide which provider to use for an agent.
        In AUTO mode: use the default map.
        If that provider isn't initialized: fall to next in chain.
        """
        configured = settings.llm.provider

        if configured != "auto":
            try:
                primary = ProviderName(configured)
                if primary in self._providers:
                    return primary
            except ValueError:
                pass

        # AUTO: use the default agent→provider map
        primary = _AGENT_PROVIDER_MAP.get(agent_name, ProviderName.OLLAMA)
        if primary in self._providers:
            return primary

        # Primary not available — find first available in fallback chain
        for fallback in _FALLBACK_CHAIN.get(primary, [ProviderName.OLLAMA]):
            if fallback in self._providers:
                return fallback

        # Last resort
        if self._providers:
            return next(iter(self._providers))
        raise LLMRouterError("No LLM providers available!")

    def _build_provider_order(self, agent_name: str) -> list[Any]:
        """Return providers in priority order for this agent (for fallback)."""
        primary_name = self._resolve_provider(agent_name)
        order = [primary_name]
        for fallback in _FALLBACK_CHAIN.get(primary_name, []):
            if fallback in self._providers and fallback not in order:
                order.append(fallback)
        return [self._providers[p] for p in order if p in self._providers]

    async def generate(
        self,
        agent_name: str,
        prompt: str,
        response_model: Type[T],
        system_prompt: str | None = None,
        temperature: float | None = None,
    ) -> T:
        """
        Generate a structured (Pydantic) response from the LLM.
        Tries providers in order, falls back on rate limit or error.
        """
        temp = temperature if temperature is not None else settings.ollama.temperature
        max_retries = settings.ollama.max_retries
        schema_instruction = _build_schema_instruction(response_model)
        example = _build_simple_example(response_model)

        providers = self._build_provider_order(agent_name)

        for provider in providers:
            messages = []
            if system_prompt:
                messages.append({"role": "system", "content": system_prompt})
            messages.append({"role": "user", "content": prompt + schema_instruction})

            last_error = None
            raw_content = ""

            for attempt in range(1, max_retries + 1):
                try:
                    logger.info(
                        f"[{agent_name}] {provider.name.value} attempt {attempt}/{max_retries}"
                    )
                    raw_content = await provider.chat(
                        agent_name=agent_name,
                        messages=messages,
                        json_mode=True,
                        temperature=temp,
                    )
                    logger.debug(f"[{agent_name}] Raw: {raw_content[:300]}")

                    parsed_json = _extract_json(raw_content)
                    if "$defs" in parsed_json or "properties" in parsed_json:
                        raise ValueError("Model returned schema instead of data")

                    result = response_model.model_validate(parsed_json)
                    logger.info(f"[{agent_name}] ✓ {provider.name.value} succeeded")
                    return result

                except RateLimitError as e:
                    logger.warning(f"[{agent_name}] {provider.name.value} rate-limited: {e} — trying next provider")
                    break  # Don't retry on rate limit — move to next provider

                except (json.JSONDecodeError, ValidationError, ValueError) as e:
                    last_error = e
                    logger.warning(f"[{agent_name}] Parse error attempt {attempt}: {e}")
                    if raw_content:
                        messages.append({"role": "assistant", "content": raw_content})
                    messages.append({
                        "role": "user",
                        "content": (
                            f"Wrong response. Error: {str(e)[:200]}\n\n"
                            f"Return ONLY a JSON object like:\n"
                            f"{json.dumps(example, indent=2)}\n"
                            f"Fill in actual values. No extra text."
                        ),
                    })

                except Exception as e:
                    last_error = e
                    logger.error(f"[{agent_name}] {provider.name.value} error: {e}")
                    if "429" in str(e) or "rate" in str(e).lower():
                        break  # Rate limited — try next provider

        raise LLMRouterError(
            f"[{agent_name}] All providers failed. Last error: {last_error}"
        )

    async def generate_raw(
        self,
        agent_name: str,
        prompt: str,
        system_prompt: str | None = None,
        temperature: float | None = None,
    ) -> str:
        """
        Generate raw text (no JSON parsing). Used for code generation.
        Tries providers in order with fallback.
        """
        temp = temperature if temperature is not None else settings.ollama.temperature
        providers = self._build_provider_order(agent_name)

        for provider in providers:
            messages = []
            if system_prompt:
                messages.append({"role": "system", "content": system_prompt})
            messages.append({"role": "user", "content": prompt})

            try:
                logger.info(f"[{agent_name}] {provider.name.value} raw generation")
                result = await provider.chat(
                    agent_name=agent_name,
                    messages=messages,
                    json_mode=False,
                    temperature=temp,
                )
                logger.info(f"[{agent_name}] ✓ {provider.name.value} raw succeeded")
                return result

            except RateLimitError as e:
                logger.warning(f"[{agent_name}] {provider.name.value} rate-limited: {e} — trying next")
                continue

            except Exception as e:
                logger.error(f"[{agent_name}] {provider.name.value} raw error: {e}")
                if "429" in str(e) or "rate" in str(e).lower():
                    continue

        raise LLMRouterError(f"[{agent_name}] All providers failed for raw generation")

    async def health_check(self) -> dict[str, bool]:
        """Check which providers are available."""
        results = {}
        for name, provider in self._providers.items():
            try:
                if hasattr(provider, "health_check"):
                    results[name.value] = await provider.health_check()
                else:
                    results[name.value] = True
            except Exception:
                results[name.value] = False
        return results

    def provider_status(self) -> dict[str, Any]:
        """Return current capacity status for all providers."""
        status = {}
        for name, provider in self._providers.items():
            bucket = getattr(provider, "_bucket", None)
            status[name.value] = {
                "available": bucket.available_capacity() if bucket else "unlimited",
                "rpm_limit": bucket.rpm if bucket else "unlimited",
            }
        return status


# ━━━ Backward-compatible alias ━━━
# Old code does: from core.llm_client import LLMClient
# New: LLMClient is now just an alias for LLMRouter
LLMClient = LLMRouter
