"""
ScrapeGod Schemas — ALL inter-agent communication contracts.
Every agent reads and writes strict Pydantic v2 models.
NEVER pass raw dicts between agents. Always use these models.
"""

from __future__ import annotations
import json as _json
from datetime import datetime
from enum import Enum
from typing import Any
from pydantic import BaseModel, Field, field_validator, model_validator


# ━━━ Enums ━━━

class AuthType(str, Enum):
    NONE = "none"
    COOKIE = "cookie"
    BEARER_TOKEN = "bearer_token"
    API_KEY = "api_key"
    OAUTH2 = "oauth2"
    CUSTOM_HEADER = "custom_header"
    SESSION = "session"
    UNKNOWN = "unknown"


class PaginationType(str, Enum):
    NONE = "none"
    OFFSET_LIMIT = "offset_limit"
    PAGE_NUMBER = "page_number"
    CURSOR = "cursor"
    NEXT_URL = "next_url"
    INFINITE_SCROLL = "infinite_scroll"
    LOAD_MORE_BUTTON = "load_more_button"
    UNKNOWN = "unknown"


class ScrapingMethod(str, Enum):
    DIRECT_HTTP = "direct_http"
    CURL_CFFI = "curl_cffi"
    PLAYWRIGHT_STEALTH = "playwright"
    HYBRID = "hybrid"


class OutputFormat(str, Enum):
    JSON = "json"
    CSV = "csv"
    SQLITE = "sqlite"
    BOTH_JSON_CSV = "both_json_csv"


class ScraperMode(str, Enum):
    ONE_SHOT = "one_shot"
    LIVE = "live"
    SCHEDULED = "scheduled"


class AntiDetectionLevel(str, Enum):
    NONE = "none"
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    EXTREME = "extreme"


class AgentStatus(str, Enum):
    PENDING = "pending"
    RUNNING = "running"
    SUCCESS = "success"
    FAILED = "failed"
    RETRYING = "retrying"


# ━━━ Network Capture Models (Extension → Backend) ━━━

class CapturedHeader(BaseModel):
    name: str
    value: str


class CapturedCookie(BaseModel):
    name: str
    value: str
    domain: str
    path: str = "/"
    secure: bool = False
    http_only: bool = False
    same_site: str | None = None
    expires: str | None = None


class CapturedRequest(BaseModel):
    url: str
    method: str = "GET"
    headers: list[CapturedHeader] = Field(default_factory=list)
    body: str | None = None
    content_type: str | None = None
    timestamp: float = Field(default_factory=lambda: datetime.now().timestamp())


class CapturedResponse(BaseModel):
    status_code: int
    headers: list[CapturedHeader] = Field(default_factory=list)
    body_preview: str | None = Field(default=None, description="First 5KB of response body")
    content_type: str | None = None
    body_size: int | None = None


class NetworkCapture(BaseModel):
    """Complete network capture payload from Chrome Extension — PRIMARY INPUT."""
    capture_id: str
    target_url: str
    target_domain: str
    requests: list[CapturedRequest]
    responses: list[CapturedResponse] = Field(default_factory=list)
    cookies: list[CapturedCookie] = Field(default_factory=list)
    user_agent: str | None = None
    page_title: str | None = None
    captured_at: datetime = Field(default_factory=datetime.now)
    user_notes: str | None = None
    target_data_description: str | None = None
    scraping_intent: str | None = Field(
        default=None,
        description="High-level intent: e.g. 'Compare bus prices across sites', 'Get live movie showtimes', 'Track product prices'",
    )
    output_format: OutputFormat = Field(
        default=OutputFormat.JSON,
        description="Desired output format for scraped data",
    )
    scraper_mode: ScraperMode = Field(
        default=ScraperMode.ONE_SHOT,
        description="one_shot = single run, live = continuous --watch mode, scheduled = backend cron",
    )
    schedule_interval_seconds: int | None = Field(
        default=None,
        description="For scheduled mode: interval in seconds between runs (e.g., 300 = every 5min)",
    )


