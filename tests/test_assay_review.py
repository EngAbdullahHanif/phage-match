import csv

from scripts.assay_review import compare, make_snapshot, review_queue, write_queue


def mapping(role, name, status):
    return {"role": role, "label_id": name, "genome_id": name, "status": status, "evidence": ""}


def issue(cell, code="unnamed_column"):
    return {"workbook": "fixture.xlsx", "sheet": "binary", "cell": cell, "code": code,
            "severity": "review", "detail": "fixture note"}


def test_review_queue_preserves_notes_for_regenerated_items(tmp_path):
    output = tmp_path / "queue.csv"
    qc = [issue("D2"), issue("D3"), issue("B9", "missing_host_id")]
    crosswalk = [mapping("host", "sample-a", "matched"), mapping("phage", "sample-b", "pending_review")]
    write_queue(output, review_queue(qc, crosswalk))

    def entries():
        with output.open(newline="") as stream:
            return list(csv.DictReader(stream))

    row = next(item for item in entries() if item["reference"] == "D2, D3")
    text = output.read_text().replace("Column name and intended use,pending,", "Column name and intended use,reviewed,Owner confirmed")
    output.write_text(text)
    write_queue(output, review_queue(qc + [issue("D4")], crosswalk))
    refreshed = next(item for item in entries() if item["item_id"] == row["item_id"])
    assert refreshed["reference"] == "D2, D3, D4"
    assert refreshed["decision"] == "reviewed"
    assert refreshed["review_note"] == "Owner confirmed"
    assert len(entries()) == 3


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
