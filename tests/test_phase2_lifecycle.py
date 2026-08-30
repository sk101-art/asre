"""Unit tests for Phase 2 operational lifecycle, tombstone reset, manifests, and OS locking."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from phase2.locking import StoreLock, StoreLockError
from phase2.memory import IncidentMemory
from phase2_lifecycle import (backup_database, reset_database, restore_database,
                             verify_backup_manifest)


class TestPhase2Lifecycle(unittest.TestCase):
    def test_backup_and_manifest_verification(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d:
            db_dir = Path(d) / "db"
            backup_dir = Path(d) / "backup"

            memory = IncidentMemory(persist_dir=db_dir)
            memory.index_dataset(
                {
                    "generated_at": "2026-08-30T10:00:00Z",
                    "incidents": [
                        {
                            "incident_event": {
                                "incident_id": "life_1",
                                "target_service": "test-service",
                                "severity": "HIGH",
                                "priority_score": 50.0,
                                "occurrence_count": 1,
                            },
                            "telemetry_evidence": {
                                "log_cluster_template": "Test error",
                                "log_samples": [],
                            },
                        }
                    ],
                }
            )

            b_path = backup_database(persist_dir=db_dir, dest_dir=backup_dir)
            self.assertIsNotNone(b_path)
            self.assertTrue(verify_backup_manifest(backup_dir))

            manifest_file = backup_dir / "manifest.json"
            manifest_file.write_text("{\"file_hashes\": {\"bad_file\": \"invalid_hash\"}}", encoding="utf-8")
            self.assertFalse(verify_backup_manifest(backup_dir))

    def test_atomic_tombstone_reset(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d:
            db_dir = Path(d) / "db"
            memory = IncidentMemory(persist_dir=db_dir)
            memory.index_dataset(
                {
                    "generated_at": "2026-08-30T10:00:00Z",
                    "incidents": [
                        {
                            "incident_event": {
                                "incident_id": "life_2",
                                "target_service": "test-service",
                                "severity": "HIGH",
                                "priority_score": 50.0,
                                "occurrence_count": 1,
                            },
                            "telemetry_evidence": {
                                "log_cluster_template": "Test error 2",
                                "log_samples": [],
                            },
                        }
                    ],
                }
            )
            self.assertEqual(memory.collection.count(), 1)
            memory._collection = None

            success = reset_database(persist_dir=db_dir, force=True)
            self.assertTrue(success)

            fresh_mem = IncidentMemory(persist_dir=db_dir)
            self.assertEqual(fresh_mem.collection.count(), 0)

            tombstones = list(db_dir.parent.glob("db_tombstone_*"))
            self.assertGreaterEqual(len(tombstones), 1)

    def test_store_lock_exclusivity(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d:
            lock_path = Path(d) / "test.lock"
            with StoreLock(lock_file=lock_path):
                lock2 = StoreLock(lock_file=lock_path, timeout=0.2)
                with self.assertRaises(StoreLockError):
                    lock2.acquire()

    def test_dry_run_zero_writes(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d:
            db_dir = Path(d) / "db"
            db_dir.mkdir(parents=True, exist_ok=True)
            b_path = backup_database(persist_dir=db_dir, dry_run=True)
            self.assertIsNotNone(b_path)
            self.assertFalse(b_path.exists())


if __name__ == "__main__":
    unittest.main()
