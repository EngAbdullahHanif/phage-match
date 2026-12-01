# PhageMatch status

The supported next milestone is curating assay observations and checking local file coverage. Product direction and the scope of the earlier cleanup are recorded in the Part 2 decision and the Part 1 completion plan. The historical run notes document earlier experiments.

## Reproduce the assay audit

Create the core environment with `conda env create --file environment.yml` and activate it with `conda activate phagematch`. You can also install `requirements.txt` into a Python 3.12 virtual environment. Run `python -m pytest` for the synthetic checks. `requirements-ml.txt` lists optional ML dependencies separately. No model weights are needed for this milestone.

Run the inventory from the root of the workspace containing the local inputs. Pass `--aliases` with a reviewed TSV containing `role`, `source_id`, `target_id`, and `evidence` if documented aliases are available.

```sh
python scripts/build_interactions.py \
  'data/meta_data/SST_ E. coli and Salmonella phages.xlsx' \
  data/meta_data/sst_e_coli_phages.xlsx
```

The CLI writes `data/interim/interactions.csv`, `data/meta_data/id_crosswalk.csv`, `reports/data_inventory.md`, and `reports/assay_qc.csv`. See the [assay QC and provenance guide](docs/assay_qc.md) for issue handling and reviewed aliases. It returns an error if the crosswalk includes unresolved IDs. Use `--allow-unresolved` for a reporting-only run. File coverage is reported independently of assay target definition and eligibility. See [data provenance](MANIFEST.md) and the [label definition](docs/label_definition.md).

## Optional input provenance inventory

Copy `config/inventory.example.yaml` to `config/inventory.local.yaml` and set the local input paths. Keep confirmed alias records in a private file and point the config at that file when needed. The example alias file contains only its header.

```sh
snakemake --snakefile Snakefile.inventory --cores 1 --scheduler greedy \
  --configfile config/inventory.local.yaml -- all
```

This workflow checks host, standalone phage, and PHASTER directory roles and reads workbook headers. It writes the role manifests and coverage summary under `results/inventory/`. It does not read sequence contents or invoke external analysis tools.

## Feature table checks

Use `python scripts/validate_feature_columns.py path/to/table.csv` to check a CSV or TSV header against `features_manifest.yaml`. A reviewed registration records the data source, dtype, and role. The validator rejects unregistered names and the historical assay-derived columns. The manifest starts with no feature registrations.

## Phase 3 synthetic evaluation audit

Run the evaluation audit from a Git checkout with the pinned core environment.

```sh
python scripts/synthetic_evaluation.py --output-dir runs
```

The command simulates equipment events and records random, held-out device, held-out site, and two-axis holdout metrics. It writes `config.yaml`, `metrics.json`, and `synthetic_evaluation.md` to a timestamped run directory. The run records the Git revision and random seed. The simulated probabilities exercise ranking, calibration, and site-level bootstrap intervals. The report provides a software audit and no evidence about biological or clinical performance. A versioned [synthetic example](demo_outputs/synthetic_evaluation/synthetic_evaluation.md) shows the three run artifacts.

## Part 4 checklist

| Items | Status |
| --- | --- |
| 1. Repository setup | GitHub history, ignore rules, and a pinned environment are in place. Recovery-code rotation is an account-owner task. |
| 2. Assay inventory | The importer, reviewed crosswalk, and cell-level QC are available. Exact local counts are in the private inventory report. |
| 3. Missing files | Unresolved IDs remain in the crosswalk. Confirm coverage and assay meaning before changing the analysis scope. |
| 4. Runnable workflow | The obsolete bulk folding workflow is retired. The mocked Snakemake run and the Sourmash `k=21` and `k=31` format checks use CPU-only fixtures. |
| 5–7. Feature layer | The column manifest and assay-leakage check are available. Biological feature generation remains outside the current verification. |
| 8. Evaluation | Four split strategies and metric calculations were verified using synthetic equipment events. |
| 9–11. Model card, structural follow-up, and prospective validation | These require validated real-data results. The current Decision Bundle is a demonstration artifact. |

The [Part 5 project review](docs/part-5-project-review.md) records the previous workflow findings, the public comparison literature, and the current verification limits.

## Work remaining

- Review the unresolved IDs and workbook anomalies in the private inventory report.
- Confirm the assay definition and eligibility rules before interpreting the number of usable observations.
- The account owner handles recovery-code rotation. Keep recovery files out of Git.
- Run the [clean-checkout reproducibility command](docs/assay_qc.md#verify-on-another-machine) on a second machine and record its report. The JSON lists the core suite, optional Foldseek and Sourmash checks, and mocked workflow separately. Use the same command on macOS and Linux.
