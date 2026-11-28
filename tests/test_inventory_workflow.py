"""Verify the inventory workflow and isolated tool contracts with synthetic inputs."""

import csv
import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from openpyxl import Workbook
import yaml


ROOT = Path(__file__).resolve().parents[1]


class WorkspaceTest(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory(prefix="phagematch-test-")
        self.addCleanup(temp.cleanup)
        self.directory = Path(temp.name)

    def command(self, *args, check=True):
        environment = os.environ.copy()
        environment["XDG_CACHE_HOME"] = str(self.directory / "cache")
        result = subprocess.run(args, cwd=ROOT, env=environment, capture_output=True, text=True)
        if check:
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        return result

    def tsv(self, file):
        with file.open(newline="", encoding="utf-8") as stream:
            return list(csv.DictReader(stream, delimiter="\t"))


class InventoryTest(WorkspaceTest):
    def setUp(self):
        super().setUp()
        base = self.directory
        self.host = base / "hosts" / "host-a.fna"
        self.phage = base / "phages" / "phage-a.fasta"
        self.prophage = base / "phaster" / "host-a" / "phage_regions.fna"
        for fasta in (self.host, self.phage, self.prophage):
            fasta.parent.mkdir(parents=True)
            fasta.write_text(">synthetic\nACGTACGT\n")
        (self.phage.parent / "case.fna").write_text(">synthetic\nAACCGGTT\n")
        workbook = Workbook()
        workbook.active.title = "category"
        workbook.active.append(["host", "label-a", "CASE", "missing"])
        workbook.create_sheet("binary").append(["host", "label-a", "CASE", "different-header"])
        workbook["binary"].append(["host-a", 0, 1, 1, "ignored"])
        workbook.save(base / "synthetic labels.xlsx")
        workbook.close()
        aliases = base / "aliases.tsv"
        aliases.write_text("role\tsource_id\ttarget_id\tevidence\nphage\tlabel-a\tphage-a\tfixture manifest\n")
        self.output = base / "inventory"
        self.config = base / "config.yaml"
        self.config.write_text(yaml.safe_dump({
            "host_genomes": str(self.host.parent),
            "phage_genomes": str(self.phage.parent),
            "phaster_results": str(self.prophage.parents[1]),
            "label_workbooks": [str(base / "synthetic labels.xlsx")],
            "aliases": str(aliases),
            "inventory_output": str(self.output),
        }))

    def snakemake(self, *options, check=True):
        executable = Path(sys.executable).with_name("snakemake")
        if not executable.is_file():
            self.skipTest("Snakemake is not installed alongside Python")
        return self.command(str(executable), "--snakefile", "Snakefile.inventory", "--cores", "1",
                            "--scheduler", "greedy", "--nocolor", "--configfile", str(self.config),
                            *options, "--", "all", check=check)

    def test_synthetic_workflow(self):
        dry = self.snakemake("--dry-run")
        dry_log = (dry.stdout + dry.stderr).lower()
        self.assertIn("rule inventory_report:", dry_log)
        for inactive in ("colabfold", "foldseek", "hhblits", "docker", "--gpu"):
            self.assertNotIn(inactive, dry_log)
        self.snakemake()
        self.assertEqual(self.tsv(self.output / "host/inputs.tsv")[0]["path"], str(self.host))
        self.assertEqual({row["id"] for row in self.tsv(self.output / "phage/inputs.tsv")}, {"case", "phage-a"})
        source = self.tsv(self.output / "prophage/inputs.tsv")[0]
        self.assertEqual((source["path"], source["host_id"], source["host_status"]),
                         (str(self.prophage), "host-a", "matched"))
        report = self.tsv(self.output / "workbook_coverage.tsv")
        self.assertEqual([row["status"] for row in report], ["matched", "ambiguous", "missing"])
        self.assertEqual(report[0]["path"], str(self.phage))
        summary = json.loads((self.output / "summary.json").read_text())
        self.assertEqual(summary["workbook_header_differences"]["synthetic labels.xlsx"],
                         {"category_only": ["missing"], "binary_only": ["different-header"]})
        self.assertEqual(summary["workbook_coverage"], {"matched": 1, "ambiguous": 1, "missing": 1})

    def test_rejects_phaster_file_in_standalone_phage_directory(self):
        copy = self.phage.parent / self.prophage.name
        shutil.copyfile(self.prophage, copy)
        result = self.snakemake("--dry-run", check=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("PHASTER region file is invalid as a phage input", result.stdout + result.stderr)
        copy.unlink()
        (self.phage.parent / "misplaced.fna").symlink_to(self.prophage)
        result = self.snakemake("--dry-run", check=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("phage input leaves its declared source directory", result.stdout + result.stderr)


class LegacyTest(WorkspaceTest):
    def test_validation_precedes_processing(self):
        config = self.directory / "legacy.yaml"
        config.write_text("{}\n")
        command = (sys.executable, "-m", "legacy.pipeline_main", "--config", str(config))
        result = self.command(*command, check=False)
        self.assertEqual(result.returncode, 2)
        self.assertIn("input_dirs.kmer_frequencies", result.stderr)
        kmers = self.directory / "kmers"
        kmers.mkdir()
        (kmers / "toy.json").write_text('{"AAA": 1}')
        model = self.directory / "missing-model.txt"
        config.write_text(yaml.safe_dump({
            "input_dirs": {"kmer_frequencies": str(kmers)},
            "embedding_file": str(model),
            "output_dirs": {"embeddings": str(self.directory / "embeddings")},
        }))
        result = self.command(*command, check=False)
        self.assertEqual(result.returncode, 2)
        self.assertIn("DNA2Vec embedding file does not exist", result.stderr)

    @unittest.skipUnless(importlib.util.find_spec("numpy"), "NumPy is required for legacy execution")
    def test_legacy_preprocessing_with_valid_config(self):
        import numpy as np

        kmers = self.directory / "kmers"
        kmers.mkdir()
        (kmers / "toy.json").write_text('{"AAA": 1}')
        model = self.directory / "model.txt"
        model.write_text("AAA " + " ".join(["0.5"] * 100) + "\n")
        output = self.directory / "embeddings"
        config = self.directory / "legacy.yaml"
        config.write_text(yaml.safe_dump({
            "input_dirs": {"kmer_frequencies": str(kmers)},
            "embedding_file": str(model),
            "output_dirs": {"embeddings": str(output)},
        }))
        self.command(sys.executable, "-m", "legacy.pipeline_main", "--config", str(config))
        np.testing.assert_array_equal(np.load(output / "toy.npy"), np.full(100, 0.5))
