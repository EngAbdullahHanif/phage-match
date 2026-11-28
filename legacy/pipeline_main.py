"""Run the legacy DNA2Vec preprocessing step on existing k-mer JSON files."""

import argparse
import logging
from pathlib import Path

import yaml


def read_config(config_path):
    with Path(config_path).open(encoding="utf-8") as stream:
        settings = yaml.safe_load(stream)
    if not isinstance(settings, dict):
        raise ValueError("Legacy config must be a YAML mapping")

    def required_path(*keys):
        value = settings
        for key in keys:
            value = value.get(key) if isinstance(value, dict) else None
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"Missing or invalid legacy config path {'.'.join(keys)}")
        return Path(value)

    kmer_dir = required_path("input_dirs", "kmer_frequencies")
    embedding_file = required_path("embedding_file")
    output_dir = required_path("output_dirs", "embeddings")
    if not kmer_dir.is_dir():
        raise ValueError(f"K-mer input directory does not exist: {kmer_dir}")
    if not any(path.is_file() for path in kmer_dir.rglob("*.json")):
        raise ValueError(f"K-mer input directory contains no JSON files: {kmer_dir}")
    if not embedding_file.is_file():
        raise ValueError(f"DNA2Vec embedding file does not exist: {embedding_file}")
    if output_dir.exists() and not output_dir.is_dir():
        raise ValueError(f"Embedding output path must be a directory: {output_dir}")
    return kmer_dir, embedding_file, output_dir


def run_pipeline(config_path):
    kmer_dir, embedding_file, output_dir = read_config(config_path)
    from scripts.embeddings import process_embeddings

    logging.info("Generating DNA2Vec embeddings")
    process_embeddings(kmer_dir=kmer_dir, embedding_file=embedding_file, output_dir=output_dir)
    logging.info("DNA2Vec embeddings generation complete")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", required=True, help="Path to the legacy YAML config")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
    try:
        run_pipeline(args.config)
    except (OSError, ValueError, yaml.YAMLError) as exc:
        parser.exit(2, f"Legacy pipeline error: {exc}\n")


if __name__ == "__main__":
    main()
