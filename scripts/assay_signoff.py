"""Create a private assay rubric sign-off record for exact workbook versions."""

import argparse
import hashlib
import json
import os
import re
from datetime import date
from pathlib import Path


DEFAULT_RECORD = Path("reports/assay_signoff.json")
DEFAULT_WORKBOOK_DIR = Path("data/meta_data")
APPROVAL_FIELDS = ("reviewed_by", "reviewed_on", "rubric_reference", "approval_reference")
OPEN_QUESTIONS = (
    "What does each ordinal category score from 0 to 3 mean?",
    "How were the recorded binary calls assigned and how should they be interpreted?",
    "What are the intended meanings of the R and S flags?",
)


def workbook_checksum(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def create_record(output, workbooks):
    names = [path.name for path in workbooks]
    if len(set(names)) != len(names):
        raise ValueError("Workbook filenames must be distinct")
    record = {
        "version": 1,
        "status": "pending",
        "workbooks": [{"filename": path.name, "sha256": workbook_checksum(path)}
                      for path in sorted(workbooks)],
        **dict.fromkeys(APPROVAL_FIELDS, ""),
        "open_questions": list(OPEN_QUESTIONS),
    }
    text = json.dumps(record, indent=2, ensure_ascii=False) + "\n"
    output.parent.mkdir(parents=True, exist_ok=True)
    descriptor = os.open(output, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
        stream.write(text)


def read_record(path):
    record = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(record, dict) or type(record.get("version")) is not int or record["version"] != 1:
        raise ValueError("Expected an assay sign-off record with version 1")
    if record.get("status") not in ("pending", "approved"):
        raise ValueError("Assay sign-off status must be pending or approved")

    workbooks = record.get("workbooks")
    if not isinstance(workbooks, list) or not workbooks:
        raise ValueError("Record at least one reviewed workbook")
    filenames = set()
    for entry in workbooks:
        if not isinstance(entry, dict):
            raise ValueError("Each workbook needs a filename and SHA-256 checksum")
        filename, checksum = entry.get("filename"), entry.get("sha256")
        if (not isinstance(filename, str) or not filename.strip() or filename in (".", "..")
                or any(char in filename for char in ("/", "\\", "\0"))
                or filename in filenames):
            raise ValueError("Workbook entries must use distinct filenames without directory paths")
        if not isinstance(checksum, str) or not re.fullmatch(r"[a-f0-9]{64}", checksum):
            raise ValueError("Each workbook must have a lowercase SHA-256 checksum")
        filenames.add(filename)

    questions = record.get("open_questions")
    if not isinstance(questions, list) or any(not isinstance(item, str) or not item.strip() for item in questions):
        raise ValueError("Open questions must be a list of nonblank strings")
    if record["status"] == "approved":
        for field in APPROVAL_FIELDS:
            if not isinstance(record.get(field), str) or not record[field].strip():
                raise ValueError(f"Approved assay sign-off requires {field}")
        reviewed_on = date.fromisoformat(record["reviewed_on"])
        if reviewed_on.isoformat() != record["reviewed_on"]:
            raise ValueError("Sign-off review date must use YYYY-MM-DD")
    return record


def check_workbooks(record, workbook_dir):
    versions = []
    for entry in record["workbooks"]:
        path = workbook_dir / entry["filename"]
        try:
            checksum = workbook_checksum(path)
        except FileNotFoundError:
            status = "Missing"
        else:
            status = "Matches record" if checksum == entry["sha256"] else "Changed"
        versions.append((entry["filename"], entry["sha256"], status))
    return versions


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("workbooks", type=Path, nargs="+")
    parser.add_argument("--output", type=Path, default=DEFAULT_RECORD)
    args = parser.parse_args()
    try:
        create_record(args.output, args.workbooks)
    except (OSError, ValueError) as exc:
        parser.exit(2, f"Assay sign-off error: {exc}\n")
    print(f"Pending assay sign-off record: {args.output}")


if __name__ == "__main__":
    main()
