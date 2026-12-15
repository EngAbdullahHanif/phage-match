# Assay quality and ID provenance

The assay inventory writes `reports/assay_qc.csv` with workbook, worksheet, Excel cell, severity, issue code, and detail. Review entries flag observations with no host ID, populated cells under unnamed columns, or header IDs that are absent from the other worksheet. A duplicate observation points to the first cell with that normalized pair. Missing sheets, duplicate headers, duplicate observations, and invalid scores block the export. The QC report is written first so those issues can be reviewed without replacing the prior inventory and observation exports.

## Review local ID mappings

Copy `config/assay_aliases.example.tsv` into a private data folder and pass that file as `--aliases`. Use one row per candidate mapping and include its role (`host` or `phage`), source ID, target file stem, evidence, and review status.

| Status | Effect |
| --- | --- |
| `pending` | Records a candidate for review. A candidate by itself leaves the source ID unresolved. |
| `confirmed` | Uses an alias with nonempty evidence. A disagreement with an exact file stem or another confirmed target produces a `conflict` entry. |
| `rejected` | Records the review decision without using the candidate for coverage. |

An exact file-stem match remains eligible while an alternate mapping is pending. The previous four-column alias format remains compatible and treats entries with evidence as already confirmed. Use the reviewed format for new decisions. Keep input workbooks, completed aliases, and generated reports local.

Run the audit with `--allow-unresolved` to generate reports during review. Omit that flag for strict ID validation. Workbook errors are blocking in both modes. The inventory separates observations with confirmed local IDs from observations still needing review.

## Verify on another machine

For independent hosted verification, run **Independent verification** from the repository’s Actions tab. It uses a GitHub-hosted Ubuntu runner and writes the pinned environment, commit, test results, and mocked workflow status to the job summary. The check runs on demand.

From a clean checkout with Conda installed, run:

```sh
conda env create --file environment.yml
conda run -n phagematch python scripts/check_reproducibility.py
```

The command checks the direct dependency pins, runs the synthetic tests and mocked workflow on CPU, and saves the Git revision, platform, package versions, and check results in the ignored `reports/reproducibility.json`. Share that report to record the second-machine result. Optional Foldseek and Sourmash executable checks are skipped when those tools are absent. [Assay-owner checklist](label_definition.md)

## Review and compare audit runs

From the local data workspace, generate the review queue and save an inventory snapshot after an audit:

```sh
python scripts/assay_review.py queue
python scripts/assay_review.py snapshot --output reports/before.json
```

The queue groups unnamed cells by column and observations without a host ID by row. Fill in `decision` and `review_note` as you review each item. Refreshing preserves decisions when the source fingerprint still matches. Record any confirmed alias separately using the reviewed alias format above.

After rerunning the assay audit, capture a second snapshot and compare it with the first:

```sh
python scripts/assay_review.py snapshot --output reports/after.json
python scripts/assay_review.py diff reports/before.json reports/after.json --output reports/assay_inventory_diff.json
```

The diff records ID status changes, observed pairs added or removed, previously observed pairs that gained or lost confirmed coverage, and new or resolved QC cells. The snapshots include source IDs but omit assay scores. Keep the queue, snapshots, and diff local.

## Record a review decision

When you decide an item, fill in `decision`, `evidence_reference`, and `review_note` in the private queue. Refresh the queue to record the decision and its UTC timestamp in `assay_review_queue.history.jsonl` beside the CSV. Use `--history` to select a different local history file. Keep both files together and include them in the private backup.

The refresh compares each item's source fingerprint. Changes to a QC cell's value or formula, the cells grouped into a finding, or the documented file mapping reopen the item as `needs_review`. The earlier decision, evidence, and date remain in the history. Regenerate the QC export before refreshing the queue so it includes cell fingerprints. Older queue rows are imported against the first matching refresh. Their recorded date is the migration date, and changes before that first fingerprint cannot be detected from the older queue.

## Generate the assay-owner handoff

Refresh the review queue and compare the latest snapshots first. Then run this command from the local data workspace:

```sh
python -m scripts.assay_handoff
```

The command writes `reports/assay_owner_handoff.md`. It distinguishes confirmed file coverage from unresolved observations, summarizes the changes in the inventory diff, and lists open workbook cells and ID-mapping questions. Reviewed items stay in the private review history. A comparison of a snapshot with itself provides a coverage baseline and cannot measure changes across audits. Use `--queue`, `--diff`, or `--output` to select other local paths. Review the report before sharing it with the assay owner.

## Back up and verify the review files

Finish edits and regenerate the inventory diff before creating a backup. Run from
the private data workspace:

```sh
python -m scripts.assay_backup create --aliases config/id_aliases.tsv
python -m scripts.assay_backup verify <backup-directory>
```

Use the directory printed by `create` in the verification command. Pass your
reviewed alias table's actual path, or omit `--aliases` if you have no table.
Creation requires the queue, its decision history (which may be empty), and the
inventory diff. Use `--queue`, `--history`, or `--diff` to select other local paths.

The backup is a new, owner-only directory under `reports/assay_backups/` by
default. Set `--output-dir` to a trusted separate backup volume for protection
against local disk loss. Keep the unencrypted files private and out of Git.
The backup contains only the review files, their SHA-256 checksums, and a
checksum of the handoff rendered from those files with standard filenames.
Keep source workbooks, genome files, and documents referenced by review notes
in your separate private data backup.

Verification copies the listed files to a temporary directory, checks their
checksums, and regenerates the handoff with the current code. It removes the
temporary copy and leaves the working review files alone. Checksums detect
damage and accidental edits. A handoff-format change can cause the handoff
check to fail, so use the checkout that created the backup to diagnose a mismatch.

## Record assay rubric sign-off

Initialize a pending record from the exact workbooks submitted for review.
Pass every workbook covered by the rubric decision.

```sh
python -m scripts.assay_signoff path/to/review-workbook.xlsx path/to/second-workbook.xlsx
```

The command creates `reports/assay_signoff.json` with a SHA-256 checksum for each
workbook, and refuses to replace an existing record. After the assay owner
confirms the rubric, set `status` to `approved` and fill in `reviewed_by`,
`reviewed_on` (YYYY-MM-DD), `rubric_reference`, and `approval_reference`. Record
the remaining questions in `open_questions`, or use an empty list if there are
none. Keep the references and approval evidence in your private workspace.
The record documents the owner's decision. Rubric approval leaves ID mapping
and data eligibility decisions in their existing review process.

Rerun `python -m scripts.assay_handoff` to include the record in the handoff.
It automatically looks for the default record and checks the named workbooks
in `data/meta_data/`. Use `--signoff` or `--workbook-dir` for custom locations.
An approved record requires re-review if a listed workbook is missing or its
checksum changes. Keep the prior record when a new workbook version requires
review. Use `--output` on initialization to write a new pending record and
`--signoff` on handoff generation to use it.

Include the sign-off record and its evidence in your separate private data
backup. The existing review-file backup and its handoff check cover the queue,
history, inventory diff, and optional aliases.

## Verify optional tools on GitHub

The on-demand **Independent verification** workflow runs a separate
`optional-tools` job on GitHub-hosted Ubuntu. It installs the pinned Foldseek
and Sourmash versions from `envs/optional-tool-checks.yml`, then runs the
existing executable smoke tests on synthetic fixtures. A missing executable
or a skipped smoke test fails this job. Find the tool versions, test names,
and result in the job logs and summary.

The core verification job uses the original pinned environment, where both
tools may be absent. Use the separate optional-tools job for their results.
