import csv
import json

import pytest

from scripts import assay_backup
from scripts.assay_review import QUEUE_BASE, compare


@pytest.fixture
def review_files(tmp_path):
    queue = tmp_path / "custom.csv"
    with queue.open("w", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=QUEUE_BASE)
        writer.writeheader()
        writer.writerow(dict(zip(QUEUE_BASE, [
            "fixture-id", "workbook QC", "fixture.xlsx / binary", "C4", "review",
            "Source record", "pending", "",
        ])))
    history = queue.with_suffix(".history.jsonl")
    history.write_text("")
    diff = tmp_path / "custom-diff.json"
    baseline = {"version": 1, "observations": [], "ids": [], "qc": []}
    diff.write_text(json.dumps(compare(baseline, baseline)))
    aliases = tmp_path / "reviewed.tsv"
    aliases.write_text("role\tsource_id\ttarget_id\tevidence\treview_status\n")
    return dict(zip((assay_backup.QUEUE, assay_backup.HISTORY, assay_backup.DIFF, assay_backup.ALIASES),
                    (queue, history, diff, aliases)))


def test_cli_restores_from_backup_without_live_sources(tmp_path, review_files, capsys):
    parent = tmp_path / "backups"
    assay_backup.main([
        "create", "--output-dir", str(parent),
        "--queue", str(review_files[assay_backup.QUEUE]),
        "--diff", str(review_files[assay_backup.DIFF]),
        "--aliases", str(review_files[assay_backup.ALIASES]),
    ])
    backup, = parent.iterdir()
    assert backup.stat().st_mode & 0o077 == 0
    for name, path in review_files.items():
        assert (backup / name).read_bytes() == path.read_bytes()
        path.unlink()

    assay_backup.main(["verify", str(backup)])
    assert "Verified 4 restored files and reproduced the handoff." in capsys.readouterr().out
    assert all(not path.exists() for path in review_files.values())


def test_verify_rejects_modified_file_and_handoff_checksum(tmp_path, review_files):
    del review_files[assay_backup.ALIASES]
    backup = assay_backup.create_backup(tmp_path, review_files)
    assert assay_backup.verify_backup(backup) == 3
    history = backup / assay_backup.HISTORY
    history.write_text("accidental change")
    with pytest.raises(ValueError, match="Checksum mismatch"):
        assay_backup.verify_backup(backup)
    history.write_text("")

    manifest = backup / assay_backup.MANIFEST
    record = json.loads(manifest.read_text())
    record["handoff_sha256"] = "0" * 64
    manifest.write_text(json.dumps(record))
    with pytest.raises(ValueError, match="did not reproduce"):
        assay_backup.verify_backup(backup)


def test_create_cleans_up_if_queue_refresh_is_active(tmp_path, review_files):
    history = review_files[assay_backup.HISTORY]
    lock = history.with_suffix(history.suffix + ".lock")
    lock.touch()
    parent = tmp_path / "backups"
    with pytest.raises(ValueError, match="Queue refresh lock already exists"):
        assay_backup.create_backup(parent, review_files)
    assert not list(parent.iterdir())
    assert lock.is_file()


def test_verify_rejects_unexpected_manifest_path(tmp_path, review_files):
    backup = assay_backup.create_backup(tmp_path, review_files)
    manifest = backup / assay_backup.MANIFEST
    record = json.loads(manifest.read_text())
    record["files"]["../unrelated"] = "0" * 64
    manifest.write_text(json.dumps(record))
    with pytest.raises(ValueError, match="Invalid backup file list"):
        assay_backup.verify_backup(backup)
