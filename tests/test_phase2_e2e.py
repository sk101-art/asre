"""Golden End-to-End contract tests verifying Phase 1 -> Phase 2 -> Phase 3 pipeline flow."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from phase2.memory import IncidentMemory
from phase2.models import Phase1Dataset, Phase2BatchOutput
from phase2.pipeline import process_dataset


class GoldenE2EContractTests(unittest.TestCase):
    def test_golden_phase1_to_phase2_contract(self):
        fixture_path = Path(__file__).parent / "fixtures" / "golden_phase1_dataset.json"
        self.assertTrue(fixture_path.exists(), "Golden fixture file must exist for E2E tests")

        raw_dataset = json.loads(fixture_path.read_text(encoding="utf-8"))

        # 1. Validate Phase 1 input dataset schema
        dataset = Phase1Dataset.model_validate(raw_dataset)
        self.assertEqual(len(dataset.incidents), 2)

        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d:
            memory = IncidentMemory(persist_dir=Path(d))
            report, results = process_dataset(raw_dataset, memory)

            # 2. Assert index report correctness
            self.assertEqual(report.received, 2)
            self.assertEqual(report.indexed, 2)
            self.assertEqual(report.skipped, 0)
            self.assertEqual(report.quarantined, 0)

            # 3. Assert Phase 2 results schema and contract
            self.assertEqual(len(results), 2)
            for result in results:
                self.assertEqual(result.status, "SUCCEEDED")
                self.assertTrue(result.indexed)
                self.assertTrue(hasattr(result, "incident_context"))

            # 4. Assert secret redaction in stored documents & embeddings
            doc_1 = memory.collection.get(ids=[memory.collection.get()["ids"][0]])["documents"][0]
            self.assertNotIn("AKIA1234567890123456", doc_1)
            self.assertNotIn("SuperSecretPass123", doc_1)

            # 5. Assert Phase 3 Batch Output envelope schema validation
            batch_output = Phase2BatchOutput(
                source_generated_at=report.dataset_generated_at,
                index_report=report,
                incidents=results,
            )
            serialized = batch_output.model_dump_json()
            revalidated = Phase2BatchOutput.model_validate_json(serialized)
            self.assertEqual(len(revalidated.incidents), 2)


if __name__ == "__main__":
    unittest.main()
