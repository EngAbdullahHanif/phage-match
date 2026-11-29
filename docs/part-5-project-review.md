# Part 5 project review

## What the previous run tells us

The historical workflow sent bacterial genomes to PHASTER to identify prophage regions. The retired structural workflow then used those host-derived regions for its bulk folding jobs. The input roles and the number of jobs both mattered. The run record supports correcting the input provenance and retiring the bulk job path. It provides no measured basis for attributing the outcome to a single hardware bottleneck. [Historical data notes](../legacy/notes/steps_done.md) · [Legacy workflow status](../legacy/README.md)

On this project, the inventory, workbook QC, and synthetic evaluation have run on CPU. Those checks verify the software and data-handling steps. The original embedding and training runtime estimates remain unmeasured. Budget for GPU work only after the workload is specified and a representative run has been measured. [Project status](../STATUS.md) · [Synthetic evaluation example](../demo_outputs/synthetic_evaluation/synthetic_evaluation.md)

## What the papers establish

| Study | Published task | Relevance to PhageMatch |
| --- | --- | --- |
| [PhageHostLearn, Boeckaerts et al.](https://www.nature.com/articles/s41467-024-48675-6) | Strain-level phage–host compatibility in *Klebsiella* | Related research endpoint. Evidence in that study applies to its organisms, assay context, and validation. |
| [iPHoP, Roux et al.](https://doi.org/10.1371/journal.pbio.3002083) | Predicting the likely host genus of metagenome-derived viruses | Context for taxonomic host assignment, which has a different output from a score for a specified assay pair. |
| [CHERRY, Shang and Sun](https://doi.org/10.1093/bib/bbac182) | Predicting likely host species for prokaryotic viruses | A species-level host attribution reference. Its benchmark has a different unit of evaluation from the local assay observations. |

A baseline comparison requires an aligned endpoint and compatible evaluation data. Published benchmark numbers describe each study's task. They cannot establish performance on the PhageMatch assay. The repository currently provides a synthetic evaluation example for checking software behavior.

## Remaining work

- Confirm the scoring rubric, binary-call provenance, and unresolved ID mappings against source records. Determine eligible observations after agreeing the assay definition.
- Verify the pinned environment and synthetic checks on a second machine. The verified run used the local Mac.
- Have the GitHub account owner rotate recovery codes and securely dispose of the old local copy.
- A validated real-data result is still the prerequisite for a biological model card, ranked shortlist, structural follow-up, or prospective validation. [Delivery status](roadmap.md)
