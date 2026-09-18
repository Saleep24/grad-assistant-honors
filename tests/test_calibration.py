"""Calibration pair collection, isotonic fit, and threshold suggestion."""

from scripts_importer import load_script

cal = load_script("calibration_report")


def test_pairs_from_feedback():
    entries = [
        {"verdict": "up", "confidence": 0.9},
        {"verdict": "down", "confidence": 0.7},
        {"verdict": "incorrect", "confidence": 0.8},
        {"verdict": "up"},
        {"other": "row"},
    ]
    assert cal.pairs_from_feedback(entries) == [(0.9, 1), (0.7, 0), (0.8, 0)]


def test_pairs_from_eval_requires_manual_labels():
    results = {"pass1": [
        {"confidence": 0.8, "correct": True},
        {"confidence": 0.6, "correct": False},
        {"confidence": 0.7},
    ]}
    assert cal.pairs_from_eval(results) == [(0.8, 1), (0.6, 0)]


def test_isotonic_fit_is_monotone():
    pairs = [(0.6, 0), (0.65, 1), (0.7, 0), (0.8, 1), (0.85, 1), (0.9, 1)]
    fit = cal.isotonic_fit(pairs)
    values = [v for _, _, v in fit]
    assert values == sorted(values)
    assert cal.calibrated(fit, 0.6) <= cal.calibrated(fit, 0.9)


def test_isotonic_pools_violators():
    # 0.9-confidence answers wrong, 0.6-confidence right: pooled to one flat block
    pairs = [(0.6, 1), (0.9, 0)]
    fit = cal.isotonic_fit(pairs)
    assert len(fit) == 1
    assert fit[0][2] == 0.5


def test_brier_score():
    assert cal.brier_score([(1.0, 1), (0.0, 0)]) == 0.0
    assert cal.brier_score([(1.0, 0)]) == 1.0


def test_suggest_threshold():
    fit = [(0.6, 0.7, 0.5), (0.7, 0.85, 0.92), (0.85, 0.95, 1.0)]
    assert cal.suggest_threshold(fit, 0.9) == 0.7
    assert cal.suggest_threshold(fit, 1.1) is None


def test_reliability_bins():
    pairs = [(0.85, 1), (0.9, 1), (0.65, 0)]
    rows = cal.reliability_bins(pairs)
    assert rows[-1]["count"] == 2
    assert rows[-1]["observed_accuracy"] == 1.0
    assert rows[0]["observed_accuracy"] == 0.0
