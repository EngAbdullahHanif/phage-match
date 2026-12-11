"""Summarize private assay review items and the latest coverage comparison."""

import argparse
import json
import re
from collections import defaultdict
from itertools import groupby
from pathlib import Path

from scripts.assay_review import PENDING, QUEUE_BASE, atomic_output, read_rows
from scripts.assay_signoff import DEFAULT_RECORD, DEFAULT_WORKBOOK_DIR, check_workbooks, read_record


COUNTS = ("observations_before", "observations_after", "confirmed_before", "confirmed_after",
          "new_observations", "removed_observations", "newly_confirmed", "no_longer_confirmed")
STATUS_LABELS = {
    "genome_missing": "Workbook ID missing a confirmed file",
    "label_missing": "Local file missing a workbook ID",
    "pending_review": "Mapping awaiting evidence",
    "conflict": "Competing ID mappings",
}


def md_text(value):
    return re.sub(r"([\\`*_\[\]|<>])", r"\\\1", " ".join(str(value).split()))


def compact_cells(reference):
    """Condense adjacent Excel cells while retaining every cell's location."""
    columns = defaultdict(set)
    other = []
    for value in filter(None, (cell.strip() for cell in reference.split(","))):
        match = re.fullmatch(r"([A-Z]+)([1-9][0-9]*)", value)
        if match:
            columns[match[1]].add(int(match[2]))
        else:
            other.append(value)
    formatted = []
    for column, rows in columns.items():
        for _, group in groupby(enumerate(sorted(rows)), key=lambda entry: entry[1] - entry[0]):
            run = [row for _, row in group]
            start = f"{column}{run[0]}"
            formatted.append(f"{start}:{column}{run[-1]}" if len(run) > 1 else start)
    return ", ".join([*formatted, *other]) or "Worksheet level"


def render_signoff(record, versions):
    status = "Pending assay-owner review"
    if record["status"] == "approved":
        if all(version[2] == "Matches record" for version in versions):
            status = "Rubric approved for the recorded workbook versions"
        else:
            status = "Re-review required because a recorded workbook changed or is missing"
    lines = ["", "## Assay rubric sign-off", "", f"**{status}.**", ""]
    if record["status"] == "approved":
        lines.extend((
            f"- Recorded reviewer · {md_text(record['reviewed_by'])}",
            f"- Review date · {md_text(record['reviewed_on'])}",
            f"- Rubric reference · {md_text(record['rubric_reference'])}",
            f"- Approval evidence · {md_text(record['approval_reference'])}",
            "",
        ))
    lines.extend(("| Workbook | Recorded SHA-256 | Version check |", "| --- | --- | --- |"))
    lines.extend(f"| {md_text(name)} | `{checksum}` | {status} |" for name, checksum, status in versions)
    lines.extend(("", "### Open assay questions", ""))
    lines.extend(f"- {md_text(question)}" for question in record["open_questions"])
    if not record["open_questions"]:
        lines.append("The record lists no open assay questions.")
    lines.extend(("", "Rubric approval applies to assay interpretation. File mappings are reviewed separately."))
    return "\n".join(lines)


