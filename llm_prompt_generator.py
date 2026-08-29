"""Build the Phase 3 prompt from the canonical Phase 2 evidence contract."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from phase2.models import Phase1Dataset, Phase2BatchOutput
from phase2.normalization import incident_fingerprint


def _payload_from_phase2(batch: Phase2BatchOutput) -> dict[str, Any]:
    actionable = [item for item in batch.incidents if item.status == "SUCCEEDED"]
    if not actionable:
        raise ValueError("Phase 2 output contains no actionable incident for Phase 3")
    result = max(
        actionable,
        key=lambda item: item.incident_context.incident_event.priority_score,
    )
    incident = result.incident_context
    event = incident.incident_event
    evidence = incident.telemetry_evidence
    return {
        "schema_version": "1.0",
        "source": {
            "phase": "phase2",
            "event_id": result.event_id,
            "run_id": result.run_id,
            "correlation_id": result.correlation_id,
            "causation_id": result.causation_id,
        },
        "system_context": {
            **incident.system_context,
            "incident_fingerprint_sha256": result.fingerprint,
        },
        "incident_event": event.model_dump(mode="json"),
        "infrastructure_topology": incident.infrastructure_topology,
        "service_health_status": incident.service_health_status,
        "telemetry_evidence": evidence.model_dump(mode="json"),
        "injected_chaos_context": incident.injected_chaos_context,
        "phase2_context": {
            "actionability": result.actionability.model_dump(mode="json"),
            "retrieval": result.retrieval.model_dump(mode="json"),
            "historical_memory_evidence": [
                item.model_dump(mode="json") for item in result.matches
            ],
        },
        "agent_instruction": (
            "Analyze only the supplied telemetry and historical evidence. "
            f"Determine the root cause for {event.target_service}, cite concrete "
            "evidence, distinguish same-service from cross-service history, state "
            "uncertainty, and return a typed remediation proposal for shadow "
            "validation. Historical similarity is evidence, not execution approval."
        ),
    }


def _legacy_payload_from_phase1(dataset: Phase1Dataset) -> dict[str, Any]:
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
        "source": {"phase": "phase1_legacy_adapter"},
        "system_context": {
            **system_context,
            "incident_fingerprint_sha256": fingerprint,
        },
        "incident_event": event.model_dump(mode="json"),
        "infrastructure_topology": incident.infrastructure_topology,
        "service_health_status": incident.service_health_status,
        "telemetry_evidence": evidence.model_dump(mode="json"),
        "injected_chaos_context": incident.injected_chaos_context,
        "phase2_context": {
            "actionability": None,
            "retrieval": None,
            "historical_memory_evidence": [],
            "warning": "legacy adapter bypassed Phase 2; do not use in production",
        },
        "agent_instruction": (
            f"Analyze the supplied telemetry for {event.target_service}, cite "
            "evidence, state uncertainty, and return a typed remediation proposal "
            "for shadow validation."
        ),
    }


def build_prompt_payload(raw_payload: dict[str, Any]) -> dict[str, Any]:
    if raw_payload.get("event_type") == "phase2.batch.completed":
        return _payload_from_phase2(Phase2BatchOutput.model_validate(raw_payload))
    return _legacy_payload_from_phase1(Phase1Dataset.model_validate(raw_payload))


def write_prompt(source_path: str | Path, output_path: str | Path) -> dict[str, Any]:
    source = Path(source_path)
    target = Path(output_path)
    payload = build_prompt_payload(json.loads(source.read_text(encoding="utf-8")))
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_suffix(target.suffix + ".tmp")
    temporary.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    temporary.replace(target)
    return payload


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate the Phase 3 prompt contract")
    parser.add_argument("--source", default="frontend_data/phase2_enriched.json")
    parser.add_argument("--output", default="llm_agent_prompt.json")
    args = parser.parse_args()
    payload = write_prompt(args.source, args.output)
    print(
        json.dumps(
            {
                "status": "ok",
                "source_phase": payload["source"]["phase"],
                "incident_id": payload["incident_event"]["incident_id"],
                "output": args.output,
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
