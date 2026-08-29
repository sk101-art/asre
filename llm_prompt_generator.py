"""Build a Phase 3 prompt from the validated nested Phase 1 contract."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from phase2.models import Phase1Dataset
from phase2.normalization import incident_fingerprint


def build_prompt_payload(raw_dataset: dict[str, Any]) -> dict[str, Any]:
    dataset = Phase1Dataset.model_validate(raw_dataset)
    actionable = [
        item
        for item in dataset.incidents
        if item.incident_event.target_service.strip()
        and item.telemetry_evidence.log_cluster_template.strip()
    ]
    if not actionable:
        raise ValueError("dataset contains no actionable incidents")

    incident = max(
        actionable, key=lambda item: item.incident_event.priority_score
    )
    event = incident.incident_event
    evidence = incident.telemetry_evidence
    system_context = incident.system_context or dataset.system_context
    fingerprint = incident_fingerprint(
        event.target_service, evidence.log_cluster_template
    )

    return {
        "schema_version": "1.0",
        "system_context": {
            **system_context,
            "incident_fingerprint_sha256": fingerprint,
        },
        "incident_event": event.model_dump(mode="json"),
        "infrastructure_topology": incident.infrastructure_topology,
        "service_health_status": incident.service_health_status,
        "telemetry_evidence": evidence.model_dump(mode="json"),
        # Phase 1 already performs time-window/service chaos correlation. Trust it.
        "injected_chaos_context": incident.injected_chaos_context,
        "agent_instruction": (
            "Analyze only the supplied telemetry and retrieved historical evidence. "
            f"Determine the root cause for {event.target_service}, cite evidence, "
            "state uncertainty, and return a typed remediation proposal for shadow validation."
        ),
    }


def write_prompt(dataset_path: str | Path, output_path: str | Path) -> dict[str, Any]:
    source = Path(dataset_path)
    target = Path(output_path)
    payload = build_prompt_payload(json.loads(source.read_text(encoding="utf-8")))
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_suffix(target.suffix + ".tmp")
    temporary.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    temporary.replace(target)
    return payload


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate the Phase 3 prompt contract")
    parser.add_argument(
        "--dataset", default="frontend_data/unified_master_dataset.json"
    )
    parser.add_argument("--output", default="llm_agent_prompt.json")
    args = parser.parse_args()
    payload = write_prompt(args.dataset, args.output)
    print(
        json.dumps(
            {
                "status": "ok",
                "incident_id": payload["incident_event"]["incident_id"],
                "output": args.output,
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
