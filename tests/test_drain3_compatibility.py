"""Compatibility tests for Drain3 log template miner and snapshot persistence."""

from __future__ import annotations

import pickle
import tempfile
import unittest
from pathlib import Path

from drain3 import TemplateMiner
from drain3.template_miner_config import TemplateMinerConfig


class TestDrain3Compatibility(unittest.TestCase):
    def test_drain3_template_extraction_and_snapshot(self):
        config = TemplateMinerConfig()

        miner = TemplateMiner(config=config)

        line1 = "Connection refused to redis-cache:6379"
        line2 = "Connection refused to redis-cache:6380"

        res1 = miner.add_log_message(line1)
        res2 = miner.add_log_message(line2)

        self.assertIsNotNone(res1)
        self.assertIsNotNone(res2)
        self.assertEqual(res1["cluster_id"], res2["cluster_id"])

        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d:
            snapshot_path = Path(d) / "drain3_state.bin"
            with open(snapshot_path, "wb") as f:
                pickle.dump(miner.drain, f)
            self.assertTrue(snapshot_path.exists())

            new_miner = TemplateMiner(config=config)
            with open(snapshot_path, "rb") as f:
                new_miner.drain = pickle.load(f)
            self.assertEqual(len(new_miner.drain.clusters), len(miner.drain.clusters))


if __name__ == "__main__":
    unittest.main()
