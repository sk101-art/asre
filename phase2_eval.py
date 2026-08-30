"""Evaluation framework for Phase 2 embedding quality and thresholds."""

import tempfile
import sys
from pathlib import Path
from typing import Any

from phase2.memory import IncidentMemory

def run_evaluation() -> None:
    # Hardcoded test vectors representing an indexable dataset
    test_dataset = {
        "generated_at": "2026-08-30T10:00:00Z",
        "incidents": [
            {
                "incident_event": {
                    "incident_id": "oom_1",
                    "target_service": "redis-cache",
                    "severity": "CRITICAL",
                    "priority_score": 95.0,
                    "occurrence_count": 15
                },
                "telemetry_evidence": {
                    "log_cluster_template": "OOM command not allowed when used memory > 'maxmemory'.",
                    "log_samples": []
                }
            },
            {
                "incident_event": {
                    "incident_id": "slow_query_1",
                    "target_service": "postgres-db",
                    "severity": "HIGH",
                    "priority_score": 60.0,
                    "occurrence_count": 5
                },
                "telemetry_evidence": {
                    "log_cluster_template": "duration: 15000.000 ms  statement: SELECT * FROM giant_table",
                    "log_samples": []
                }
            },
            {
                "incident_event": {
                    "incident_id": "conn_refused_1",
                    "target_service": "auth-service",
                    "severity": "CRITICAL",
                    "priority_score": 99.0,
                    "occurrence_count": 50
                },
                "telemetry_evidence": {
                    "log_cluster_template": "Connection refused to redis-cache:6379",
                    "log_samples": []
                }
            }
        ]
    }

    # Queries that should map to specific incidents
    test_cases = [
        {
            "query": "Redis is out of memory and rejecting writes",
            "expected_id": "oom_1",
            "description": "OOM killer"
        },
        {
            "query": "Database query timeout fetching large table",
            "expected_id": "slow_query_1",
            "description": "Slow query"
        },
        {
            "query": "Cannot connect to cache server",
            "expected_id": "conn_refused_1",
            "description": "Connection refused"
        }
    ]

    thresholds = [0.4, 0.5, 0.6, 0.65, 0.7, 0.8]
    
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d:
        memory = IncidentMemory(persist_dir=Path(d))
        print("Indexing evaluation dataset using actual sentence transformer model...")
        memory.index_dataset(test_dataset)
        
        print("\nPASS/FAIL MATRIX:")
        print(f"{'Test Case':<25} | " + " | ".join(f"T={t:.2f}" for t in thresholds))
        print("-" * 26 + "+" + "-" * (len(thresholds) * 9))
        
        passes_at_65 = 0

        for tc in test_cases:
            row = [f"{tc['description']:<25}"]
            for t in thresholds:
                # Semantic search
                matches = memory.search(
                    tc["query"], 
                    top_k=1, 
                    min_similarity=t
                )
                
                if matches and matches[0].incident_id == tc["expected_id"]:
                    row.append("  PASS  ")
                    if t == 0.65:
                        passes_at_65 += 1
                else:
                    row.append("  FAIL  ")
            
            print(" |".join(row))

        print(f"\nCurrent Threshold 0.65 Accuracy: {passes_at_65}/{len(test_cases)}")

if __name__ == "__main__":
    run_evaluation()
