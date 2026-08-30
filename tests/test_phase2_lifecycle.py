"""Unit tests for Phase 2 memory lifecycle management (atomic directory swaps, backup manifests, OS locking)."""

from __future__ import annotations

import gc
import json
import tempfile
import unittest
from pathlib import Path

from tests.phase2_test_support import FakeEmbedder
from phase2.locking import StoreLock, StoreLockError
from phase2.memory import IncidentMemory
from phase2_lifecycle import (backup_database, reset_database,
                              restore_database, verify_backup_manifest)


class TestPhase2Lifecycle(unittest.TestCase):
    def test_backup_and_manifest_verification(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d:
            db_dir = Path(d) / "db"
            backup_dir = Path(d) / "backup"

            memory = IncidentMemory(persist_dir=db_dir, embedder=FakeEmbedder())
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
            self.assertTrue(verify_backup_manifest(b_path))

            # Corrupt manifest hash and assert failure
            manifest_file = b_path / "manifest.json"
            manifest_data = json.loads(manifest_file.read_text(encoding="utf-8"))
            for k in manifest_data["file_hashes"]:
                manifest_data["file_hashes"][k] = "badhash12345"
            manifest_file.write_text(json.dumps(manifest_data), encoding="utf-8")
            self.assertFalse(verify_backup_manifest(b_path))

    def test_atomic_tombstone_reset(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d:
            db_dir = Path(d) / "db"
            memory = IncidentMemory(persist_dir=db_dir, embedder=FakeEmbedder())
            memory.index_dataset(
                {
                    "generated_at": "2026-08-30T10:00:00Z",
                    "incidents": [
                        {
                            "incident_event": {
                                "incident_id": "life_reset_1",
                                "target_service": "test-service",
                                "severity": "HIGH",
                                "priority_score": 50.0,
                                "occurrence_count": 1,
                            },
                            "telemetry_evidence": {
                                "log_cluster_template": "Reset test error",
                                "log_samples": [],
                            },
                        }
                    ],
                }
            )
            self.assertEqual(memory.collection.count(), 1)
            memory.close()

            success = reset_database(persist_dir=db_dir, force=True)
            self.assertTrue(success)

            fresh_mem = IncidentMemory(persist_dir=db_dir, embedder=FakeEmbedder())
            self.assertEqual(fresh_mem.collection.count(), 0)

    def test_store_lock_exclusivity(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d:
            lock_path = Path(d) / "test.lock"
            with StoreLock(lock_file=lock_path):
                self.assertTrue(lock_path.exists())
                # Attempt to acquire lock again with short timeout -> expect StoreLockError
                with self.assertRaises(StoreLockError):
                    lock2 = StoreLock(lock_file=lock_path, timeout=0.2)
                    lock2.acquire()

    def test_dry_run_flag(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d:
            db_dir = Path(d) / "db"
            db_dir.mkdir(parents=True, exist_ok=True)
            res = backup_database(persist_dir=db_dir, dry_run=True)
            self.assertIsNotNone(res)

    def test_restore_with_pre_backup_and_rollback(self):
        """Restore must auto-backup current live DB, verify hashes, swap atomically, and roll back on failure."""
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d:
            db_dir = Path(d) / "db"
            backups_root = Path(d) / "backups"

            # Build original DB with 1 record
            memory = IncidentMemory(persist_dir=db_dir, embedder=FakeEmbedder())
            memory.index_dataset(
                {
                    "generated_at": "2026-08-30T10:00:00Z",
                    "incidents": [
                        {
                            "incident_event": {
                                "incident_id": "orig_1",
                                "target_service": "test-service",
                                "severity": "HIGH",
                                "priority_score": 50.0,
                                "occurrence_count": 1,
                            },
                            "telemetry_evidence": {
                                "log_cluster_template": "Original error",
                                "log_samples": [],
                            },
                        }
                    ],
                }
            )
            memory.close()

            # Create a valid backup of the original
            b_path = backup_database(persist_dir=db_dir, dest_dir=backups_root / "source")
            self.assertIsNotNone(b_path)
            self.assertTrue(verify_backup_manifest(b_path))

            # Mutate live DB so restore has something to replace
            memory2 = IncidentMemory(persist_dir=db_dir, embedder=FakeEmbedder())
            memory2.index_dataset(
                {
                    "generated_at": "2026-08-30T11:00:00Z",
                    "incidents": [
                        {
                            "incident_event": {
                                "incident_id": "mutated_1",
                                "target_service": "test-service",
                                "severity": "CRITICAL",
                                "priority_score": 90.0,
                                "occurrence_count": 2,
                            },
                            "telemetry_evidence": {
                                "log_cluster_template": "Mutated error",
                                "log_samples": [],
                            },
                        }
                    ],
                }
            )
            self.assertEqual(memory2.collection.count(), 2)
            memory2.close()

            # Restore original backup over mutated live DB
            result = restore_database(b_path, persist_dir=db_dir)
            self.assertTrue(result)

            # Live DB must now contain exactly the original record
            restored = IncidentMemory(persist_dir=db_dir, embedder=FakeEmbedder())
            self.assertEqual(restored.collection.count(), 1)
            got = restored.collection.get()
            self.assertIn("orig_1", got["metadatas"][0]["incident_id"])
            restored.close()

            # Pre-restore backup of the mutated DB must have been created (sibling of live dir)
            pre_backups = list(Path(d).glob("db_pre_restore_backup_*"))
            self.assertGreaterEqual(len(pre_backups), 1)

    def test_restore_rejects_corrupted_backup(self):
        """Restore must refuse to proceed when backup manifest hash verification fails."""
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d:
            db_dir = Path(d) / "db"
            backups_root = Path(d) / "backups"

            memory = IncidentMemory(persist_dir=db_dir, embedder=FakeEmbedder())
            memory.index_dataset(
                {
                    "generated_at": "2026-08-30T10:00:00Z",
                    "incidents": [
                        {
                            "incident_event": {
                                "incident_id": "r2_1",
                                "target_service": "test-service",
                                "severity": "HIGH",
                                "priority_score": 50.0,
                                "occurrence_count": 1,
                            },
                            "telemetry_evidence": {
                                "log_cluster_template": "Corrupt test error",
                                "log_samples": [],
                            },
                        }
                    ],
                }
            )
            memory.close()

            b_path = backup_database(persist_dir=db_dir, dest_dir=backups_root / "src")
            self.assertIsNotNone(b_path)

            # Corrupt the manifest hashes
            manifest_file = b_path / "manifest.json"
            manifest_data = json.loads(manifest_file.read_text(encoding="utf-8"))
            for k in manifest_data["file_hashes"]:
                manifest_data["file_hashes"][k] = "deadbeef"
            manifest_file.write_text(json.dumps(manifest_data), encoding="utf-8")

            result = restore_database(b_path, persist_dir=db_dir)
            self.assertFalse(result)

            # Live DB must be untouched
            intact = IncidentMemory(persist_dir=db_dir, embedder=FakeEmbedder())
            self.assertEqual(intact.collection.count(), 1)
            intact.close()

    def test_reset_retains_tombstone(self):
        """Atomic reset must preserve the tombstone directory after successful reset."""
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d:
            db_dir = Path(d) / "db"
            memory = IncidentMemory(persist_dir=db_dir, embedder=FakeEmbedder())
            memory.index_dataset(
                {
                    "generated_at": "2026-08-30T10:00:00Z",
                    "incidents": [
                        {
                            "incident_event": {
                                "incident_id": "tomb_1",
                                "target_service": "test-service",
                                "severity": "HIGH",
                                "priority_score": 50.0,
                                "occurrence_count": 1,
                            },
                            "telemetry_evidence": {
                                "log_cluster_template": "Tombstone test error",
                                "log_samples": [],
                            },
                        }
                    ],
                }
            )
            memory.close()

            success = reset_database(persist_dir=db_dir, force=True)
            self.assertTrue(success)

            tombstones = list(Path(d).glob("db_tombstone_*"))
            self.assertGreaterEqual(len(tombstones), 1, "Tombstone must be retained after reset")

    def test_reset_rejected_without_force(self):
        """Destructive reset must be refused without --force confirmation."""
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d:
            db_dir = Path(d) / "db"
            db_dir.mkdir(parents=True, exist_ok=True)
            result = reset_database(persist_dir=db_dir, force=False)
            self.assertFalse(result)


if __name__ == "__main__":
    unittest.main()
