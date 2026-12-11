import csv
import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path

from scripts import assay_handoff, assay_signoff
from scripts.assay_review import QUEUE_BASE, compare


class AssaySignoffTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.workbook = self.root / "example.xlsx"
        self.workbook.write_bytes(b"synthetic workbook version 1")
        self.record = self.root / "signoff.json"
        assay_signoff.create_record(self.record, [self.workbook])

        self.queue = self.root / "queue.csv"
        with self.queue.open("w", newline="") as stream:
            csv.DictWriter(stream, fieldnames=QUEUE_BASE).writeheader()
        self.diff = self.root / "diff.json"
        baseline = {"version": 1, "observations": [], "ids": [], "qc": []}
        self.diff.write_text(json.dumps(compare(baseline, baseline)))
        self.report = self.root / "handoff.md"

    def handoff(self):
        with redirect_stdout(StringIO()):
            assay_handoff.main([
                "--queue", str(self.queue), "--diff", str(self.diff),
                "--signoff", str(self.record), "--workbook-dir", str(self.root),
                "--output", str(self.report),
            ])
        return self.report.read_text()

    def approve(self, **overrides):
        record = assay_signoff.read_record(self.record)
        record.update(
            status="approved", reviewed_by="Fixture reviewer", reviewed_on="2026-01-02",
            rubric_reference="Rubric v1", approval_reference="Approval note A",
            open_questions=["Clarify the R and S flags."],
        )
        record.update(overrides)
        self.record.write_text(json.dumps(record))

    def test_pending_record_lists_versions_and_questions(self):
        handoff = self.handoff()
        self.assertIn("Pending assay-owner review", handoff)
        self.assertIn(assay_signoff.workbook_checksum(self.workbook), handoff)
        self.assertIn("What does each ordinal category score", handoff)
        self.assertNotIn("Recorded reviewer", handoff)
        with self.assertRaises(FileExistsError):
            assay_signoff.create_record(self.record, [self.workbook])

    def test_approval_is_tied_to_exact_workbook_version(self):
        self.approve()
        handoff = self.handoff()
        self.assertIn("Rubric approved for the recorded workbook versions", handoff)
        self.assertIn("Fixture reviewer", handoff)
        self.assertIn("Approval note A", handoff)
        self.assertIn("Clarify the R and S flags.", handoff)

        self.workbook.write_bytes(b"synthetic workbook version 2")
        handoff = self.handoff()
        self.assertIn("Re-review required", handoff)
        self.assertIn("| Changed |", handoff)
        self.assertNotIn("Rubric approved for the recorded workbook versions", handoff)

        self.workbook.unlink()
        self.assertIn("| Missing |", self.handoff())

    def test_incomplete_approval_preserves_previous_handoff(self):
        original = self.handoff()
        self.approve(approval_reference="")
        error = StringIO()
        with redirect_stderr(error), self.assertRaises(SystemExit) as failure:
            self.handoff()
        self.assertEqual(failure.exception.code, 2)
        self.assertIn("requires approval_reference", error.getvalue())
        self.assertEqual(self.report.read_text(), original)


if __name__ == "__main__":
    unittest.main()
