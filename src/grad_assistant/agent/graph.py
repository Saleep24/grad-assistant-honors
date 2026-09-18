"""LangGraph state machine implementing the CRAG agent flow.

Flow:
  classify
    → cache_lookup (SIMPLE only)              ──hit──→ END
                                              ──miss─→ retrieve
    → retrieve (MODERATE / COMPLEX)
  retrieve → evaluate
    → generate (sufficient or after retry)
    → reformulate+retry once if insufficient
  generate → validate
    → cache_write (faithful + cacheable + high confidence) → END
    → fallback (unfaithful) → END
"""

from __future__ import annotations

from langgraph.graph import END, StateGraph

from grad_assistant.agent.nodes import (
    AgentState,
    make_cache_lookup_node,
    make_cache_write_node,
    make_classify_node,
    make_evaluate_node,
    make_fallback_node,
    make_generate_node,
    make_retrieve_node,
    make_validate_node,
)
from grad_assistant.config import Settings
from grad_assistant.core.protocols import CacheJudge, LLMProvider, Retriever, SemanticCache


def build_graph(
    llm: LLMProvider,
    retriever: Retriever,
    cache: SemanticCache,
    judge: CacheJudge,
    settings: Settings,
    canonical_source_url: str = "",
) -> StateGraph:
    """Construct the CRAG agent graph with all dependencies injected."""

    classify = make_classify_node(llm)
    cache_lookup = make_cache_lookup_node(cache, judge, settings)
    cache_write = make_cache_write_node(cache, settings)
    retrieve = make_retrieve_node(retriever, canonical_source_url=canonical_source_url)
    evaluate = make_evaluate_node(llm)
    generate = make_generate_node(llm)
    validate = make_validate_node(llm)
    fallback = make_fallback_node(llm)

    graph = StateGraph(AgentState)

    graph.add_node("classify", classify)
    graph.add_node("cache_lookup", cache_lookup)
    graph.add_node("cache_write", cache_write)
    graph.add_node("retrieve", retrieve)
    graph.add_node("evaluate", evaluate)
    graph.add_node("generate", generate)
    graph.add_node("validate", validate)
    graph.add_node("fallback", fallback)

    graph.set_entry_point("classify")

    # classify → cache_lookup (SIMPLE) or retrieve (MODERATE/COMPLEX)
    graph.add_conditional_edges(
        "classify",
        _route_after_classify,
        {"cache_lookup": "cache_lookup", "retrieve": "retrieve"},
    )

    # cache_lookup → END (hit) or retrieve (miss)
    graph.add_conditional_edges(
        "cache_lookup",
        _route_after_cache_lookup,
        {"end": END, "retrieve": "retrieve"},
    )

    graph.add_edge("retrieve", "evaluate")

    graph.add_conditional_edges(
        "evaluate",
        _route_after_evaluate,
        {"generate": "generate", "retry": "retrieve", "generate_uncertain": "generate"},
    )

    graph.add_edge("generate", "validate")

    # validate → cache_write (faithful) or fallback (unfaithful)
    graph.add_conditional_edges(
        "validate",
        _route_after_validate,
        {"cache_write": "cache_write", "fallback": "fallback"},
    )

    graph.add_edge("cache_write", END)
    graph.add_edge("fallback", END)

    return graph.compile()


# --- Routing functions ---


def _route_after_classify(state: AgentState) -> str:
    if state.get("classification") == "SIMPLE":
        return "cache_lookup"
    return "retrieve"


def _route_after_cache_lookup(state: AgentState) -> str:
    if state.get("cached"):
        return "end"
    return "retrieve"


def _route_after_evaluate(state: AgentState) -> str:
    if state.get("is_sufficient"):
        return "generate"
    # evaluate increments retry_count on each insufficient verdict
    if state.get("retry_count", 0) <= 1:
        return "retry"
    return "generate_uncertain"


def _route_after_validate(state: AgentState) -> str:
    if state.get("is_faithful", True):
        return "cache_write"
    return "fallback"
