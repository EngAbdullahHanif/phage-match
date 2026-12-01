import csv
import random
import shutil
import subprocess

import pytest


@pytest.mark.optional_tools
@pytest.mark.skipif(shutil.which("sourmash") is None, reason="Sourmash is required for the synthetic smoke test")
def test_sourmash_jaccard_at_both_sizes(tmp_path):
    rng = random.Random(115)
    first = "".join(rng.choices("ACGT", k=2000))
    second = first[:1000] + "".join(rng.choices("ACGT", k=1000))
    fasta_paths = []
    for name, sequence in (("first", first), ("second", second)):
        path = tmp_path / f"{name}.fasta"
        path.write_text(f">{name}\n{sequence}\n")
        fasta_paths.append(str(path))
    sketch = tmp_path / "synthetic.sig"
    subprocess.run(["sourmash", "sketch", "dna", "-p", "k=21,k=31,scaled=1",
                    *fasta_paths, "-o", str(sketch)], check=True, capture_output=True, text=True)

    for size in (21, 31):
        output = tmp_path / f"k{size}_jaccard_similarity.csv"
        subprocess.run(["sourmash", "compare", str(sketch), "--ksize", str(size), "--csv", str(output)],
                       check=True, capture_output=True, text=True)
        with output.open(newline="") as stream:
            _, left, right = list(csv.reader(stream))
        assert (float(left[0]), float(right[1])) == (1.0, 1.0)
        assert float(left[1]) == pytest.approx(float(right[0]))
        assert 0.25 < float(left[1]) < 0.4
