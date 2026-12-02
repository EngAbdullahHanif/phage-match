import csv
import json
from contextlib import contextmanager

import pytest

from openpyxl import Workbook

from scripts import assay_review
from scripts.assay_review import QUEUE_BASE, compare, digest, make_snapshot, review_queue, write_queue
from scripts.build_interactions import QC_FIELDS, read_assays


def mapping(role, name, status):
    return {"role": role, "label_id": name, "genome_id": name, "status": status, "evidence": ""}


def issue(cell, code="unnamed_column"):
    return {"workbook": "fixture.xlsx", "sheet": "binary", "cell": cell, "code": code,
            "severity": "review", "detail": "fixture note"}


def read_csv(path):
    with path.open(newline="") as stream:
        return list(csv.DictReader(stream))


def write_csv(path, rows, fields=None):
    with path.open("w", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields or list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def events(path):
    return [json.loads(line) for line in path.read_text().splitlines()]


def test_unchanged_review_stays_and_changed_workbook_cell_reopens(tmp_path):
    source = tmp_path / "fixture.xlsx"
    workbook = Workbook()
    workbook.active.title = "category"
    workbook.active.append(["host", "sample-a"])
    workbook.active.append(["site-a", 0])
    binary = workbook.create_sheet("binary")
    binary.append(["host", "sample-a"])
    binary.append(["site-a", 0, "first value"])
    workbook.save(source)
    output = tmp_path / "queue.csv"
    history = tmp_path / "queue.history.jsonl"

    def refresh():
        issues = []
        read_assays([source], issues)
        write_queue(output, review_queue([dict(zip(QC_FIELDS, row)) for row in issues], []))
        return read_csv(output)[0]

    row = refresh()
    row.update(decision="reviewed", evidence_reference="Assay note 42", review_note="Owner confirmed")
    write_csv(output, [row])
    unchanged = refresh()
    assert unchanged["decision"] == "reviewed" and unchanged["evidence_reference"] == "Assay note 42"
    assert unchanged["recorded_at_utc"]
    refresh()
    assert len(events(history)) == 1
    binary["C2"] = "second value"
    workbook.save(source)
    reopened = refresh()
    assert reopened["item_id"] == unchanged["item_id"] and reopened["reference"] == "C2"
    assert reopened["source_fingerprint"] != unchanged["source_fingerprint"]
    assert reopened["decision"] == "needs_review" and not reopened["evidence_reference"]
    refresh()
    entries = events(history)
    assert [entry["event"] for entry in entries] == ["decision", "source_changed"]
    assert entries[0]["review_note"] == "Owner confirmed" and entries[0]["evidence_reference"] == "Assay note 42"


def test_legacy_decision_migrates_and_status_change_reopens_same_mapping(tmp_path):
    output = tmp_path / "queue.csv"
    row = dict(zip(QUEUE_BASE, [digest(("crosswalk", "phage", "sample-b", "pending_review")),
                                  "ID mapping", "phage", "sample-b", "pending_review",
                                  "Sample register or documented ID mapping", "reviewed", "Old note"]))
    write_csv(output, [row], QUEUE_BASE)
    write_queue(output, review_queue([], [mapping("phage", "sample-b", "pending_review")]))
    migrated = read_csv(output)[0]
    assert migrated["decision"] == "reviewed" and migrated["review_note"] == "Old note"
    write_queue(output, review_queue([], [mapping("phage", "sample-b", "conflict")]))
    reopened = read_csv(output)[0]
    assert reopened["item_id"] == migrated["item_id"] and reopened["decision"] == "needs_review"
    assert [entry["event"] for entry in events(tmp_path / "queue.history.jsonl")] == ["migrated_decision", "source_changed"]


def test_retry_after_history_saved_does_not_duplicate_a_decision(tmp_path, monkeypatch):
    output = tmp_path / "queue.csv"
    old = mapping("phage", "sample-b", "pending_review")
    write_queue(output, review_queue([], [old]))
    row = read_csv(output)[0]
    row.update(decision="reviewed", evidence_reference="source register")
    write_csv(output, [row])
    original_output = assay_review.atomic_output

    @contextmanager
    def fail_csv_write(path):
        if path == output:
            raise OSError("simulated interruption")
        with original_output(path) as stream:
            yield stream

    changed = mapping("phage", "sample-b", "conflict")
    with monkeypatch.context() as context:
        context.setattr(assay_review, "atomic_output", fail_csv_write)
        with pytest.raises(OSError, match="simulated interruption"):
            write_queue(output, review_queue([], [changed]))
    write_queue(output, review_queue([], [changed]))
    assert read_csv(output)[0]["decision"] == "needs_review"
    assert [entry["event"] for entry in events(tmp_path / "queue.history.jsonl")] == ["decision", "source_changed"]


def test_diff_reports_a_confirmed_alias_and_exact_coverage_change():
    interactions = [{"source_file": "fixture.xlsx", "host_id": "site-a", "phage_id": "sample-b", "binary": "1"}]
    old = make_snapshot(interactions, [mapping("host", "site-a", "matched"),
                                      mapping("phage", "sample-b", "pending_review")], [issue("D2")])
    new = make_snapshot(interactions, [mapping("host", "site-a", "matched"),
                                      mapping("phage", "sample-b", "matched")], [issue("A5", "missing_host_id")])
    result = compare(old, new)
    assert old["observations"] == [["fixture.xlsx", "site-a", "sample-b", False]]
    assert result["confirmed_before"] == 0 and result["confirmed_after"] == 1
    assert result["newly_confirmed"] == 1 and result["no_longer_confirmed"] == 0
    assert result["id_changes"] == [{"role": "phage", "id": "sample-b", "before": "pending_review", "after": "matched"}]
    assert result["new_qc"][0][2] == "A5" and result["resolved_qc"][0][2] == "D2"
