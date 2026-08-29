import json
import unittest
from pathlib import Path

from llm_prompt_generator import build_prompt_payload
from phase2.models import Phase1Dataset
from phase2.normalization import incident_fingerprint, normalize_template


FIXTURE = Path(__file__).parent / "fixtures" / "unified_master_dataset_sample.json"


def load_fixture():
    return json.loads(FIXTURE.read_text(encoding="utf-8"))


class ContractTests(unittest.TestCase):
    def test_nested_phase1_contract_is_preserved_in_prompt(self):
        payload = build_prompt_payload(load_fixture())
        self.assertEqual(payload["incident_event"]["incident_id"], "auth-service_1")
        self.assertEqual(payload["incident_event"]["target_service"], "auth-service")
        self.assertTrue(
            payload["telemetry_evidence"]["log_cluster_template"].startswith(
                "java.lang.NullPointerException"
            )
        )
        self.assertEqual(payload["system_context"]["current_health_score"], 95.0)
        self.assertEqual(
            payload["injected_chaos_context"]["active_infrastructure_mutations"], ""
        )

    def test_highest_priority_incident_is_selected_even_if_input_is_unsorted(self):
        raw = load_fixture()
        lower = json.loads(json.dumps(raw["incidents"][0]))
        lower["incident_event"].update(
            incident_id="auth-service_2", priority_score=1.0
        )
        higher = raw["incidents"][0]
        higher["incident_event"]["priority_score"] = 90.0
        raw["incidents"] = [lower, higher]
        self.assertEqual(
            build_prompt_payload(raw)["incident_event"]["incident_id"],
            "auth-service_1",
        )

    def test_blank_templates_do_not_generate_phase3_prompt(self):
        raw = load_fixture()
        raw["incidents"][0]["telemetry_evidence"]["log_cluster_template"] = "  "
        # The dataset remains parseable so one bad incident cannot poison the batch.
        Phase1Dataset.model_validate(raw)
        with self.assertRaises(ValueError):
            build_prompt_payload(raw)

    def test_fingerprint_uses_only_contract_key_and_normalizes_noise(self):
        a = incident_fingerprint(" Auth-Service ", "Timeout  0xABC")
        b = incident_fingerprint("auth-service", "timeout 0xdef")
        self.assertEqual(a, b)
        self.assertEqual(normalize_template(" A\n B "), "a b")
