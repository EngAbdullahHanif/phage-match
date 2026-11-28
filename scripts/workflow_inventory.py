"""Inventory local inputs and workbook IDs using their declared provenance."""

import csv
import json
import os
from collections import Counter, defaultdict
from dataclasses import dataclass
from pathlib import Path
from tempfile import NamedTemporaryFile

from openpyxl import load_workbook


ROLE_KEYS = {"host": "host_genomes", "phage": "phage_genomes", "prophage": "phaster_results"}
FASTA_SUFFIXES = {".fa", ".fasta", ".fna"}
OUTPUT_FILES = {
    "hosts": "host/inputs.tsv",
    "phages": "phage/inputs.tsv",
    "prophages": "prophage/inputs.tsv",
    "coverage": "workbook_coverage.tsv",
    "summary": "summary.json",
}


def checked_path(value, key, *, directory=False):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{key} must be a nonempty path")
    path = Path(value)
    exists = path.is_dir() if directory else path.is_file()
    if not exists:
        expected = "directory" if directory else "file"
        raise ValueError(f"{key} must point to an existing {expected}: {path}")
    return path


def inventory_role(role, root):
    resolved_root = root.resolve()
    if role == "prophage":
        candidates = ((folder.name, folder / "phage_regions.fna") for folder in sorted(root.iterdir())
                      if folder.is_dir() and not folder.name.startswith("."))
    else:
        candidates = ((path.stem, path) for path in sorted(root.iterdir())
                      if path.suffix.lower() in FASTA_SUFFIXES and not path.name.startswith("."))

    records = {}
    for record_id, path in candidates:
        if not path.is_file():
            raise ValueError(f"Missing {role} input file: {path}")
        if not path.resolve().is_relative_to(resolved_root):
            raise ValueError(f"{role} input leaves its declared source directory: {path}")
        if role != "prophage" and path.name.casefold() == "phage_regions.fna":
            raise ValueError(f"PHASTER region file is invalid as a {role} input: {path}")
        if record_id in records:
            raise ValueError(f"Duplicate {role} ID {record_id!r}: {records[record_id]} and {path}")
        records[record_id] = path
    return records


@dataclass
class InventoryInputs:
    records: dict
    workbooks: list
    aliases: Path
    output: Path

    @classmethod
    def from_config(cls, config):
        roots = {role: checked_path(config.get(key), key, directory=True) for role, key in ROLE_KEYS.items()}
        resolved_roots = {root.resolve() for root in roots.values()}
        if len(resolved_roots) != len(roots) or any(
            root != other and root.is_relative_to(other) for root in resolved_roots for other in resolved_roots
        ):
            raise ValueError("Host, phage, and PHASTER source directories must be distinct and non-overlapping")

        paths = config.get("label_workbooks")
        if not isinstance(paths, list) or not paths:
            raise ValueError("label_workbooks must be a nonempty list of XLSX paths")
        workbooks = [checked_path(path, "label_workbooks") for path in paths]
        if any(path.suffix.lower() != ".xlsx" for path in workbooks):
            raise ValueError("label_workbooks must contain XLSX files")
        if len({path.name for path in workbooks}) != len(workbooks):
            raise ValueError("label_workbooks must have distinct filenames")

        aliases = checked_path(config.get("aliases"), "aliases")
        output = config.get("inventory_output")
        if not isinstance(output, str) or not output.strip():
            raise ValueError("inventory_output must be a nonempty directory path")
        output = Path(output)
        if output.exists() and not output.is_dir():
            raise ValueError(f"inventory_output must be a directory: {output}")
        resolved_output = output.resolve()
        if any(resolved_output.is_relative_to(root) or root.is_relative_to(resolved_output) for root in resolved_roots):
            raise ValueError("inventory_output must be separate from the source directories")

        records = {role: inventory_role(role, root) for role, root in roots.items()}
        return cls(records, workbooks, aliases, output)

    def dependencies(self):
        return [str(path) for path in (
            *self.workbooks, self.aliases,
            *(path for records in self.records.values() for path in records.values()),
        )]

    def output_paths(self):
        return {name: str(self.output / file) for name, file in OUTPUT_FILES.items()}