# ━━━ CaptureAnalyzer Output ━━━

class IdentifiedEndpoint(BaseModel):
    url: str
    method: str = "GET"
    content_type: str | None = None
    is_data_endpoint: bool = False
    is_auth_endpoint: bool = False
    is_pagination_related: bool = False
    relevance_score: float = Field(default=0.5, ge=0.0, le=1.0, description="How relevant this endpoint is to the user's intent")
    required_headers: list[CapturedHeader] = Field(default_factory=list)
    required_params: dict[str, str] = Field(default_factory=dict)
    sample_response_preview: str | None = None
    notes: str | None = None


class IntentAnalysis(BaseModel):
    """OUTPUT of IntentAnalyzer — understands the user's goal and filters requests."""
    capture_id: str
    intent_summary: str = Field(description="Clear statement of what the user wants to achieve")
    intent_type: str = Field(
        default="data_extraction",
        description="Category: price_comparison, live_tracking, data_extraction, content_monitoring, search_results",
    )
    relevant_keywords: list[str] = Field(
        default_factory=list,
        description="Keywords extracted from intent to match against URLs/headers/response content",
    )
    irrelevant_url_patterns: list[str] = Field(
        default_factory=list,
        description="URL patterns that are NOT relevant (analytics, ads, static assets, etc.)",
    )
    filtered_request_indices: list[int] = Field(
        default_factory=list,
        description="Indices of requests from the capture that are relevant to the intent",
    )
    data_fields_expected: list[str] = Field(
        default_factory=list,
        description="Specific data fields the user likely wants (e.g., price, departure_time, movie_title)",
    )
    multi_step_flow: bool = Field(
        default=False,
        description="Whether this requires multi-step navigation (login→search→results)",
    )
    flow_steps: list[str] = Field(
        default_factory=list,
        description="If multi_step_flow: ordered list of steps (e.g., ['login', 'search', 'filter', 'get_results'])",
    )
    confidence_score: float = Field(default=0.5, ge=0.0, le=1.0)


