# SPDX-FileCopyrightText: 2026 OpenCHAMI Contributors
# SPDX-License-Identifier: MIT

from contextlib import redirect_stderr
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import trends


def sample(image, nodes, workers, output):
    latency = 2 if image == "new" and nodes == 10000 and workers == 4 else 1
    return dict(
        cold_ms=30,
        p95_ms=latency,
        p99_ms=5,
        throughput_per_s=500,
        peak_memory_bytes=1024,
    )


class TrendTests(unittest.TestCase):
    def test_p95_budget_for_matching_workload(self):
        images = {"candidate": "new", "baseline": "old"}
        for limit, should_pass in [(None, True), (2, True), (1.5, False)]:
            with self.subTest(limit=limit), TemporaryDirectory() as tmp:
                output = Path(tmp)
                with patch.object(trends, "measure", side_effect=sample) as measure:
                    self.assertEqual(
                        trends.run_series(images, output, limit), should_pass
                    )
                    self.assertEqual(measure.call_count, 8)
                summary = (output / "summary.md").read_text()
                self.assertEqual(
                    summary.count("Latency budget exceeded"), int(not should_pass)
                )
                if not should_pass:
                    self.assertIn(
                        "10000 nodes / 4 workers: warm p95 ratio 2 exceeded 1.5",
                        summary,
                    )

    def test_candidate_calibration_requires_four_valid_samples(self):
        with TemporaryDirectory() as tmp, redirect_stderr(StringIO()):
            output = Path(tmp)
            with patch.object(trends, "measure", side_effect=sample) as measure:
                self.assertTrue(trends.run_series({"candidate": "new"}, output))
                self.assertEqual(measure.call_count, 4)
            self.assertIn("candidate calibration", (output / "summary.md").read_text())
            with patch.object(trends, "measure", side_effect=ValueError("incomplete")):
                self.assertFalse(trends.run_series({"candidate": "new"}, output))
            self.assertIn("candidate failed", (output / "summary.md").read_text())

    def test_invalid_budget_is_rejected_before_workload(self):
        for extra in (
            ["--max-p95-ratio", "1.5"],
            ["--baseline", "old", "--max-p95-ratio", "nan"],
            ["--baseline", "old", "--max-p95-ratio", "0"],
        ):
            args = [
                "trends",
                "--candidate",
                "new",
                "--output-dir",
                ".",
                *extra,
            ]
            with self.subTest(extra=extra), redirect_stderr(StringIO()):
                with (
                    patch.object(trends.sys, "argv", args),
                    self.assertRaises(SystemExit) as raised,
                ):
                    trends.main()
                self.assertEqual(raised.exception.code, 2)
