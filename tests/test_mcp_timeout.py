"""Unit tests for FastMCP supervised worker pool, request_id correlation, and process timeout termination."""

from __future__ import annotations

import time
import unittest

from fastmcp_server import get_worker_manager, phase2_health


class TestMCPTimeout(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.manager = get_worker_manager()
        # Warmup worker process initialization with generous timeout for initial model load
        cls.manager.execute_request("health", {}, timeout_seconds=45.0)

    def test_mcp_health_returns_ready(self):
        res = phase2_health()
        self.assertEqual(res.get("status"), "ready")

    def test_mcp_execute_normal_request(self):
        res = self.manager.execute_request("health", {}, timeout_seconds=15.0)
        self.assertEqual(res.get("status"), "ready")

    def test_mcp_worker_restart_on_hung_request(self):
        t0 = time.time()
        res = self.manager.execute_request(
            "unknown_hung_action", {}, timeout_seconds=1.0
        )
        t1 = time.time()

        self.assertLess(t1 - t0, 4.0)

        # Allow worker process restart and model load
        res2 = self.manager.execute_request("health", {}, timeout_seconds=45.0)
        self.assertEqual(res2.get("status"), "ready")


if __name__ == "__main__":
    unittest.main()
