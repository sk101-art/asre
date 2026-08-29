"""Phase 2 orchestration: validate, index, retrieve, and emit typed results."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from .memory import IncidentMemory, IndexReport
from .models import Phase1Dataset, Phase2Result
from .normalization import incident_fingerprint


def process_dataset(
    raw_dataset: dict[str, Any],
    memory: IncidentMemory,
    *,
    top_k: int = 5,
    min_similarity: float = 0.65,
) -> tuple[IndexReport, list[Phase2Result]]:
    dataset = Phase1Dataset.model_validate(raw_dataset)
    outputs: list[Phase2Result] = []

    for incident in dataset.incidents:
        event = incident.incident_event
        template = incident.telemetry_evidence.log_cluster_template
        fingerprint = incident_fingerprint(event.target_service, template)
        if not template.strip() or not event.target_service.strip():
            outputs.append(
                Phase2Result(
                    status="SKIPPED",
                    incident_id=event.incident_id,
                    fingerprint=fingerprint,
                    indexed=False,
                    matches=[],
                )
            )
            continue
        # Retrieve before upsert so the current record can never match itself.
        exact = memory.find_exact(event.target_service, template)
        matches = exact or memory.search(
            template,
            target_service=event.target_service,
            top_k=top_k,
            min_similarity=min_similarity,
        )
        outputs.append(
            Phase2Result(
                incident_id=event.incident_id,
                fingerprint=fingerprint,
                indexed=True,
                matches=matches,
            )
        )
    report = memory.index_dataset(dataset)
    return report, outputs


def main() -> None:
    parser = argparse.ArgumentParser(description="Index and enrich a Phase 1 dataset")
    parser.add_argument(
        "--dataset", default="frontend_data/unified_master_dataset.json"
    )
    parser.add_argument("--output", default="frontend_data/phase2_enriched.json")
    parser.add_argument("--top-k", type=int, default=5)
    parser.add_argument("--min-similarity", type=float, default=0.65)
    args = parser.parse_args()

    dataset_path = Path(args.dataset)
    raw_dataset = json.loads(dataset_path.read_text(encoding="utf-8"))
    report, results = process_dataset(
        raw_dataset,
        IncidentMemory(),
        top_k=args.top_k,
        min_similarity=args.min_similarity,
    )
    payload = {
        "schema_version": "1.0",
        "source_generated_at": report.dataset_generated_at,
        "index_report": report.__dict__,
        "incidents": [result.model_dump(mode="json") for result in results],
    }
    output_path = Path(args.output)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    temporary = output_path.with_suffix(output_path.suffix + ".tmp")
    temporary.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    temporary.replace(output_path)
    print(json.dumps(report.__dict__, indent=2))


if __name__ == "__main__":
    main()
