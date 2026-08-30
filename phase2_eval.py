"""Evaluation framework for Phase 2 embedding quality, thresholds, and metrics calculation."""

from __future__ import annotations

import json
import tempfile
from pathlib import Path
from typing import Any

from phase2.config import PROVISIONAL_MIN_SIMILARITY, VALIDATION_ARTIFACTS_DIR
from phase2.memory import IncidentMemory


def calculate_mrr(rank: int | None) -> float:
    return 1.0 / rank if rank and rank > 0 else 0.0


def calculate_ndcg(rank: int | None) -> float:
    import math

    return 1.0 / math.log2(rank + 1) if rank and rank > 0 else 0.0


def run_evaluation() -> dict[str, Any]:
    # Calibration dataset split
    calibration_dataset = {
        "generated_at": "2026-08-30T10:00:00Z",
        "incidents": [
            {
                "incident_event": {
                    "incident_id": "oom_1",
                    "target_service": "redis-cache",
                    "severity": "CRITICAL",
                    "priority_score": 95.0,
                    "occurrence_count": 15,
                },
                "telemetry_evidence": {
                    "log_cluster_template": "OOM command not allowed when used memory > 'maxmemory'.",
                    "log_samples": [],
                },
            },
            {
                "incident_event": {
                    "incident_id": "slow_query_1",
                    "target_service": "postgres-db",
                    "severity": "HIGH",
                    "priority_score": 60.0,
                    "occurrence_count": 5,
                },
                "telemetry_evidence": {
                    "log_cluster_template": "duration: 15000.000 ms  statement: SELECT * FROM giant_table",
                    "log_samples": [],
                },
            },
            {
                "incident_event": {
                    "incident_id": "conn_refused_1",
                    "target_service": "auth-service",
                    "severity": "CRITICAL",
                    "priority_score": 99.0,
                    "occurrence_count": 50,
                },
                "telemetry_evidence": {
                    "log_cluster_template": "Connection refused to redis-cache:6379",
                    "log_samples": [],
                },
            },
        ],
    }

    # Test split queries (positive + negative control cases)
    test_split_queries = [
        {
            "query": "Redis is out of memory and rejecting writes",
            "expected_id": "oom_1",
            "is_positive": True,
            "description": "OOM killer (positive)",
        },
        {
            "query": "Database query timeout fetching large table",
            "expected_id": "slow_query_1",
            "is_positive": True,
            "description": "Slow query (positive)",
        },
        {
            "query": "Cannot connect to cache server",
            "expected_id": "conn_refused_1",
            "is_positive": True,
            "description": "Connection refused (positive)",
        },
        {
            "query": "HTTP 200 OK User login succeeded",
            "expected_id": None,
            "is_positive": False,
            "description": "Normal log noise (negative control)",
        },
        {
            "query": "Unrelated kernel memory page dump on node-04",
            "expected_id": None,
            "is_positive": False,
            "description": "Unrelated kernel log (negative control)",
        },
    ]

    thresholds = [0.30, 0.40, 0.50, 0.60, 0.65, 0.70]
    eval_results: dict[str, Any] = {}

    with tempfile.TemporaryDirectory() as d:
        memory = IncidentMemory(persist_dir=Path(d))
        memory.index_dataset(calibration_dataset)

        print("--- PHASE 2 RETRIEVAL EVALUATION REPORT ---")
        print("Note: Synthetic evaluation is for regression testing only.")
        print(
            "Engineering verification complete; production retrieval-quality certification remains blocked pending human-reviewed labels."
        )
        print("\nPERFORMANCE METRICS BY THRESHOLD:")

        for t in thresholds:
            tp, fp, tn, fn = 0, 0, 0, 0
            mrr_sum, ndcg_sum = 0.0, 0.0
            pos_count = sum(1 for q in test_split_queries if q["is_positive"])

            for tc in test_split_queries:
                matches = memory.search(tc["query"], top_k=5, min_similarity=t)
                matched_ids = [m.incident_id for m in matches]

                if tc["is_positive"]:
                    if matches and matches[0].incident_id == tc["expected_id"]:
                        tp += 1
                        mrr_sum += calculate_mrr(1)
                        ndcg_sum += calculate_ndcg(1)
                    elif tc["expected_id"] in matched_ids:
                        rank = matched_ids.index(tc["expected_id"]) + 1
                        tp += 1
                        mrr_sum += calculate_mrr(rank)
                        ndcg_sum += calculate_ndcg(rank)
                    else:
                        fn += 1
                else:
                    if matches:
                        fp += 1
                    else:
                        tn += 1

            precision = tp / (tp + fp) if (tp + fp) > 0 else 0.0
            recall = tp / pos_count if pos_count > 0 else 0.0
            f1 = (
                (2 * precision * recall) / (precision + recall)
                if (precision + recall) > 0
                else 0.0
            )
            fpr = fp / (fp + tn) if (fp + tn) > 0 else 0.0
            mean_mrr = mrr_sum / pos_count if pos_count > 0 else 0.0
            mean_ndcg = ndcg_sum / pos_count if pos_count > 0 else 0.0

            eval_results[f"threshold_{t:.2f}"] = {
                "threshold": t,
                "precision": round(precision, 4),
                "recall_at_1": round(recall, 4),
                "f1_score": round(f1, 4),
                "false_positive_rate": round(fpr, 4),
                "mrr": round(mean_mrr, 4),
                "ndcg": round(mean_ndcg, 4),
            }

            print(
                f"T={t:.2f} | Precision: {precision:.2f} | Recall: {recall:.2f} | F1: {f1:.2f} | FPR: {fpr:.2f} | MRR: {mean_mrr:.2f}"
            )

    report_payload = {
        "status": "PROVISIONAL",
        "certification_note": "Engineering verification complete; production retrieval-quality certification remains blocked pending human-reviewed labels.",
        "provisional_threshold": PROVISIONAL_MIN_SIMILARITY,
        "metrics_by_threshold": eval_results,
    }

    VALIDATION_ARTIFACTS_DIR.mkdir(parents=True, exist_ok=True)
    out_file = VALIDATION_ARTIFACTS_DIR / "phase2_eval_report.json"
    out_file.write_text(json.dumps(report_payload, indent=2), encoding="utf-8")
    print(f"\nEvaluation report artifact saved to {out_file}")
    return report_payload


if __name__ == "__main__":
    run_evaluation()