class CaptureAnalysis(BaseModel):
    """OUTPUT of CaptureAnalyzer agent."""
    capture_id: str
    target_domain: str
    auth_type: AuthType = AuthType.UNKNOWN
    auth_details: str | None = None
    auth_headers: list[CapturedHeader] = Field(default_factory=list)
    auth_cookies: list[str] = Field(default_factory=list)
    pagination_type: PaginationType = PaginationType.UNKNOWN
    pagination_details: str | None = None
    pagination_params: dict[str, str] = Field(default_factory=dict)
    data_endpoints: list[IdentifiedEndpoint] = Field(default_factory=list)
    anti_detection_level: AntiDetectionLevel = AntiDetectionLevel.LOW
    anti_detection_notes: str | None = None
    has_rate_limiting: bool = False
    rate_limit_details: str | None = None
    response_format: str | None = None
    data_structure_preview: str | None = None
    confidence_score: float = Field(default=0.5, ge=0.0, le=1.0)
    analysis_notes: str | None = None
    intent_summary: str | None = Field(default=None, description="User's scraping intent from IntentAnalyzer")
    is_multi_step: bool = Field(default=False, description="Requires multi-step navigation flow")
    flow_steps: list[str] = Field(default_factory=list, description="Ordered steps for multi-step flows")
    js_rendering_required: bool = Field(default=False, description="Site requires JS execution for data")

    # Per-ID detection (Amazon ASIN, Flipkart FSN, Myntra style_id, …)
    is_id_driven: bool = Field(default=False, description="Site has per-ID product URLs — scraper should accept an ID/URL target")
    id_param_name: str | None = Field(default=None, description="Name of the ID field, e.g. 'asin', 'fsn', 'style_id'")
    id_url_template: str | None = Field(default=None, description="URL template with {id} placeholder")
    id_regex: str | None = Field(default=None, description="Regex pattern to validate the ID format")
    marketplace: str | None = Field(default=None, description="Detected marketplace: amazon, flipkart, myntra, ajio, generic")

    # ━━━ Flexible validators (LLMs return varying formats) ━━━

    @field_validator("auth_cookies", mode="before")
    @classmethod
    def coerce_auth_cookies(cls, v: Any) -> list[str]:
        """LLM sometimes returns [{name,value}] dicts instead of strings."""
        if not isinstance(v, list):
            return []
        result = []
        for item in v:
            if isinstance(item, str):
                result.append(item)
            elif isinstance(item, dict):
                # {name: "cookie_name", value: "cookie_value"} → "cookie_name=cookie_value"
                name = item.get("name", "")
                value = item.get("value", "")
                result.append(f"{name}={value}" if name else str(item))
            else:
                result.append(str(item))
        return result

    @field_validator("data_endpoints", mode="before")
    @classmethod
    def coerce_data_endpoints(cls, v: Any) -> list[dict]:
        """LLM sometimes returns plain URL strings instead of IdentifiedEndpoint objects."""
        if not isinstance(v, list):
            return []
        result = []
        for item in v:
            if isinstance(item, str):
                # Plain URL → wrap in IdentifiedEndpoint dict
                result.append({
                    "url": item,
                    "method": "GET",
                    "is_data_endpoint": True,
                })
            elif isinstance(item, dict):
                result.append(item)
            else:
                result.append(item)
        return result

    @field_validator("data_structure_preview", mode="before")
    @classmethod
    def coerce_data_structure_preview(cls, v: Any) -> str | None:
        """LLM sometimes returns a dict/list instead of a string."""
        if v is None:
            return None
        if isinstance(v, str):
            return v
        try:
            return _json.dumps(v, indent=2, default=str)
        except Exception:
            return str(v)

    @field_validator("auth_headers", mode="before")
    @classmethod
    def coerce_auth_headers(cls, v: Any) -> list[dict]:
        """Handle various header formats from LLM."""
        if not isinstance(v, list):
            return []
        result = []
        for item in v:
            if isinstance(item, dict):
                result.append(item)
            elif isinstance(item, str):
                # "Authorization: Bearer xxx" → {name, value}
                if ":" in item:
                    name, _, value = item.partition(":")
                    result.append({"name": name.strip(), "value": value.strip()})
                else:
                    result.append({"name": item, "value": ""})
        return result

    @field_validator("auth_type", mode="before")
    @classmethod
    def coerce_auth_type(cls, v: Any) -> str:
        """Handle LLM returning non-standard auth types."""
        if isinstance(v, str):
            v_lower = v.lower().strip()
            # Map common LLM variations to valid enum values
            mappings = {
                "cookies": "cookie", "cookie_based": "cookie",
                "bearer": "bearer_token", "jwt": "bearer_token", "token": "bearer_token",
                "apikey": "api_key", "api-key": "api_key",
                "header": "custom_header", "custom": "custom_header",
                "": "none", "n/a": "none", "null": "none",
            }
            return mappings.get(v_lower, v_lower)
        return v or "unknown"

    @field_validator("pagination_type", mode="before")
    @classmethod
    def coerce_pagination_type(cls, v: Any) -> str:
        """Handle LLM returning non-standard pagination types."""
        if isinstance(v, str):
            v_lower = v.lower().strip().replace(" ", "_").replace("-", "_")
            mappings = {
                "offset": "offset_limit", "limit": "offset_limit",
                "page": "page_number", "paged": "page_number", "pages": "page_number",
                "cursor_based": "cursor", "token": "cursor",
                "next_page": "next_url", "next_link": "next_url",
                "scroll": "infinite_scroll", "lazy_load": "infinite_scroll",
                "load_more": "load_more_button", "button": "load_more_button",
                "": "none", "n/a": "none", "null": "none",
            }
            return mappings.get(v_lower, v_lower)
        return v or "unknown"

    @field_validator("confidence_score", mode="before")
    @classmethod
    def clamp_confidence(cls, v: Any) -> float:
        """Clamp confidence to 0-1 range."""
        try:
            f = float(v)
            return max(0.0, min(1.0, f))
        except (TypeError, ValueError):
            return 0.5


