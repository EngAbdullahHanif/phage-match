"""Create a local assay review queue and compare report snapshots by ID."""

import argparse
import csv
import hashlib
import json
import os
import re
from collections import defaultdict
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from tempfile import NamedTemporaryFile


INTERACTION_KEYS = ("source_file", "host_id", "phage_id")
CROSSWALK_KEYS = ("role", "label_id", "genome_id", "status", "evidence")
QC_KEYS = ("workbook", "sheet", "cell", "severity", "code", "detail")
QUEUE_BASE = ("item_id", "kind", "source", "reference", "status", "evidence_needed", "decision", "review_note")
QUEUE_FIELDS = (*QUEUE_BASE, "evidence_reference", "recorded_at_utc", "source_fingerprint")
PENDING = {"", "pending", "needs_review"}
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
        groups[(*row_key(row, ("workbook", "sheet", "code", "severity")), location)].append(row)
    return groups


def digest(value):
    return hashlib.sha256(json.dumps(value).encode()).hexdigest()


@dataclass(frozen=True)
class ReviewItem:
    item_id: str
    legacy_id: str
    fields: tuple
    fingerprint: str


def review_queue(qc, crosswalk):
    for key, rows in sorted(qc_groups(qc).items()):
        workbook, sheet, code, severity, location = key
        fields = ("workbook QC", f"{workbook} / {sheet}", ", ".join(row["cell"] for row in rows if row["cell"]),
                  severity, QC_EVIDENCE.get(code, "Corrected workbook or source record"))
        fingerprint = digest(sorted((*row_key(row, QC_KEYS), row.get("source_fingerprint", "")) for row in rows))
        yield ReviewItem(digest(("qc", workbook, sheet, code, location)), digest(key), fields, fingerprint)
    for row in crosswalk:
        if row["status"] == "matched":
            continue
        role, label, genome, status, evidence = row_key(row, CROSSWALK_KEYS)
        source = label or genome
        needed = "Sample register or documented ID mapping"
        if evidence:
            needed = f"{needed}. Current evidence: {evidence}"
        fields = ("ID mapping", role, source, status, needed)
        yield ReviewItem(digest(("crosswalk", role, label, "" if label else genome)),
                         digest(("crosswalk", role, source, status)), fields,
                         digest((*row_key(row, CROSSWALK_KEYS), row.get("path", ""))))


@contextmanager
def atomic_output(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(mode="w", encoding="utf-8", newline="", dir=path.parent, delete=False) as stream:
        temporary = Path(stream.name)
        try:
            yield stream
            stream.close()
            os.replace(temporary, path)
        finally:
            temporary.unlink(missing_ok=True)


@contextmanager
def queue_refresh_lock(history_path):
    history_path.parent.mkdir(parents=True, exist_ok=True)
    lock = history_path.with_suffix(history_path.suffix + ".lock")
    try:
        lock.touch(exist_ok=False)
    except FileExistsError as exc:
        raise ValueError(f"Queue refresh lock already exists: {lock}") from exc
    try:
        yield
    finally:
        lock.unlink()


def write_queue(path, items, history_path=None):
    history_path = history_path or path.with_suffix(".history.jsonl")
    if history_path.resolve() == path.resolve():
        raise ValueError("Queue and history must use different paths")
    with queue_refresh_lock(history_path):
        refresh_queue(path, list(items), history_path)


def refresh_queue(path, items, history_path):
    indexed = {key: item for item in items for key in (item.item_id, item.legacy_id)}
    history = []
    if history_path.is_file():
        with history_path.open(encoding="utf-8") as stream:
            history = [json.loads(line) for line in stream if line.strip()]
    latest = {event["item_id"]: event for event in history}
    now = datetime.now(timezone.utc).isoformat(timespec="microseconds")
    decision_fields = ("item_id", "source_fingerprint", "decision", "evidence_reference", "review_note")
    recorded = {row_key(event, (*decision_fields, "recorded_at_utc")) for event in history}
    decision_versions = {entry[:-1] for entry in recorded}

    def record(identifier, fingerprint, decision, evidence, note, *, event="decision"):
        entry = {"item_id": identifier, "source_fingerprint": fingerprint, "event": event,
                 "decision": decision, "evidence_reference": evidence, "review_note": note}
        previous = latest.get(identifier)
        if not previous or any(previous.get(key) != value for key, value in entry.items()):
            entry["recorded_at_utc"] = now
            history.append(entry)
            latest[identifier] = entry

    previous_rows = read_rows(path, QUEUE_BASE) if path.is_file() else []
    drafts = {}
    for row in previous_rows:
        decision = row["decision"].strip()
        old_id = row["item_id"]
        item = indexed.get(old_id)
        identifier = item.item_id if item else old_id
        fingerprint = row.get("source_fingerprint", "")
        legacy = "source_fingerprint" not in row
        if legacy and item and row_key(row, QUEUE_BASE[1:6]) == item.fields:
            # Older queue rows can be preserved when their displayed evidence still matches.
            fingerprint = item.fingerprint
        evidence, note = row.get("evidence_reference", ""), row["review_note"]
        if decision in PENDING:
            if item and fingerprint == item.fingerprint:
                drafts[identifier] = (evidence, note)
            continue
        values = (identifier, fingerprint, decision, evidence, note)
        already_recorded = (*values, row.get("recorded_at_utc", "")) in recorded
        recent = latest.get(identifier)
        retry_after_history_write = recent and recent["source_fingerprint"] != fingerprint and values in decision_versions
        if not (already_recorded or retry_after_history_write):
            record(*values, event="migrated_decision" if legacy else "decision")

    queue_rows = []
    for item in items:
        event = latest.get(item.item_id)
        if event and event["source_fingerprint"] != item.fingerprint:
            record(item.item_id, item.fingerprint, "needs_review", "", "", event="source_changed")
            event = latest[item.item_id]
        state = event or {}
        decision = state.get("decision", "pending")
        evidence, note = state.get("evidence_reference", ""), state.get("review_note", "")
        if decision in PENDING and item.item_id in drafts:
            evidence, note = drafts[item.item_id]
        queue_rows.append((item.item_id, *item.fields, decision, note, evidence,
                           state.get("recorded_at_utc", ""), item.fingerprint))

    with atomic_output(history_path) as stream:
        for entry in history:
            stream.write(json.dumps(entry, ensure_ascii=False) + "\n")
    with atomic_output(path) as stream:
        writer = csv.writer(stream)
        writer.writerow(QUEUE_FIELDS)
        writer.writerows(queue_rows)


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
    queue.add_argument("--history", type=Path, help="History JSONL path. Defaults to the queue's stem plus .history.jsonl")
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
            result["comparison"] = {"before": args.before.name, "after": args.after.name,
                                    "same_snapshot": args.before.resolve() == args.after.resolve()}
        else:
            qc = read_rows(args.qc, QC_KEYS)
            crosswalk = read_rows(args.crosswalk, CROSSWALK_KEYS)
            if args.command == "queue":
                history_path = args.history or args.output.with_suffix(".history.jsonl")
                if history_path.resolve() in {path.resolve() for path in sources}:
                    raise ValueError("Choose a history path separate from all inputs")
                write_queue(args.output, review_queue(qc, crosswalk), history_path)
                return
            result = make_snapshot(read_rows(args.interactions, INTERACTION_KEYS), crosswalk, qc)
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    except (OSError, ValueError, KeyError) as exc:
        parser.exit(2, f"Assay review error: {exc}\n")


if __name__ == "__main__":
    main()
