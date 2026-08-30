import json
import tempfile
import unittest
from pathlib import Path

from phase2.memory import IncidentMemory
from phase2.models import Phase1Dataset
from phase2.pipeline import process_dataset


class E2EContractTests(unittest.TestCase):
    def test_phase1_to_phase2_contract(self):
        dataset_path = Path("frontend_data/unified_master_dataset.json")
        if not dataset_path.exists():
            self.skipTest("Master dataset missing")

        raw_dataset = json.loads(dataset_path.read_text(encoding="utf-8"))

        # Verify it conforms to Phase1Dataset schema
        Phase1Dataset.model_validate(raw_dataset)

        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d:
            memory = IncidentMemory(persist_dir=Path(d))
            report, results = process_dataset(raw_dataset, memory)

            # Basic validation that the contract flows end-to-end
            self.assertEqual(report.received, len(raw_dataset["incidents"]))
            self.assertGreaterEqual(report.indexed, 0)

            for result in results:
                self.assertIn(result.status, ("SUCCEEDED", "SKIPPED", "QUARANTINED"))
                self.assertTrue(hasattr(result, "incident_context"))
