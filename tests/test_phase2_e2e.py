"""End-to-end contract validation test from Phase 1 schema -> secret redaction -> policy -> retrieval evidence -> Phase 3 prompt payload."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from llm_prompt_generator import build_prompt_payload
from phase2.memory import IncidentMemory
from phase2.pipeline import process_phase1_dataset

from tests.phase2_test_support import FakeEmbedder

GOLDEN_DATASET_PATH = Path(__file__).parent / "fixtures" / "golden_phase1_dataset.json"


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

            for inc in batch_output.incidents:
                self.assertEqual(inc.status, "SUCCEEDED")
                self.assertIsNotNone(inc.incident_context)

            # Invoke real Phase 3 prompt payload generator
            phase2_dict = batch_output.model_dump(mode="json")
            phase3_prompt = build_prompt_payload(phase2_dict)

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


if __name__ == "__main__":
    unittest.main()
