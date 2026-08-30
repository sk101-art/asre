"""Benchmarking suite for Phase 2 indexing throughput, query latencies, and system metrics."""

from __future__ import annotations

import json
import platform
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

from phase2.config import PROVISIONAL_MIN_SIMILARITY, VALIDATION_ARTIFACTS_DIR
from phase2.memory import IncidentMemory


def benchmark_latency() -> dict[str, Any]:
    print("--- RUNNING PHASE 2 HIGH-LOAD BENCHMARK ---")

    # Generate synthetic 100-incident indexing dataset
    synthetic_incidents = [
        {
            "incident_event": {
                "incident_id": f"synth_inc_{i}",
                "target_service": f"service_{(i % 5) + 1}",
                "severity": "CRITICAL" if i % 2 == 0 else "HIGH",
                "priority_score": 80.0 + (i % 20),
                "occurrence_count": 10 + i,
            },
            "telemetry_evidence": {
                "log_cluster_template": f"Error pattern {i}: connection refused to database host_{(i % 3) + 1}:5432",
                "log_samples": [],
            },
            "infrastructure_topology": {
                "role": "backend-api",
                "downstream_dependencies": [f"service_{(i % 5) + 2}"],
            },
            "service_health_status": {"docker_status": "running"},
            "injected_chaos_context": {},
        }
        for i in range(100)
    ]
    dataset = {"generated_at": "2026-08-30T12:00:00Z", "incidents": synthetic_incidents}

    with tempfile.TemporaryDirectory() as d:
        memory = IncidentMemory(persist_dir=Path(d))

        # Indexing throughput benchmark
        t0 = time.perf_counter()
        memory.index_dataset(dataset)
        t1 = time.perf_counter()
        indexing_time = t1 - t0
        indexing_qps = len(synthetic_incidents) / indexing_time if indexing_time > 0 else 0.0
        print(f"Indexed {len(synthetic_incidents)} incidents in {indexing_time:.3f}s ({indexing_qps:.1f} records/sec)")

        # Cold query latency benchmark
        t0 = time.perf_counter()
        memory.search("Connection refused to database host_1", min_similarity=PROVISIONAL_MIN_SIMILARITY)
        t1 = time.perf_counter()
        cold_latency_ms = (t1 - t0) * 1000.0
        print(f"Cold query latency: {cold_latency_ms:.2f} ms")

        # Warm query latency benchmark (50 queries)
        queries = [
            f"Connection refused to database host_{(i % 3) + 1}"
            for i in range(50)
        ]
        latencies = []
        t_start_warm = time.perf_counter()
        for q in queries:
            t0 = time.perf_counter()
            memory.search(q, min_similarity=PROVISIONAL_MIN_SIMILARITY)
            latencies.append((time.perf_counter() - t0) * 1000.0)
        t_end_warm = time.perf_counter()

        warm_total_time = t_end_warm - t_start_warm
        warm_qps = len(queries) / warm_total_time if warm_total_time > 0 else 0.0
        sorted_lat = sorted(latencies)
        p50 = sorted_lat[int(len(sorted_lat) * 0.50)]
        p95 = sorted_lat[int(len(sorted_lat) * 0.95)]
        p99 = sorted_lat[int(len(sorted_lat) * 0.99)]
        avg = sum(latencies) / len(latencies)

        print(f"Warm queries (50 calls): Avg = {avg:.2f} ms | p50 = {p50:.2f} ms | p95 = {p95:.2f} ms | p99 = {p99:.2f} ms | QPS = {warm_qps:.1f}")

    benchmark_report = {
        "hardware": {
            "platform": platform.platform(),
            "python_version": sys.version.split()[0],
            "processor": platform.processor() or "unknown",
        },
        "indexing": {
            "record_count": len(synthetic_incidents),
            "indexing_seconds": round(indexing_time, 4),
            "records_per_second": round(indexing_qps, 2),
        },
        "query_latency_ms": {
            "cold_latency_ms": round(cold_latency_ms, 2),
            "warm_avg_ms": round(avg, 2),
            "warm_p50_ms": round(p50, 2),
            "warm_p95_ms": round(p95, 2),
            "warm_p99_ms": round(p99, 2),
            "warm_qps": round(warm_qps, 2),
        },
    }

    VALIDATION_ARTIFACTS_DIR.mkdir(parents=True, exist_ok=True)
    out_file = VALIDATION_ARTIFACTS_DIR / "phase2_benchmark_report.json"
    out_file.write_text(json.dumps(benchmark_report, indent=2), encoding="utf-8")
    print(f"Benchmark report saved to {out_file}\n")
    return benchmark_report


if __name__ == "__main__":
    benchmark_latency()
