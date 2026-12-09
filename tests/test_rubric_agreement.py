"""Rubric agreement: kappa, desired-label match rates, and calibration pairs."""

import csv
import json
import sys

import pytest
from scripts_importer import load_script

agree = load_script("rubric_agreement")
cal = load_script("calibration_report")

DIMS = list(agree.LABELS)


def _sheet(path, rows):
    with path.open("w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=["q_id", "question", "confidence", *DIMS, "notes"])
        writer.writeheader()
        for q_id, conf, labels in rows:
            row = {"q_id": q_id, "question": f"Q{q_id}", "confidence": conf, "notes": ""}
            row.update({d: "" for d in DIMS})
            row.update(labels)
            writer.writerow(row)
    return path


GOOD = {"correctness": "Correct", "groundedness": "All supported",
        "citation_accuracy": "All accurate", "completeness": "Complete",
        "scope": "Not applicable", "appropriate_refusal": "Appropriate", "clarity": "Clear"}


def test_kappa_matches_hand_computation():
    a = ["Correct", "Correct", "Incorrect", "Incorrect"]
    b = ["Correct", "Incorrect", "Incorrect", "Incorrect"]
    # observed 0.75, expected 0.5*0.25 + 0.5*0.75 = 0.5
    assert agree.cohens_kappa(a, b) == pytest.approx(0.5)


def test_kappa_perfect_and_undefined():
    assert agree.cohens_kappa(["Clear", "Unclear"], ["Clear", "Unclear"]) == 1.0
    assert agree.cohens_kappa(["Clear", "Clear"], ["Clear", "Clear"]) is None
    assert agree.cohens_kappa([], []) is None


def test_kappa_below_chance_is_negative():
    assert agree.cohens_kappa(["Clear", "Unclear"], ["Unclear", "Clear"]) < 0


def test_normalize_is_case_insensitive_and_rejects_typos():
    assert agree.normalize("correctness", " partly CORRECT ", "1") == "Partly correct"
    assert agree.normalize("scope", "N/A", "1") == "Not applicable"
    assert agree.normalize("clarity", "", "1") is None
    with pytest.raises(ValueError, match="q_id 3, correctness"):
        agree.normalize("correctness", "Mostly right", "3")


def test_match_rate_counts_either_desired_scope_label():
    labels = ["Correct scope", "Not applicable", "Wrong scope", "Not applicable"]
    assert agree.match_rate(labels, "scope") == 0.75
    assert agree.match_rate([], "scope") is None


def test_agreement_report_skips_blank_labels(tmp_path):
    a = agree.read_sheet(_sheet(tmp_path / "a.csv", [
        ("1", 0.8, GOOD),
        ("2", 0.7, {**GOOD, "clarity": "Unclear"}),
        ("3", 0.6, {**GOOD, "clarity": ""}),
    ]))
    b = agree.read_sheet(_sheet(tmp_path / "b.csv", [
        ("1", 0.8, GOOD),
        ("2", 0.7, {**GOOD, "clarity": "Unclear"}),
        ("3", 0.6, {**GOOD, "clarity": "Clear"}),
    ]))
    clarity = agree.agreement_report(a, b)["clarity"]
    assert clarity["n_both"] == 2
    assert clarity["kappa"] == 1.0
    assert clarity["match_rate_a"] == 0.5
    assert clarity["match_rate_b"] == pytest.approx(2 / 3)


def test_read_sheet_reports_missing_columns(tmp_path):
    path = tmp_path / "bad.csv"
    path.write_text("q_id,confidence,correctness\n1,0.8,Correct\n")
    with pytest.raises(ValueError, match="missing columns"):
        agree.read_sheet(path)


def test_correct_requires_correct_and_appropriate():
    assert agree.is_correct(GOOD) is True
    assert agree.is_correct({**GOOD, "correctness": "Partly correct"}) is False
    assert agree.is_correct({**GOOD, "appropriate_refusal": "Over-refused"}) is False
    assert agree.is_correct({**GOOD, "correctness": None}) is None


def test_calibration_rows_agreed_drops_disputes(tmp_path):
    a = agree.read_sheet(_sheet(tmp_path / "a.csv", [
        ("1", 0.85, GOOD),
        ("2", 0.6, {**GOOD, "correctness": "Incorrect"}),
        ("10", 0.7, GOOD),
    ]))
    b = agree.read_sheet(_sheet(tmp_path / "b.csv", [
        ("1", 0.85, GOOD),
        ("2", 0.6, {**GOOD, "correctness": "Incorrect"}),
        ("10", 0.7, {**GOOD, "appropriate_refusal": "Should have refused"}),
    ]))
    rows, disputed = agree.calibration_rows(a, b, "agreed")
    assert [(r["q_id"], r["confidence"], r["correct"]) for r in rows] == [
        ("1", 0.85, True), ("2", 0.6, False)
    ]
    assert disputed == ["10"]

    rows_a, _ = agree.calibration_rows(a, b, "a")
    assert [r["correct"] for r in rows_a] == [True, False, True]


def test_main_writes_pairs_calibration_report_accepts(tmp_path, monkeypatch, capsys):
    unclear = {**GOOD, "clarity": "Unclear"}
    wrong = {**GOOD, "correctness": "Incorrect"}
    a = _sheet(tmp_path / "a.csv", [("1", 0.85, GOOD), ("2", 0.6, unclear)])
    b = _sheet(tmp_path / "b.csv", [("1", 0.85, GOOD), ("2", 0.6, wrong)])
    out = tmp_path / "pairs.json"
    monkeypatch.setattr(sys, "argv", ["rubric_agreement.py", "--a", str(a), "--b", str(b),
                                      "--pairs-out", str(out)])
    agree.main()

    printed = capsys.readouterr().out
    assert "correctness" in printed and "q_ids 2" in printed
    assert cal.pairs_from_eval(json.loads(out.read_text())) == [(0.85, 1)]
