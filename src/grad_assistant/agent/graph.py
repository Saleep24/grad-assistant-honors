"""LangGraph state machine implementing the CRAG agent flow.

Flow:
  classify → [cache_lookup if SIMPLE] → retrieve → evaluate
  → [generate if sufficient | reformulate+retry if insufficient]
  → validate → [respond if faithful | fallback if not]
"""

from __future__ import annotations

from langgraph.graph import END, StateGraph

from grad_assistant.agent.nodes import (
    AgentState,
    make_cache_lookup_node,
    make_classify_node,
    make_evaluate_node,
    make_fallback_node,
    make_generate_node,
    make_retrieve_node,
    make_validate_node,
)
from grad_assistant.core.protocols import LLMProvider, Retriever
from grad_assistant.retrieval.cache import ResponseCache


def build_graph(
    llm: LLMProvider,
    retriever: Retriever,
    cache: ResponseCache,
    canonical_source_url: str = "",
) -> StateGraph:
    """Construct the CRAG agent graph with all dependencies injected."""

    # Create node functions with their dependencies
    classify = make_classify_node(llm)
    cache_lookup = make_cache_lookup_node(cache)
    retrieve = make_retrieve_node(retriever, canonical_source_url=canonical_source_url)
    evaluate = make_evaluate_node(llm)
    generate = make_generate_node(llm)
    validate = make_validate_node(llm)
    fallback = make_fallback_node(llm)

    # Build the graph
    graph = StateGraph(AgentState)

    graph.add_node("classify", classify)
    graph.add_node("cache_lookup", cache_lookup)
    graph.add_node("retrieve", retrieve)
    graph.add_node("evaluate", evaluate)
    graph.add_node("generate", generate)
    graph.add_node("validate", validate)
    graph.add_node("fallback", fallback)

    # Entry point
    graph.set_entry_point("classify")

    # classify → cache_lookup (simple) or retrieve (moderate/complex)
    graph.add_conditional_edges(
        "classify",
        _route_after_classify,
        {"cache_lookup": "cache_lookup", "retrieve": "retrieve"},
    )

    # cache_lookup → END (if hit) or retrieve (if miss)
    graph.add_conditional_edges(
        "cache_lookup",
        _route_after_cache,
        {"end": END, "retrieve": "retrieve"},
    )

    # retrieve → evaluate
    graph.add_edge("retrieve", "evaluate")

    # evaluate → generate (sufficient) or generate anyway with low confidence (insufficient)
    graph.add_conditional_edges(
        "evaluate",
        _route_after_evaluate,
        {"generate": "generate", "retry": "retrieve", "generate_uncertain": "generate"},
    )

    # generate → validate
    graph.add_edge("generate", "validate")

    # validate → END (faithful) or fallback (unfaithful)
    graph.add_conditional_edges(
        "validate",
        _route_after_validate,
        {"end": END, "fallback": "fallback"},
    )

    # fallback → END
    graph.add_edge("fallback", END)

    return graph.compile()


# --- Routing functions ---


def _route_after_classify(state: AgentState) -> str:
    if state.get("classification") == "SIMPLE":
        return "cache_lookup"
    return "retrieve"


def _route_after_cache(state: AgentState) -> str:
    if state.get("cached"):
        return "end"
    return "retrieve"


def _route_after_evaluate(state: AgentState) -> str:
    if state.get("is_sufficient"):
        return "generate"
    retry_count = state.get("retry_count", 0)
    if retry_count < 1:
        return "retry"
    # Give up retrying, generate with whatever we have
    return "generate_uncertain"


def _route_after_validate(state: AgentState) -> str:
    if state.get("is_faithful", True):
        return "end"
    return "fallback"
