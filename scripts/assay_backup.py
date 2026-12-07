"""Back up and verify private assay review files locally."""

import argparse
import hashlib
import json
import re
import shutil
from pathlib import Path
from tempfile import TemporaryDirectory, mkdtemp

from scripts.assay_handoff import load_handoff
from scripts.assay_review import atomic_output, queue_refresh_lock


QUEUE = "assay_review_queue.csv"
HISTORY = "assay_review_queue.history.jsonl"
DIFF = "assay_inventory_diff.json"
ALIASES = "assay_aliases.tsv"
MANIFEST = "manifest.json"
REQUIRED = {QUEUE, HISTORY, DIFF}


def sha256(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def handoff_checksum(directory):
    handoff = load_handoff(directory / QUEUE, directory / DIFF)
    return hashlib.sha256(handoff.encode("utf-8")).hexdigest()


def create_backup(parent, sources):
    for source in sources.values():
        if not source.is_file():
            raise ValueError(f"Expected a review file at {source}")
    if len({source.resolve() for source in sources.values()}) != len(sources):
        raise ValueError("Each backup input must be a different file")

    parent.mkdir(parents=True, exist_ok=True)
    backup = Path(mkdtemp(prefix="phagematch-assay-backup-", dir=parent))
    try:
        with queue_refresh_lock(sources[HISTORY]):
            checksums = {name: sha256(source) for name, source in sources.items()}
            for name, source in sources.items():
                target = backup / name
                shutil.copyfile(source, target)
                if sha256(target) != checksums[name]:
                    raise ValueError(f"{name} changed during backup. Retry after finishing edits.")

        manifest = {"version": 1, "files": checksums, "handoff_sha256": handoff_checksum(backup)}
        with atomic_output(backup / MANIFEST) as stream:
            json.dump(manifest, stream, indent=2, sort_keys=True)
            stream.write("\n")
    except BaseException:
        shutil.rmtree(backup)
        raise
    return backup


def verify_backup(backup):
    manifest_path = backup / MANIFEST
    if manifest_path.is_symlink() or not manifest_path.is_file():
        raise ValueError("Backup is missing its manifest")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    if not isinstance(manifest, dict) or manifest.get("version") != 1:
        raise ValueError("Unsupported backup manifest")
    files = manifest.get("files")
    if not isinstance(files, dict) or not REQUIRED <= files.keys() <= REQUIRED | {ALIASES}:
        raise ValueError("Invalid backup file list")
    expected = manifest.get("handoff_sha256")
    for checksum in [expected, *files.values()]:
        if not isinstance(checksum, str) or not re.fullmatch(r"[a-f0-9]{64}", checksum):
            raise ValueError("Invalid SHA-256 checksum in backup manifest")

    with TemporaryDirectory(prefix="phagematch-assay-restore-") as directory:
        restored = Path(directory)
        for name, checksum in files.items():
            source = backup / name
            if source.is_symlink() or not source.is_file():
                raise ValueError(f"Expected a regular backup file for {name}")
            target = restored / name
            shutil.copyfile(source, target)
            if sha256(target) != checksum:
                raise ValueError(f"Checksum mismatch for {name}")
        if handoff_checksum(restored) != expected:
            raise ValueError("The restored files did not reproduce the recorded handoff")
    return len(files)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    create = commands.add_parser("create", help="Snapshot review files into a new private directory")
    create.add_argument("--queue", type=Path, default=Path("reports") / QUEUE)
    create.add_argument("--history", type=Path, help="Defaults to the queue's stem plus .history.jsonl")
    create.add_argument("--diff", type=Path, default=Path("reports") / DIFF)
    create.add_argument("--aliases", type=Path, help="Private reviewed alias table, if used")
    create.add_argument("--output-dir", type=Path, default=Path("reports/assay_backups"))
    verify = commands.add_parser("verify", help="Check a temporary restore and reproduce the handoff")
    verify.add_argument("backup", type=Path)
    args = parser.parse_args(argv)
    try:
        if args.command == "create":
            history = args.history or args.queue.with_suffix(".history.jsonl")
            sources = {QUEUE: args.queue, HISTORY: history, DIFF: args.diff}
            if args.aliases is not None:
                sources[ALIASES] = args.aliases
            backup = create_backup(args.output_dir, sources)
            print(f"Private assay backup: {backup}")
            if args.aliases is None:
                print("Reviewed aliases were not included. Supply --aliases if you use an alias table.")
        else:
            count = verify_backup(args.backup)
            print(f"Verified {count} restored files and reproduced the handoff.")
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
        parser.exit(2, f"Assay backup error: {exc}\n")


if __name__ == "__main__":
    main()