# ━━━ StrategyPlanner Output ━━━

class ScrapingStrategy(BaseModel):
    """OUTPUT of StrategyPlanner agent."""
    capture_id: str
    primary_method: ScrapingMethod = ScrapingMethod.DIRECT_HTTP
    fallback_method: ScrapingMethod | None = None
    reasoning: str = ""
    target_endpoints: list[str] = Field(default_factory=list)
    auth_strategy: str | None = None
    required_cookies: list[str] = Field(default_factory=list)
    required_headers: dict[str, str] = Field(default_factory=dict)
    pagination_strategy: str | None = None
    max_pages: int = 100
    anti_detection_level: AntiDetectionLevel = AntiDetectionLevel.LOW
    use_proxy_rotation: bool = False
    use_random_delays: bool = True
    min_delay_seconds: float = 1.0
    max_delay_seconds: float = 3.0
    rotate_user_agents: bool = False
    output_format: str = "json"
    fields_to_extract: list[str] = Field(default_factory=list)
    required_packages: list[str] = Field(default_factory=list)
    confidence_score: float = Field(default=0.5, ge=0.0, le=1.0)
    scraper_mode: ScraperMode = Field(default=ScraperMode.ONE_SHOT, description="one_shot, live, or scheduled")
    schedule_interval_seconds: int | None = Field(default=300, description="For live/scheduled: interval between runs")
    is_multi_step: bool = Field(default=False, description="Requires login→action→results flow")
    flow_steps: list[str] = Field(default_factory=list, description="Ordered steps if multi-step")
    session_management: str | None = Field(default=None, description="How to maintain session across steps (cookie_jar, token_refresh, browser_session)")

    # ID-driven scraper info (carries forward from CaptureAnalysis)
    is_id_driven: bool = Field(default=False, description="Generate per-ID scraper that takes an ID/URL target")
    id_param_name: str | None = None
    id_url_template: str | None = None
    id_regex: str | None = None
    marketplace: str | None = None

    @field_validator("primary_method", mode="before")
    @classmethod
    def coerce_method(cls, v: Any) -> str:
        if isinstance(v, str):
            v_lower = v.lower().strip().replace(" ", "_").replace("-", "_")
            mappings = {
                "http": "direct_http", "requests": "direct_http", "httpx": "direct_http",
                "curl": "curl_cffi", "curls": "curl_cffi",
                "browser": "playwright", "selenium": "playwright", "puppeteer": "playwright",
                "mixed": "hybrid", "both": "hybrid",
            }
            return mappings.get(v_lower, v_lower)
        return v or "direct_http"

    @field_validator("required_cookies", mode="before")
    @classmethod
    def coerce_cookies(cls, v: Any) -> list[str]:
        if not isinstance(v, list):
            return []
        return [
            f"{item.get('name', '')}={item.get('value', '')}" if isinstance(item, dict) else str(item)
            for item in v
        ]

    @field_validator("required_headers", mode="before")
    @classmethod
    def coerce_headers(cls, v: Any) -> dict[str, str]:
        if isinstance(v, dict):
            return {str(k): str(val) for k, val in v.items()}
        if isinstance(v, list):
            result = {}
            for item in v:
                if isinstance(item, dict):
                    name = item.get("name", "")
                    value = item.get("value", "")
                    if name:
                        result[name] = value
            return result
        return {}

    @field_validator("target_endpoints", mode="before")
    @classmethod
    def coerce_endpoints(cls, v: Any) -> list[str]:
        if not isinstance(v, list):
            return []
        result = []
        for item in v:
            if isinstance(item, str):
                result.append(item)
            elif isinstance(item, dict):
                url = item.get("url", "")
                if url:
                    result.append(url)
        return result

    @field_validator("confidence_score", mode="before")
    @classmethod
    def clamp_confidence(cls, v: Any) -> float:
        try:
            return max(0.0, min(1.0, float(v)))
        except (TypeError, ValueError):
            return 0.5


