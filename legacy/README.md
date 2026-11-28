# Legacy PhageMatch materials

These notes and the legacy preprocessing entry point are historical reference. The retired PHASTER Snakefile lives in Git history. Its bulk ColabFold, HH-suite, and dependent structural targets have no role in the current workflow. The supported entry point is the root `Snakefile`.

## Reproduce a legacy DNA2Vec export

The legacy runner accepts a YAML config and existing k-mer JSON inputs. Copy `config/legacy.yaml` to `config/legacy.local.yaml` and point that copy at your model and inputs. Run the command from the repository root.

```sh
python -m legacy.pipeline_main --config config/legacy.local.yaml
```

This command is for historical reproducibility. The supported Snakemake and assay inventory workflows use separate configurations.
