"""Create a local assay review queue and compare report snapshots by ID."""

import argparse
import csv
import hashlib
import json
import re
from collections import defaultdict
from pathlib import Path


INTERACTION_KEYS = ("source_file", "host_id", "phage_id")
CROSSWALK_KEYS = ("role", "label_id", "genome_id", "status", "evidence")
QC_KEYS = ("workbook", "sheet", "cell", "severity", "code", "detail")
QUEUE_FIELDS = ("item_id", "kind", "source", "reference", "status", "evidence_needed", "decision", "review_note")
QC_EVIDENCE = {
    "unnamed_column": "Column name and intended use",
    "missing_host_id": "Source record or confirmation that the row is a summary",
    "header_mismatch": "Original workbook or explanation of the differing headers",
}


def read_rows(path, required):
    with path.open(newline="", encoding="utf-8-sig") as stream:
        reader = csv.DictReader(stream)
        missing = set(required) - set(reader.fieldnames or ())
        if missing:
            raise ValueError(f"{path} is missing columns: {', '.join(sorted(missing))}")
        return list(reader)


def row_key(row, fields):
    return tuple(row[field] for field in fields)


def qc_groups(qc):
    groups = defaultdict(list)
    for row in qc:
        cell = re.fullmatch(r"([A-Z]+)([0-9]+)", row["cell"])
        location = row["cell"]
        if cell and row["code"] == "unnamed_column":
            location = cell[1]
        if cell and row["code"] == "missing_host_id":
            location = cell[2]
        groups[(*row_key(row, ("workbook", "sheet", "code", "severity")), location)].append(row["cell"])
    return groups


def review_queue(qc, crosswalk):
    for key, cells in sorted(qc_groups(qc).items()):
        workbook, sheet, code, severity, _ = key
        yield key, ("workbook QC", f"{workbook} / {sheet}", ", ".join(filter(None, cells)), severity,
                    QC_EVIDENCE.get(code, "Corrected workbook or source record"))
    for row in crosswalk:
        if row["status"] == "matched":
            continue
        role, label, genome, status, evidence = row_key(row, CROSSWALK_KEYS)
        reference = label or genome
        needed = "Sample register or documented ID mapping"
        if evidence:
            needed = f"{needed}. Current evidence: {evidence}"
        yield ("crosswalk", role, reference, status), ("ID mapping", role, reference, status, needed)


def write_queue(path, items):
    previous = {row["item_id"]: row for row in read_rows(path, QUEUE_FIELDS)} if path.is_file() else {}
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.writer(stream)
        writer.writerow(QUEUE_FIELDS)
        for key, fields in items:
            identifier = hashlib.sha256(json.dumps(key).encode()).hexdigest()
            existing = previous.get(identifier, {})
            writer.writerow((identifier, *fields, existing.get("decision", "pending"), existing.get("review_note", "")))


def make_snapshot(interactions, crosswalk, qc):
    covered_ids = {(row["role"], row["label_id"]) for row in crosswalk if row["status"] == "matched"}
    pairs = {row_key(row, INTERACTION_KEYS) for row in interactions}
    return {
        "version": 1,
        "observations": [[*pair, ("host", pair[1]) in covered_ids and ("phage", pair[2]) in covered_ids]
                         for pair in sorted(pairs)],
        "ids": sorted({(row["role"], row["label_id"], row["status"]) for row in crosswalk if row["label_id"]}),
        "qc": sorted({row_key(row, QC_KEYS[:-1]) for row in qc}),
    }


def compare(before, after):
    if before.get("version") != 1 or after.get("version") != 1:
        raise ValueError("Expected version 1 assay snapshots")
    old = {tuple(row[:3]): row[3] for row in before["observations"]}
    new = {tuple(row[:3]): row[3] for row in after["observations"]}
    common = old.keys() & new.keys()
    old_ids = {(role, name): status for role, name, status in before["ids"]}
    new_ids = {(role, name): status for role, name, status in after["ids"]}
    old_qc = set(map(tuple, before["qc"]))
    new_qc = set(map(tuple, after["qc"]))
    return {
        "observations_before": len(old), "observations_after": len(new),
        "confirmed_before": sum(old.values()), "confirmed_after": sum(new.values()),
        "new_observations": len(new.keys() - old.keys()), "removed_observations": len(old.keys() - new.keys()),
        "newly_confirmed": sum(new[key] and not old[key] for key in common),
        "no_longer_confirmed": sum(old[key] and not new[key] for key in common),
        "id_changes": [{"role": key[0], "id": key[1], "before": old_ids.get(key), "after": new_ids.get(key)}
                       for key in sorted(old_ids.keys() | new_ids.keys()) if old_ids.get(key) != new_ids.get(key)],
        "new_qc": sorted(new_qc - old_qc), "resolved_qc": sorted(old_qc - new_qc),
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    queue = commands.add_parser("queue", help="Create or refresh the private review CSV")
    snapshot = commands.add_parser("snapshot", help="Capture coverage and QC without copying assay scores")
    diff = commands.add_parser("diff", help="Compare two snapshots and report changes")
    for command in (queue, snapshot):
        command.add_argument("--qc", type=Path, default=Path("reports/assay_qc.csv"))
        command.add_argument("--crosswalk", type=Path, default=Path("data/meta_data/id_crosswalk.csv"))
    queue.add_argument("--output", type=Path, default=Path("reports/assay_review_queue.csv"))
    snapshot.add_argument("--interactions", type=Path, default=Path("data/interim/interactions.csv"))
    snapshot.add_argument("--output", type=Path, required=True)
    diff.add_argument("before", type=Path)
    diff.add_argument("after", type=Path)
    diff.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        sources = (args.before, args.after) if args.command == "diff" else (args.qc, args.crosswalk)
        if args.command == "snapshot":
            sources += (args.interactions,)
        if args.output.resolve() in {path.resolve() for path in sources}:
            raise ValueError("Choose an output path separate from all inputs")
        if args.command == "diff":
            result = compare(*(json.loads(path.read_text(encoding="utf-8")) for path in sources))
        else:
            qc = read_rows(args.qc, QC_KEYS)
            crosswalk = read_rows(args.crosswalk, CROSSWALK_KEYS)
            if args.command == "queue":
                write_queue(args.output, review_queue(qc, crosswalk))
                return
            result = make_snapshot(read_rows(args.interactions, INTERACTION_KEYS), crosswalk, qc)
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    except (OSError, ValueError, KeyError) as exc:
        parser.exit(2, f"Assay review error: {exc}\n")


if __name__ == "__main__":
    main()