def render_handoff(queue, diff, queue_name, diff_name, *, signoff_section=None):
    counts = {key: diff[key] for key in COUNTS}
    if any(type(value) is not int or value < 0 for value in counts.values()):
        raise ValueError("Inventory diff counts must be nonnegative integers")
    for stage in ("before", "after"):
        if counts[f"confirmed_{stage}"] > counts[f"observations_{stage}"]:
            raise ValueError(f"Confirmed coverage exceeds observations in the {stage} snapshot")
    if counts["observations_before"] + counts["new_observations"] - counts["removed_observations"] != counts["observations_after"]:
        raise ValueError("Observation totals disagree with the added and removed counts")

    open_rows = [row for row in queue if row["decision"].strip() in PENDING]
    reopened = sum(row["decision"].strip() == "needs_review" for row in open_rows)
    lines = ["# Assay-owner handoff", "", "## Coverage and audit changes", "",
             "Confirmed coverage means both IDs in an observation have confirmed local file mappings.", "",
             "| Measure | Before | After |", "| --- | ---: | ---: |"]
    for label, key in (("Observed pairs", "observations"), ("Both IDs confirmed", "confirmed")):
        lines.append(f"| {label} | {counts[f'{key}_before']:,} | {counts[f'{key}_after']:,} |")
    unresolved = [counts[f"observations_{stage}"] - counts[f"confirmed_{stage}"] for stage in ("before", "after")]
    lines.extend((f"| Observations with unresolved IDs | {unresolved[0]:,} | {unresolved[1]:,} |", ""))

    comparison = diff.get("comparison")
    if comparison and comparison.get("same_snapshot"):
        lines.append("The same snapshot was used on both sides. A second audit snapshot is needed to measure changes over time.")
    else:
        if comparison:
            lines.append(f"Compared {md_text(comparison['before'])} with {md_text(comparison['after'])}.")
        else:
            lines.append("This inventory diff has unrecorded snapshot names.")
        lines.extend(("", f"- Added {counts['new_observations']:,} observed pairs and removed {counts['removed_observations']:,}.",
                      f"- Among previously observed pairs, {counts['newly_confirmed']:,} gained confirmed coverage "
                      f"and {counts['no_longer_confirmed']:,} lost it.",
                      f"- Added {len(diff['new_qc']):,} QC cells and resolved {len(diff['resolved_qc']):,}."))
        for change in diff["id_changes"]:
            old = md_text(change["before"].replace("_", " ") if change["before"] else "absent")
            new = md_text(change["after"].replace("_", " ") if change["after"] else "absent")
            lines.append(f"- {md_text(change['role'])} {md_text(change['id'])} changed from {old} to {new}.")

    if signoff_section is not None:
        lines.append(signoff_section)

    recorded = len(queue) - len(open_rows)
    item_label = "item" if recorded == 1 else "items"
    lines.extend(("", "## Open review items", "",
                  f"**{len(open_rows):,} open**, including {reopened:,} reopened after an evidence change. "
                  f"Decisions are recorded for {recorded:,} current queue {item_label}.", ""))
    if signoff_section is None:
        lines.extend((
            "For assay interpretation, confirm what category scores 0–3 mean and how the recorded binary calls were assigned. "
            "Record the source rubric in the label definition.",
            "",
        ))
    workbook_rows = [row for row in open_rows if row["kind"] == "workbook QC"]
    if workbook_rows:
        lines.extend(("### Workbook issues", "", "| Workbook and sheet | Cells | Review needed |",
                      "| --- | --- | --- |"))
        for row in workbook_rows:
            request = row["evidence_needed"]
            if row["decision"] == "needs_review":
                request = f"Reopened. {request}"
            cells = compact_cells(row["reference"])
            lines.append(f"| {md_text(row['source'])} | {md_text(cells)} | {md_text(request)} |")
        lines.append("")

    mappings = defaultdict(list)
    for row in open_rows:
        if row["kind"] == "ID mapping":
            key = (row["source"], row["status"], row["decision"].strip(), row["evidence_needed"])
            mappings[key].append(row["reference"])
    if mappings:
        lines.extend(("### ID mappings", "", "| Role | Issue | IDs | Evidence needed |",
                      "| --- | --- | --- | --- |"))
        for (role, status, decision, evidence), ids in sorted(mappings.items()):
            label = STATUS_LABELS.get(status, status.replace("_", " "))
            if decision == "needs_review":
                label = f"Reopened. {label}"
            lines.append(f"| {md_text(role)} | {md_text(label)} | {md_text(', '.join(ids))} | {md_text(evidence)} |")
        lines.append("")
    lines.extend((f"This handoff uses {md_text(queue_name)} and {md_text(diff_name)}.", ""))
    return "\n".join(lines)


def load_handoff(queue_path, diff_path, *, signoff_section=None):
    queue = read_rows(queue_path, QUEUE_BASE)
    diff = json.loads(diff_path.read_text(encoding="utf-8"))
    if not isinstance(diff, dict):
        raise ValueError("Expected an inventory diff object")
    return render_handoff(queue, diff, queue_path.name, diff_path.name, signoff_section=signoff_section)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--queue", type=Path, default=Path("reports/assay_review_queue.csv"))
    parser.add_argument("--diff", type=Path, default=Path("reports/assay_inventory_diff.json"))
    parser.add_argument("--output", type=Path, default=Path("reports/assay_owner_handoff.md"))
    parser.add_argument("--signoff", type=Path, help="Defaults to the private sign-off record when present")
    parser.add_argument("--workbook-dir", type=Path, default=DEFAULT_WORKBOOK_DIR)
    args = parser.parse_args(argv)
    try:
        signoff = args.signoff
        if signoff is None and DEFAULT_RECORD.exists():
            signoff = DEFAULT_RECORD
        inputs = {args.queue.resolve(), args.diff.resolve()}
        record = None
        if signoff is not None:
            inputs.add(signoff.resolve())
            record = read_record(signoff)
            inputs.update((args.workbook_dir / entry["filename"]).resolve() for entry in record["workbooks"])
        if args.output.resolve() in inputs:
            raise ValueError("Choose an output path separate from the handoff inputs")
        signoff_section = None
        if record is not None:
            signoff_section = render_signoff(record, check_workbooks(record, args.workbook_dir))
        report = load_handoff(args.queue, args.diff, signoff_section=signoff_section)
        with atomic_output(args.output) as stream:
            stream.write(report)
    except (OSError, ValueError, KeyError) as exc:
        parser.exit(2, f"Assay handoff error: {exc}\n")
    print(f"Assay-owner handoff: {args.output}")


if __name__ == "__main__":
    main()
