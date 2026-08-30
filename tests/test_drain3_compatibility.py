"""Compatibility tests for Drain3 log template miner and baseline snapshot persistence."""

from __future__ import annotations

import pickle
import unittest
from pathlib import Path

from drain3 import TemplateMiner
from drain3.template_miner_config import TemplateMinerConfig

BASELINE_SNAPSHOT_PATH = (
    Path(__file__).parent / "fixtures" / "drain3_baseline_snapshot.bin"
)


class TestDrain3Compatibility(unittest.TestCase):
    def test_drain3_baseline_snapshot_compatibility(self):
        self.assertTrue(
            BASELINE_SNAPSHOT_PATH.exists(),
            f"Missing baseline fixture: {BASELINE_SNAPSHOT_PATH}",
        )

        config = TemplateMinerConfig()
        miner = TemplateMiner(config=config)

        # Load authentic baseline snapshot
        with open(BASELINE_SNAPSHOT_PATH, "rb") as f:
            miner.drain = pickle.load(f)

        self.assertGreaterEqual(len(miner.drain.clusters), 2)

        # Mine new incoming log line and verify cluster matching against baseline
        line = "Connection refused to redis-cache:6380"
        res = miner.add_log_message(line)

        self.assertIsNotNone(res)
        self.assertIn(res["change_type"], ("none", "cluster_template_changed"))
        self.assertIn("Connection refused to ", res["template_mined"])


if __name__ == "__main__":
    unittest.main()
