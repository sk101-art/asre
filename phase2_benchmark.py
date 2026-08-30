"""Benchmarking for Phase 2 memory operations and query latency."""

import json
import time
from pathlib import Path

from phase2.memory import IncidentMemory
from phase2.models import Phase1Dataset
from phase2.pipeline import build_input_envelopes


def benchmark_latency():
    print("Loading dataset...")
    dataset_path = Path("frontend_data/unified_master_dataset.json")
    if not dataset_path.exists():
        print("Dataset not found, skipping benchmark.")
        return

    raw_dataset = json.loads(dataset_path.read_text(encoding="utf-8"))
    dataset = Phase1Dataset.model_validate(raw_dataset)
    envelopes = build_input_envelopes(dataset)

    print("Initializing IncidentMemory (lazy loading models)...")
    memory = IncidentMemory()

    # Warm up embedder
    t0 = time.perf_counter()
    memory._embed(["warm up"])
    t1 = time.perf_counter()
    print(f"Model warm-up time: {t1 - t0:.3f} seconds")

    queries = [
        env.incident.telemetry_evidence.log_cluster_template for env in envelopes[:20]
    ]
    if not queries:
        return

    print(f"Benchmarking {len(queries)} semantic queries...")
    latencies = []

    for q in queries:
        if not q.strip():
            continue
        t0 = time.perf_counter()
        memory.search(q, min_similarity=0.40)
        t1 = time.perf_counter()
        latencies.append(t1 - t0)

    if latencies:
        avg = sum(latencies) / len(latencies)
        p95 = sorted(latencies)[int(len(latencies) * 0.95)]
        print(f"Average query latency: {avg * 1000:.2f} ms")
        print(f"p95 query latency:     {p95 * 1000:.2f} ms")
        print(f"Max query latency:     {max(latencies) * 1000:.2f} ms")
        print(f"Min query latency:     {min(latencies) * 1000:.2f} ms")


if __name__ == "__main__":
    benchmark_latency()
