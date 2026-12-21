# SPDX-FileCopyrightText: 2026 OpenCHAMI Contributors
# SPDX-License-Identifier: MIT
"""Compare boot-service images in fresh containers on one host."""

import argparse
import json
import math
from pathlib import Path
import subprocess
import sys


HARNESS = Path(__file__).with_name("run.py")
METRICS = ("cold_ms", "p95_ms", "p99_ms", "throughput_per_s", "peak_memory_bytes")


def measure(image, nodes, workers, output):
    command = [
        sys.executable,
        str(HARNESS),
        "--image",
        image,
        "--nodes",
        str(nodes),
        "--workers",
        str(workers),
        "--output",
        str(output),
    ]
    status = subprocess.run(command, check=False)
    if status.returncode:
        raise ValueError(f"workload exited {status.returncode}")

    report = json.loads(output.read_text())
    expected = {
        "nodes": nodes,
        "workers": workers,
        "image_id": image,
        "completed": 128,
        "restarts": 0,
        "errors": 0,
    }
    for key, value in expected.items():
        if report.get(key) != value:
            raise ValueError(f"{key}: expected {value!r}, got {report.get(key)!r}")
    for key in METRICS:
        value = report.get(key)
        if type(value) not in (int, float) or not math.isfinite(value) or value <= 0:
            raise ValueError(f"missing or invalid {key}")
    return report


def run_series(images, output_dir):
    output_dir.mkdir(parents=True, exist_ok=True)
    failures = {}
    rows = []
    for nodes in (1000, 10000):
        for workers in (1, 4):
            samples = {}
            for label, image in images.items():
                if label in failures:
                    continue
                path = output_dir / f"{label}-{nodes}-{workers}.json"
                try:
                    samples[label] = measure(image, nodes, workers, path)
                except (ValueError, OSError) as exc:
                    failures[label] = f"{nodes} nodes / {workers} workers: {exc}"
                    print(f"{label}: {failures[label]}", file=sys.stderr, flush=True)
            for label, sample in samples.items():
                baseline = samples.get("baseline")
                ratio = "—"
                if label == "candidate" and baseline:
                    ratio = f"{sample['p95_ms'] / baseline['p95_ms']:.2f}×"
                peak_mib = sample["peak_memory_bytes"] / (1024 * 1024)
                rows.append(
                    f"| {label} | {nodes} | {workers} | {sample['cold_ms']:.2f} "
                    f"| {sample['p95_ms']:.2f} | {sample['p99_ms']:.2f} "
                    f"| {sample['throughput_per_s']:.1f} | {peak_mib:.1f} | {ratio} |"
                )

    mode = (
        "paired comparison"
        if "baseline" in images
        else "candidate calibration (no baseline configured)"
    )
    summary = [
        f"## Boot inventory performance — {mode}",
        "",
        "| Image | Nodes | Workers | Cold ms | Warm p95 ms | Warm p99 ms | Warm scripts/s | Peak MiB | p95 vs baseline |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|",
        *rows,
    ]
    for label, reason in failures.items():
        summary.extend(["", f"**{label} failed** at {reason}"])
    (output_dir / "summary.md").write_text("\n".join(summary) + "\n")
    return not failures


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--candidate", required=True, help="Local Docker image ID")
    parser.add_argument(
        "--baseline", help="Local Docker image ID of the approved baseline"
    )
    parser.add_argument("--output-dir", required=True, type=Path)
    args = parser.parse_args()
    images = {"candidate": args.candidate}
    if args.baseline:
        images["baseline"] = args.baseline
    return 0 if run_series(images, args.output_dir) else 1


if __name__ == "__main__":
    sys.exit(main())
