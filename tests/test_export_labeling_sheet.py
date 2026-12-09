"""Labeling sheet export from eval results."""

import csv
import json
import sys

import pytest
from scripts_importer import load_script

export = load_script("export_labeling_sheet")

RESULTS = {
    "pass1": [
        {"question": "What GPA?", "ground_truth": "3.5", "answer": "A 3.5 GPA [1].",
         "sources": ["https://catalog.usm.edu/a", "https://www.usm.edu/b"],
         "confidence": 0.8500000001},
        {"question": "Parking?", "ground_truth": "Decline", "answer": "I don't know.",
         "sources": [], "confidence": 0.2},
    ]
}


def _read(path):
    with path.open(newline="", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        return reader.fieldnames, list(reader)


def _run(monkeypatch, *argv):
    monkeypatch.setattr(sys, "argv", ["export_labeling_sheet.py", *argv])
    export.main()


def test_sheet_rows_fill_metadata_and_blank_labels():
    rows = export.sheet_rows(RESULTS)
    assert [r["q_id"] for r in rows] == [1, 2]
    assert rows[0]["sources"] == "[1] https://catalog.usm.edu/a; [2] https://www.usm.edu/b"
    assert rows[0]["confidence"] == 0.85
    assert rows[1]["sources"] == ""
    assert all(rows[0][d] == "" for d in export.DIMENSIONS)


def test_writes_identical_sheets_for_both_annotators(tmp_path, monkeypatch):
    results = tmp_path / "eval.json"
    results.write_text(json.dumps(RESULTS))
    _run(monkeypatch, str(results), "--out-dir", str(tmp_path / "labels"))

    a_cols, a_rows = _read(tmp_path / "labels/labels_annotator_a.csv")
    b_cols, b_rows = _read(tmp_path / "labels/labels_annotator_b.csv")
    assert a_cols == b_cols == [
        "q_id", "question", "ground_truth", "answer", "sources", "confidence",
        "correctness", "groundedness", "citation_accuracy", "completeness", "scope",
        "appropriate_refusal", "clarity", "notes",
    ]
    assert a_rows == b_rows
    assert a_rows[0]["answer"] == "A 3.5 GPA [1]."


def test_refuses_to_overwrite_without_force(tmp_path, monkeypatch):
    results = tmp_path / "eval.json"
    results.write_text(json.dumps(RESULTS))
    out = tmp_path / "labels"
    out.mkdir()
    filled = out / "labels_annotator_a.csv"
    filled.write_text("already labeled")

    with pytest.raises(SystemExit):
        _run(monkeypatch, str(results), "--out-dir", str(out))
    assert filled.read_text() == "already labeled"

    _run(monkeypatch, str(results), "--out-dir", str(out), "--force")
    assert _read(filled)[1][0]["question"] == "What GPA?"
