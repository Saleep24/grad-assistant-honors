"""Aggregation logic of the evaluation runner."""

from scripts_importer import load_script


def _row(category="factual_cs", latency=10.0, confidence=0.8, cache_hit=False,
         citation_resolved=True, sources=("https://catalog.usm.edu/",),
         canned_fallback=False):
    return {
        "category": category,
        "latency_s": latency,
        "confidence": confidence,
        "cache_hit": cache_hit,
        "citation_resolved": citation_resolved,
        "sources": list(sources),
        "canned_fallback": canned_fallback,
    }


def test_overall_aggregates():
    runner = load_script("run_evaluation")
    pass1 = [_row(latency=8.0), _row(latency=12.0, citation_resolved=False, sources=())]
    agg = runner.aggregate(pass1, [])
    assert agg["questions"] == 2
    assert agg["mean_latency_s"] == 10.0
    assert agg["median_latency_s"] == 10.0
    assert agg["with_sources"] == 1
    assert agg["citations_resolved"] == 1
    assert "cache_pass_questions" not in agg


def test_category_aggregates():
    runner = load_script("run_evaluation")
    pass1 = [
        _row(category="policy", latency=6.0, confidence=0.8),
        _row(category="policy", latency=10.0, confidence=0.6),
        _row(category="ambiguous", latency=20.0),
    ]
    cats = runner.aggregate(pass1, [])["categories"]
    assert cats["policy"] == {
        "questions": 2,
        "mean_latency_s": 8.0,
        "mean_confidence": 0.7,
        "citations_resolved": 2,
    }
    assert cats["ambiguous"]["questions"] == 1


def test_cache_pass_aggregates():
    runner = load_script("run_evaluation")
    pass2 = [_row(latency=0.4, cache_hit=True), _row(latency=9.0)]
    agg = runner.aggregate([_row()], pass2)
    assert agg["cache_pass_questions"] == 2
    assert agg["cache_pass_hits"] == 1
    assert agg["cache_pass_mean_hit_latency_s"] == 0.4


def test_cache_pass_without_hits_reports_none():
    runner = load_script("run_evaluation")
    agg = runner.aggregate([_row()], [_row(cache_hit=False)])
    assert agg["cache_pass_mean_hit_latency_s"] is None


class _FakeAgent:
    def __init__(self, state):
        self.state = state

    async def ainvoke(self, _state):
        return self.state


async def test_run_one_citation_resolution():
    runner = load_script("run_evaluation")
    resolved = await runner.run_one(
        _FakeAgent({"answer": "x", "sources": ["https://catalog.usm.edu/preview_program.php"]}),
        "q",
    )
    unresolved = await runner.run_one(
        _FakeAgent({"answer": "x", "sources": ["file:///data/bulletin.pdf"]}), "q"
    )
    no_sources = await runner.run_one(_FakeAgent({"answer": "x", "sources": []}), "q")
    assert resolved["citation_resolved"] is True
    assert unresolved["citation_resolved"] is False
    assert no_sources["citation_resolved"] is False


def test_inline_citation_aggregate():
    runner = load_script("run_evaluation")
    pass1 = [_row(), _row()]
    pass1[0]["has_inline_citation"] = True
    assert runner.aggregate(pass1, [])["with_inline_citations"] == 1


async def test_run_one_inline_citation_flag():
    runner = load_script("run_evaluation")
    marked = await runner.run_one(_FakeAgent({"answer": "GPA is 3.0 [1].", "sources": []}), "q")
    plain = await runner.run_one(_FakeAgent({"answer": "GPA is 3.0.", "sources": []}), "q")
    linked = await runner.run_one(_FakeAgent({"answer": "See [1](https://x)", "sources": []}), "q")
    assert marked["has_inline_citation"] is True
    assert plain["has_inline_citation"] is False
    assert linked["has_inline_citation"] is False


def test_misattributed_marker_aggregate():
    runner = load_script("run_evaluation")
    pass1 = [_row(), _row(), _row()]
    pass1[0]["misattributed_markers"] = 2
    pass1[1]["misattributed_markers"] = 1
    assert runner.aggregate(pass1, [])["misattributed_markers"] == 3


async def test_run_one_misattributed_marker_count():
    runner = load_script("run_evaluation")
    flagged = await runner.run_one(
        _FakeAgent({"answer": "x", "sources": [], "misattributed_markers": [2, 3]}), "q"
    )
    clean = await runner.run_one(_FakeAgent({"answer": "x", "sources": []}), "q")
    assert flagged["misattributed_markers"] == 2
    assert clean["misattributed_markers"] == 0


def test_strip_contexts():
    runner = load_script("run_evaluation")
    rows = runner._strip_contexts([{"a": 1, "contexts": ["big text"]}])
    assert rows == [{"a": 1}]


def test_score_values_dict_like():
    runner = load_script("run_evaluation")
    assert runner._score_values({"faithfulness": 0.91234}) == {"faithfulness": 0.9123}