def read_aliases(path):
    aliases = defaultdict(dict)
    fields = ["role", "source_id", "target_id", "evidence"]
    with path.open(newline="", encoding="utf-8-sig") as stream:
        reader = csv.DictReader(stream, delimiter="\t")
        if reader.fieldnames != fields:
            raise ValueError(f"{path} must have these TSV columns: {', '.join(fields)}")
        for row in reader:
            if None in row or any(not (row[key] or "").strip() for key in fields):
                raise ValueError(f"Incomplete alias at {path}:{reader.line_num}")
            role, source, target, evidence = (row[key].strip() for key in fields)
            if role not in {"phage", "prophage"} or source in aliases[role]:
                raise ValueError(f"Invalid or duplicate alias at {path}:{reader.line_num}")
            aliases[role][source] = (target, evidence)
    return aliases


def resolve_id(source, records, aliases):
    if source in aliases:
        target, evidence = aliases[source]
        if source in records and source != target:
            return "ambiguous", "", f"Exact match conflicts with documented alias to {target}"
        status = "matched" if target in records else "missing"
        return status, target, evidence
    if source in records:
        return "matched", source, "Exact ID"
    candidates = sorted(record_id for record_id in records if record_id.casefold() == source.casefold())
    if candidates:
        return "ambiguous", "", f"Case differs from local ID(s): {', '.join(candidates)}"
    return "missing", "", ""


def workbook_headers(path):
    headings = {}
    workbook = load_workbook(path, read_only=True, data_only=True)
    try:
        for name in ("category", "binary"):
            if name not in workbook.sheetnames:
                raise ValueError(f"{path} has no {name!r} worksheet")
            cells = next(workbook[name].iter_rows(min_row=1, max_row=1, min_col=2, values_only=True), ())
            ids = [str(cell).strip() for cell in cells if cell is not None and str(cell).strip()]
            if not ids or len(ids) != len(set(ids)):
                raise ValueError(f"Expected nonempty, unique phage headers in {path} [{name}]")
            headings[name] = ids
    finally:
        workbook.close()
    return headings["category"], headings["binary"]


def write_file(path, write):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(mode="w", encoding="utf-8", newline="", dir=path.parent, delete=False) as stream:
        temporary = Path(stream.name)
        try:
            write(stream)
            stream.close()
            os.replace(temporary, path)
        finally:
            temporary.unlink(missing_ok=True)


def write_table(path, columns, rows):
    def write(stream):
        writer = csv.writer(stream, delimiter="\t", lineterminator="\n")
        writer.writerow(columns)
        writer.writerows(rows)
    write_file(path, write)


def write_inventory(inputs):
    hosts, phages, prophages = (inputs.records[role] for role in ROLE_KEYS)
    aliases = read_aliases(inputs.aliases)
    outputs = inputs.output_paths()

    coverage = []
    header_differences = {}
    for workbook in inputs.workbooks:
        category, binary = workbook_headers(workbook)
        header_differences[workbook.name] = {
            "category_only": sorted(set(category) - set(binary)),
            "binary_only": sorted(set(binary) - set(category)),
        }
        for source in category:
            status, target, evidence = resolve_id(source, phages, aliases["phage"])
            path = phages[target] if status == "matched" else ""
            coverage.append((workbook.name, source, status, target, path, evidence))

    prophage_rows = []
    for source, path in prophages.items():
        status, target, evidence = resolve_id(source, hosts, aliases["prophage"])
        host_id = target if status == "matched" else ""
        prophage_rows.append((source, path, "PHASTER", status, host_id, evidence))

    coverage_counts = Counter(row[2] for row in coverage)
    prophage_counts = Counter(row[3] for row in prophage_rows)
    statuses = ("matched", "ambiguous", "missing")
    summary = {
        "local_inputs": {role: len(records) for role, records in inputs.records.items()},
        "workbook_phage_ids": len(coverage),
        "workbook_coverage": {status: coverage_counts[status] for status in statuses},
        "unresolved_workbook_ids": [
            {"workbook": row[0], "phage_id": row[1], "status": row[2]}
            for row in coverage if row[2] != "matched"
        ],
        "workbook_header_differences": header_differences,
        "prophage_host_links": {status: prophage_counts[status] for status in statuses},
        "unresolved_prophage_ids": [row[0] for row in prophage_rows if row[3] != "matched"],
    }
    columns = ("id", "path", "source")
    write_table(outputs["hosts"], columns, [(key, value, "host_genomes") for key, value in hosts.items()])
    write_table(outputs["phages"], columns, [(key, value, "phage_genomes") for key, value in phages.items()])
    write_table(outputs["prophages"], (*columns, "host_status", "host_id", "evidence"), prophage_rows)
    write_table(outputs["coverage"], ("workbook", "phage_id", "status", "genome_id", "path", "evidence"), coverage)
    write_file(outputs["summary"], lambda stream: stream.write(json.dumps(summary, indent=2) + "\n"))
