"""End-to-end contract validation test from Phase 1 schema -> secret redaction -> policy -> retrieval evidence -> Phase 3 prompt payload."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from llm_prompt_generator import build_prompt_payload
from phase2.memory import IncidentMemory
from phase2.pipeline import process_phase1_dataset
from phase2.models import Phase2BatchOutput

from tests.phase2_test_support import FakeEmbedder

GOLDEN_DATASET_PATH = Path(__file__).parent.parent / "fixtures" / "golden_phase1_dataset.json"


class TestPhase2EndToEnd(unittest.TestCase):
    def test_golden_phase1_to_phase3_pipeline(self):
        self.assertTrue(GOLDEN_DATASET_PATH.exists(), f"Missing fixture: {GOLDEN_DATASET_PATH}")
        golden_raw = json.loads(GOLDEN_DATASET_PATH.read_text(encoding="utf-8"))

        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp_dir:
            memory = IncidentMemory(persist_dir=Path(tmp_dir) / "chroma_db", embedder=FakeEmbedder())

            # Execute Phase 2 Pipeline
            batch_output = process_phase1_dataset(golden_raw, memory=memory)

            # Assert Phase 2 batch contract
            self.assertEqual(batch_output.event_type, "phase2.batch.completed")
            self.assertGreaterEqual(batch_output.index_report.received, 2)
            self.assertGreaterEqual(len(batch_output.incidents), 2)

            # Verify only actionable incidents are indexed
            # We check the status and matching results
            actionable_count = 0
            for inc in batch_output.incidents:
                self.assertIsNotNone(inc.incident_context)
                self.assertIn(inc.actionability.decision, ["ACTIONABLE", "NON_ACTIONABLE", "QUARANTINED"])
                if inc.actionability.decision == "ACTIONABLE":
                    actionable_count += 1
                    self.assertTrue(inc.indexed)
                else:
                    self.assertFalse(inc.indexed)

            # Retrieve all documents to verify secrets are redacted
            with memory._lock_context():
                results = memory.collection.get()
                for doc in results.get("documents", []):
                    # Check that known secrets are redacted
                    self.assertNotIn("AKIA1234567890123456", doc)
                    self.assertNotIn("SuperSecretPass123", doc)
                    self.assertNotIn("eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.e30.signature", doc)
                for meta in results.get("metadatas", []):
                    # Check free-text metadata fields
                    for val in meta.values():
                        if isinstance(val, str):
                            self.assertNotIn("AKIA1234567890123456", val)
                            self.assertNotIn("SuperSecretPass123", val)
                            self.assertNotIn("eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.e30.signature", val)

            # Validate Phase2BatchOutput against Pydantic schema (extra="forbid" checks)
            raw_output = batch_output.model_dump(mode="json")
            validated = Phase2BatchOutput.model_validate(raw_output)
            self.assertEqual(validated.event_type, "phase2.batch.completed")

            # Invoke real Phase 3 prompt generator
            phase3_prompt = build_prompt_payload(raw_output)

            # Assert Phase 3 prompt payload contract
            self.assertEqual(phase3_prompt["schema_version"], "1.0")
            self.assertEqual(phase3_prompt["source"]["phase"], "phase2")
            self.assertIn("incident_event", phase3_prompt)
            self.assertIn("phase2_context", phase3_prompt)
            self.assertIn("agent_instruction", phase3_prompt)

            phase2_ctx = phase3_prompt["phase2_context"]
            self.assertIsNotNone(phase2_ctx.get("actionability"))
            self.assertIsNotNone(phase2_ctx.get("retrieval"))
            self.assertIsInstance(phase2_ctx.get("historical_memory_evidence"), list)

            # Verify that IDs and actionability reach Phase 3
            self.assertIsNotNone(phase3_prompt["source"].get("event_id"))
            self.assertIsNotNone(phase2_ctx["actionability"].get("decision"))
            self.assertIsNotNone(phase2_ctx["retrieval"].get("strategy"))


if __name__ == "__main__":
    unittest.main()
