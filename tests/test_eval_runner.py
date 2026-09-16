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
