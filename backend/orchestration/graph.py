"""
ScrapeGod LangGraph Orchestration
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
Defines the multi-agent workflow as a LangGraph StateGraph.

Pipeline:
  NetworkCapture → CaptureAnalyzer → RAG Retriever → StrategyPlanner
  → CodeGenerator → Validation → (Debug loop or Success)
"""

from __future__ import annotations

import logging
from typing import Literal

from langgraph.graph import StateGraph, END

from agents.capture_analyzer import CaptureAnalyzerAgent
from agents.code_generator import CodeGeneratorAgent
from agents.debugger import DebuggerAgent
from agents.intent_analyzer import IntentAnalyzerAgent
from agents.strategy_planner import StrategyPlannerAgent
from core.config import settings
from core.id_patterns import detect as detect_id_pattern
from core.llm_client import LLMClient
from core.request_filter import filter_requests
from core.schemas import AgentStatus, IntentAnalysis, RAGDocument, ScrapingMethod
from core.state import GraphState
from orchestration.router import should_debug, should_store_to_rag
from storage.vector_store import VectorStore
from tools.code_executor import CodeExecutor
from tools.rag_retriever import RAGRetriever

logger = logging.getLogger("scrapegod.orchestration.graph")


def build_graph() -> StateGraph:
    """
    Build the ScrapeGod LangGraph workflow.

    Returns a compiled StateGraph ready for invocation.
    """
    # Shared LLM client (single connection pool)
    llm = LLMClient()

    # Initialize agents
    intent_analyzer = IntentAnalyzerAgent(llm_client=llm)
    capture_analyzer = CaptureAnalyzerAgent(llm_client=llm)
    strategy_planner = StrategyPlannerAgent(llm_client=llm)
    code_generator = CodeGeneratorAgent(llm_client=llm)
    debugger = DebuggerAgent(llm_client=llm)

    # Initialize tools
    vector_store = VectorStore()
    rag_retriever = RAGRetriever(vector_store=vector_store)
    code_executor = CodeExecutor()

    # ━━━ Node Functions ━━━

    async def prefilter_requests(state: GraphState) -> dict:
        """
        Node: Deterministic URL pre-filter + ID-pattern detection (no LLM).
        Drops analytics/ads/static assets BEFORE anything sees the capture.
        Reduces ~200 captured requests to a manageable set (typically <60).
        Also tags the capture if a per-ID URL pattern is detected (ASIN/FSN/Myntra/...).
        """
        capture = state["network_capture"]
        kept, debug = filter_requests(
            capture.requests,
            target_domain=capture.target_domain,
            max_keep=60,
        )
        logger.info(" | ".join(debug))

        # ━━ ID-pattern detection ━━
        # Look at the kept URLs plus the page URL itself.
        candidate_urls = [capture.target_url] + [capture.requests[i].url for i in kept]
        id_pattern = detect_id_pattern(candidate_urls)
        if id_pattern:
            logger.info(
                f"ID pattern detected: {id_pattern.marketplace} "
                f"({id_pattern.id_param_name}) template={id_pattern.url_template}"
            )

        seed = IntentAnalysis(
            capture_id=capture.capture_id,
            intent_summary=capture.scraping_intent or capture.target_data_description or "Extract data from captured requests",
            intent_type="data_extraction",
            relevant_keywords=[],
            irrelevant_url_patterns=[],
            filtered_request_indices=kept,
            data_fields_expected=[],
            multi_step_flow=False,
            flow_steps=[],
            confidence_score=0.5,
        )
        return {
            "intent_analysis": seed,
            "_id_pattern": id_pattern.to_dict() if id_pattern else None,
        }

    async def analyze_intent(state: GraphState) -> dict:
        """Node: IntentAnalyzer — LLM-refined filtering when user gave intent."""
        capture = state["network_capture"]
        # Only run the LLM intent analyzer if the user supplied intent or
        # data description AND the pre-filter still left a non-trivial set.
        has_intent = bool(capture.scraping_intent or capture.target_data_description)
        seed: IntentAnalysis | None = state.get("intent_analysis")
        kept_count = len(seed.filtered_request_indices) if seed else len(capture.requests)
        if not has_intent or kept_count <= 8:
            logger.info(f"Skipping LLM IntentAnalyzer (intent={has_intent}, kept={kept_count})")
            return {}
        try:
            result = await intent_analyzer(state)
            # If the LLM returned an empty/garbage intent, keep the seed's pre-filter.
            new_ia = result.get("intent_analysis") if isinstance(result, dict) else None
            if new_ia and (not new_ia.filtered_request_indices) and seed:
                logger.info("LLM intent returned no indices — keeping pre-filter seed")
                result["intent_analysis"] = seed
            return result
        except Exception as e:
            logger.warning(f"IntentAnalyzer crashed ({e}) — falling back to pre-filter seed")
            return {}  # seed already in state

    async def analyze_capture(state: GraphState) -> dict:
        """Node: CaptureAnalyzer"""
        return await capture_analyzer(state)

    async def retrieve_rag(state: GraphState) -> dict:
        """Node: RAG Retriever"""
        capture = state["network_capture"]
        analysis = state.get("capture_analysis")

        context = rag_retriever.retrieve(
            capture=capture,
            analysis=analysis,
        )
        return {"rag_context": context}

    async def plan_strategy(state: GraphState) -> dict:
        """Node: StrategyPlanner"""
        return await strategy_planner(state)

    async def generate_code(state: GraphState) -> dict:
        """Node: CodeGenerator"""
        return await code_generator(state)

    async def validate_code(state: GraphState) -> dict:
        """Node: Code Validation"""
        scraper = state.get("generated_scraper")
        if not scraper:
            return {
                "errors": ["No scraper code to validate"],
                "agent_statuses": {"validator": AgentStatus.FAILED},
            }

        is_valid, errors = code_executor.validate(scraper.code)

        if is_valid:
            logger.info("✓ Code validation passed")
            return {
                "agent_statuses": {"validator": AgentStatus.SUCCESS},
            }
        else:
            logger.warning(f"✗ Code validation failed: {errors}")
            return {
                "errors": errors,
                "agent_statuses": {"validator": AgentStatus.FAILED},
            }

    async def debug_code(state: GraphState) -> dict:
        """Node: Debugger"""
        return await debugger(state)

    async def store_result(state: GraphState) -> dict:
        """Node: Store successful scraper in RAG."""
        scraper = state.get("generated_scraper")
        analysis = state.get("capture_analysis")

        if scraper and analysis and should_store_to_rag(state):
            doc = RAGDocument(
                doc_id=scraper.capture_id,
                domain=analysis.target_domain,
                code=scraper.code,
                strategy_used=(
                    state.get("scraping_strategy").primary_method
                    if state.get("scraping_strategy")
                    else ScrapingMethod.DIRECT_HTTP
                ),
                auth_type=analysis.auth_type,
                was_successful=True,
            )
            vector_store.add_scraper(doc)
            logger.info(f"Stored scraper in RAG: {doc.doc_id}")

        return {"current_agent": "complete"}

    # ━━━ Routing Functions ━━━

    def route_after_analysis(
        state: GraphState,
    ) -> Literal["retrieve_rag", "store_result"]:
        """Route after analysis: continue or abort if analysis failed."""
        analysis = state.get("capture_analysis")
        analyzer_status = state.get("agent_statuses", {}).get("capture_analyzer")

        if analysis is not None and analyzer_status == AgentStatus.SUCCESS:
            return "retrieve_rag"

        logger.warning("Analysis failed — skipping to store_result")
        return "store_result"

    def route_after_strategy(
        state: GraphState,
    ) -> Literal["generate_code", "store_result"]:
        """Route after strategy: continue or abort if strategy failed."""
        strategy = state.get("scraping_strategy")
        planner_status = state.get("agent_statuses", {}).get("strategy_planner")

        if strategy is not None and planner_status == AgentStatus.SUCCESS:
            return "generate_code"

        logger.warning("Strategy planning failed — skipping to store_result")
        return "store_result"

    def route_after_validation(
        state: GraphState,
    ) -> Literal["debug_code", "store_result"]:
        """Route after validation: debug or finish."""
        validator_status = state.get("agent_statuses", {}).get("validator")

        if validator_status == AgentStatus.SUCCESS:
            return "store_result"

        if should_debug(state):
            return "debug_code"

        # Max retries exceeded — store what we have
        return "store_result"

    def route_after_debug(
        state: GraphState,
    ) -> Literal["validate_code", "store_result"]:
        """Route after debug: retry validation or give up."""
        debug_result = state.get("debug_result")

        if debug_result and debug_result.should_retry:
            return "validate_code"

        return "store_result"

    # ━━━ Build the Graph ━━━

    graph = StateGraph(GraphState)

    # Add nodes
    graph.add_node("prefilter_requests", prefilter_requests)
    graph.add_node("analyze_intent", analyze_intent)
    graph.add_node("analyze_capture", analyze_capture)
    graph.add_node("retrieve_rag", retrieve_rag)
    graph.add_node("plan_strategy", plan_strategy)
    graph.add_node("generate_code", generate_code)
    graph.add_node("validate_code", validate_code)
    graph.add_node("debug_code", debug_code)
    graph.add_node("store_result", store_result)

    # Define edges with safety gates at each stage
    graph.set_entry_point("prefilter_requests")
    graph.add_edge("prefilter_requests", "analyze_intent")
    graph.add_edge("analyze_intent", "analyze_capture")

    # After analysis: continue only if analysis succeeded
    graph.add_conditional_edges(
        "analyze_capture",
        route_after_analysis,
        {
            "retrieve_rag": "retrieve_rag",
            "store_result": "store_result",
        },
    )

    graph.add_edge("retrieve_rag", "plan_strategy")

    # After strategy: continue only if strategy succeeded
    graph.add_conditional_edges(
        "plan_strategy",
        route_after_strategy,
        {
            "generate_code": "generate_code",
            "store_result": "store_result",
        },
    )

    graph.add_edge("generate_code", "validate_code")

    # Conditional routing after validation
    graph.add_conditional_edges(
        "validate_code",
        route_after_validation,
        {
            "debug_code": "debug_code",
            "store_result": "store_result",
        },
    )

    # Conditional routing after debug
    graph.add_conditional_edges(
        "debug_code",
        route_after_debug,
        {
            "validate_code": "validate_code",
            "store_result": "store_result",
        },
    )

    # Store result → END
    graph.add_edge("store_result", END)

    compiled = graph.compile()
    logger.info("ScrapeGod graph compiled successfully")
    return compiled

