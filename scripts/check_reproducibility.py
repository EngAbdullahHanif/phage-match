"""Record the pinned environment and CPU-only checks from a clean checkout."""

import argparse
import json
import os
import platform
import subprocess
import sys
from datetime import datetime, timezone
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def check_pins(requirements):
    packages = {}
    for line in requirements.read_text(encoding="utf-8").splitlines():
        item = line.partition("#")[0].strip()
        if not item:
            continue
        name, operator, expected = item.partition("==")
        if not operator or not name or not expected:
            raise ValueError(f"Expected an exact package pin: {item}")
        try:
            installed = version(name)
        except PackageNotFoundError:
            installed = None
        packages[name] = {"expected": expected, "installed": installed}
    return packages


def run_check(arguments):
    environment = os.environ.copy()
    environment["PATH"] = str(Path(sys.executable).parent) + os.pathsep + environment.get("PATH", "")
    result = subprocess.run([sys.executable, "-m", *arguments], cwd=ROOT, env=environment,
                            capture_output=True, text=True)
    sys.stdout.write(result.stdout)
    sys.stderr.write(result.stderr)
    check = {"exit_code": result.returncode}
    if arguments[0] == "pytest" and result.stdout.strip():
        check["summary"] = result.stdout.strip().splitlines()[-1]
    return check


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "reports/reproducibility.json")
    args = parser.parse_args()
    try:
        revision = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()
        dirty = subprocess.check_output(["git", "status", "--porcelain"], cwd=ROOT, text=True)
        if dirty:
            raise ValueError("Run this check from a clean Git checkout")
        packages = check_pins(ROOT / "requirements.txt")
    except (OSError, ValueError, subprocess.CalledProcessError) as exc:
        parser.exit(2, f"Reproducibility check: {exc}\n")

    pins_match = bool(packages) and all(p["expected"] == p["installed"] for p in packages.values())
    report = {
        "git_sha": revision,
        "checked_at_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "system": platform.system(),
        "architecture": platform.machine(),
        "python": platform.python_version(),
        "pins_match": pins_match,
        "packages": packages,
        "checks": {},
    }
    if pins_match:
        report["checks"]["pytest_core"] = run_check(("pytest", "-q", "-rs", "-m", "not optional_tools"))
        report["checks"]["pytest_optional_tools"] = run_check(("pytest", "-q", "-rs", "-m", "optional_tools"))
        report["checks"]["mocked_snakemake"] = run_check((
            "snakemake", "--cores", "1", "--scheduler", "greedy", "--forceall", "--quiet", "progress", "rules",
            "--configfile", "config.yaml", "profiles/test.yaml", "--", "all",
        ))
        evidence = ROOT / "rankings/H001/evidence_bundle.json"
        marker = ROOT / "rankings/H001/VALIDATED.txt"
        workflow = report["checks"]["mocked_snakemake"]
        workflow["mock_bundle_verified"] = False
        if workflow["exit_code"] == 0 and marker.is_file():
            try:
                bundle = json.loads(evidence.read_text(encoding="utf-8"))
                workflow["mock_bundle_verified"] = isinstance(bundle, dict) and bundle.get("test_mode") is True
            except (OSError, ValueError) as exc:
                workflow["bundle_error"] = str(exc)
    report["passed"] = (
        pins_match and all(check["exit_code"] == 0 for check in report["checks"].values())
        and report["checks"]["mocked_snakemake"]["mock_bundle_verified"]
    )
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(f"Reproducibility report: {args.output}")
    if not report["passed"]:
        parser.exit(1, "Reproducibility check failed. Review the report and test output.\n")


if __name__ == "__main__":
    main()
