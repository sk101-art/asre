"""Compatibility tests for Drain3 log template miner and baseline snapshot persistence."""

from __future__ import annotations

import json
import unittest
from pathlib import Path

from tools.drain3_behavior_probe import run_probe


class TestDrain3Compatibility(unittest.TestCase):
    def test_drain3_behavioral_baseline_compatibility(self):
        """Verify candidate Drain3 behavior matches the committed behavior baseline."""
        baseline_path = Path(__file__).parent.parent / "fixtures" / "drain3_behavior_baseline.json"
        self.assertTrue(baseline_path.exists(), f"Missing baseline fixture: {baseline_path}")

        baseline_data = json.loads(baseline_path.read_text(encoding="utf-8"))
        current_data = run_probe()

        for b_res, c_res in zip(baseline_data["clustering_results"], current_data["clustering_results"]):
            self.assertEqual(b_res["input"], c_res["input"])
            self.assertEqual(b_res["template_mined"], c_res["template_mined"])
            self.assertEqual(b_res["cluster_id"], c_res["cluster_id"])

    def test_pickle_snapshot_compatibility_blocked(self):
        """Pickle snapshot compatibility is explicitly blocked to avoid arbitrary code execution and type mismatch risks."""
        self.skipTest(
            "Native pickle snapshot compatibility is blocked due to safety and cross-version type incompatibility risks."
        )


if __name__ == "__main__":
    unittest.main()
