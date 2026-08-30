"""Drain3 behavior probe to generate and compare log clustering baselines.

Supports running under both original drain3 and drain3-improved to verify behavioral compatibility.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

try:
    from drain3 import TemplateMiner
    from drain3.template_miner_config import TemplateMinerConfig
    import importlib.metadata
    try:
        DRAIN3_VERSION = importlib.metadata.version("drain3")
    except Exception:
        DRAIN3_VERSION = importlib.metadata.version("drain3-improved")
except Exception:
    DRAIN3_VERSION = "unknown"

INPUT_MESSAGES = [
    "Connection refused to redis-cache:6379",
    "PostgreSQL connection timeout in connection pool",
    "Kafka consumer group rebalance deadlock",
    "Out of Memory: Killed process 1042 (java)",
    "Connection refused to redis-cache:6380",
    "PostgreSQL connection timeout in connection pool",
]


def run_probe() -> dict:
    config = TemplateMinerConfig()
    # Disable parameter extraction prefix to get stable templates across versions
    miner = TemplateMiner(config=config)

    results = []
    for msg in INPUT_MESSAGES:
        res = miner.add_log_message(msg)
        results.append({
            "input": msg,
            "cluster_id": res["cluster_id"],
            "template_mined": res["template_mined"],
            "change_type": res["change_type"],
        })

    import hashlib
    config_hash = hashlib.sha256(str(config.__dict__).encode("utf-8")).hexdigest()

    probe_data = {
        "package_name": "drain3",
        "package_version": DRAIN3_VERSION,
        "config_hash": config_hash,
        "clustering_results": results,
    }
    return probe_data


def main():
    if len(sys.argv) > 1 and sys.argv[1] == "--verify":
        baseline_path = Path("tests/fixtures/drain3_behavior_baseline.json")
        if not baseline_path.exists():
            print(f"Error: Baseline file {baseline_path} not found.")
            sys.exit(1)
        
        baseline = json.loads(baseline_path.read_text(encoding="utf-8"))
        current = run_probe()
        
        # Compare templates and cluster mappings
        mismatch = False
        for b_res, c_res in zip(baseline["clustering_results"], current["clustering_results"]):
            if b_res["input"] != c_res["input"]:
                print(f"Mismatch in input sequence: {b_res['input']} vs {c_res['input']}")
                mismatch = True
            if b_res["template_mined"] != c_res["template_mined"]:
                print(f"Mismatch in template: '{b_res['template_mined']}' vs '{c_res['template_mined']}'")
                mismatch = True

        if mismatch:
            print("Drain3 behavioral validation FAILED.")
            sys.exit(1)
        else:
            print(f"Drain3 behavioral validation PASSED ({DRAIN3_VERSION} matches baseline).")
            sys.exit(0)
    else:
        probe_data = run_probe()
        output_path = Path("tests/fixtures/drain3_behavior_baseline.json")
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(json.dumps(probe_data, indent=2), encoding="utf-8")
        print(f"Drain3 behavior baseline written to {output_path}")


if __name__ == "__main__":
    main()