# ━━━ CodeGenerator Output ━━━

class GeneratedScraper(BaseModel):
    """OUTPUT of CodeGenerator agent — a complete, runnable scraper."""
    capture_id: str
    code: str
    filename: str = "scraper.py"
    language: str = "python"
    dependencies: list[str] = Field(default_factory=list)
    instructions: str | None = None
    estimated_runtime: str | None = None
    has_error_handling: bool = True
    has_rate_limiting: bool = True
    has_retry_logic: bool = True
    confidence_score: float = Field(default=0.5, ge=0.0, le=1.0)
    generated_at: datetime = Field(default_factory=datetime.now)
    scraper_mode: ScraperMode = Field(default=ScraperMode.ONE_SHOT)
    output_format: OutputFormat = Field(default=OutputFormat.JSON)
    schedule_interval_seconds: int | None = None
    is_live: bool = Field(default=False, description="Whether this scraper runs in --watch/live mode")


# ━━━ Debugger I/O ━━━

class DebugRequest(BaseModel):
    """INPUT to the Debugger agent."""
    capture_id: str
    code: str
    error_message: str
    error_type: str | None = None
    attempt_number: int = 1
    original_strategy: ScrapingStrategy | None = None
    context: str | None = None


class DebugResult(BaseModel):
    """OUTPUT of the Debugger agent."""
    capture_id: str
    fixed_code: str
    explanation: str
    changes_made: list[str] = Field(default_factory=list)
    confidence_score: float = Field(default=0.5, ge=0.0, le=1.0)
    should_retry: bool = True
    suggest_fallback: bool = False


# ━━━ RAG Models ━━━

class RAGDocument(BaseModel):
    """A stored scraper document for RAG retrieval."""
    doc_id: str
    domain: str
    code: str
    strategy_used: ScrapingMethod
    auth_type: AuthType
    was_successful: bool = True
    metadata: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime = Field(default_factory=datetime.now)


class RAGContext(BaseModel):
    """RAG retrieval results — similar past scrapers."""
    query_domain: str
    similar_scrapers: list[RAGDocument] = Field(default_factory=list)
    retrieval_score: float = 0.0


# ━━━ Pipeline State (LangGraph) ━━━

class PipelineState(BaseModel):
    """Shared state passed through the LangGraph pipeline."""
    network_capture: NetworkCapture
    intent_analysis: IntentAnalysis | None = None
    capture_analysis: CaptureAnalysis | None = None
    rag_context: RAGContext | None = None
    scraping_strategy: ScrapingStrategy | None = None
    generated_scraper: GeneratedScraper | None = None
    debug_result: DebugResult | None = None
    current_agent: str | None = None
    agent_statuses: dict[str, AgentStatus] = Field(default_factory=dict)
    errors: list[str] = Field(default_factory=list)
    debug_attempts: int = 0
    started_at: datetime = Field(default_factory=datetime.now)
    completed_at: datetime | None = None

    @property
    def is_complete(self) -> bool:
        return self.generated_scraper is not None

    @property
    def has_failed(self) -> bool:
        critical = {"capture_analyzer", "strategy_planner", "code_generator"}
        return any(
            self.agent_statuses.get(a) == AgentStatus.FAILED for a in critical
        )


# ━━━ API Response Models ━━━

class PipelineResponse(BaseModel):
    """API response after pipeline completion."""
    capture_id: str
    status: str
    scraper: GeneratedScraper | None = None
    analysis_summary: str | None = None
    strategy_summary: str | None = None
    intent_summary: str | None = None
    errors: list[str] = Field(default_factory=list)
    processing_time_seconds: float | None = None


class HealthResponse(BaseModel):
    """Health check response."""
    status: str = "ok"
    ollama_connected: bool = False
    default_model: str = ""
    rag_enabled: bool = False
    version: str = "0.1.0"
