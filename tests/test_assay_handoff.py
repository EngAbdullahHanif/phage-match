import csv
import json

import pytest

from scripts import assay_handoff, assay_review


def queue_item(kind, source, reference, status, decision="pending"):
    return dict(zip(assay_review.QUEUE_BASE, [reference, kind, source, reference, status,
                                             "Source record", decision, "Private note"]))


def snapshot(covered=False):
    return {"version": 1, "observations": [["fixture.xlsx", "site-a", "sample-b", covered]],
            "ids": [["host", "site-a", "matched"], ["phage", "sample-b", "matched" if covered else "pending_review"]],
            "qc": []}


def test_handoff_separates_coverage_and_groups_open_items():
    queue = [
        queue_item("workbook QC", "fixture.xlsx / binary", "D2, D3, D5", "review", "needs_review"),
        queue_item("workbook QC", "fixture.xlsx / binary", "F19", "review", "reviewed"),
        queue_item("ID mapping", "host", "site-p", "genome_missing"),
        queue_item("ID mapping", "host", "site-q", "genome_missing"),
        queue_item("ID mapping", "phage", "file-a", "label_missing"),
    ]
    diff = assay_review.compare(snapshot(), snapshot(True))
    diff["comparison"] = {"before": "earlier.json", "after": "later.json", "same_snapshot": False}
    result = assay_handoff.render_handoff(queue, diff, "queue.csv", "diff.json")
    assert "| Observed pairs | 1 | 1 |" in result
    assert "| Both IDs confirmed | 0 | 1 |" in result
    assert "| Observations with unresolved IDs | 1 | 0 |" in result
    assert "phage sample-b changed from pending review to matched" in result
    assert "Among previously observed pairs, 1 gained confirmed coverage and 0 lost it." in result
    assert "**4 open**, including 1 reopened" in result
    assert "D2:D3, D5 | Reopened." in result
    assert "site-p, site-q" in result
    assert "Local file missing a workbook ID | file-a" in result
    assert "F19" not in result and "Private note" not in result


def test_handoff_labels_a_single_snapshot_and_preserves_input_files(tmp_path):
    baseline = tmp_path / "baseline.json"
    baseline.write_text(json.dumps(snapshot()))
    queue = tmp_path / "queue.csv"
    diff = tmp_path / "diff.json"
    report = tmp_path / "handoff.md"
    with queue.open("w", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=assay_review.QUEUE_BASE)
        writer.writeheader()
        writer.writerow(queue_item("ID mapping", "phage", "sample-b", "genome_missing"))
    assay_review.main(["diff", str(baseline), str(baseline), "--output", str(diff)])
    assert json.loads(diff.read_text())["comparison"]["same_snapshot"] is True
    original_diff = diff.read_bytes()
    assay_handoff.main(["--queue", str(queue), "--diff", str(diff), "--output", str(report)])
    assert "The same snapshot was used on both sides" in report.read_text()
    with pytest.raises(SystemExit) as exc:
        assay_handoff.main(["--queue", str(queue), "--diff", str(diff), "--output", str(diff)])
    assert exc.value.code == 2 and diff.read_bytes() == original_diff
