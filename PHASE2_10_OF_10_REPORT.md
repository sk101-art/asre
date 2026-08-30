# Phase 2 Evaluation, Operations, and Security Hardening Report

> [!IMPORTANT]
> **PROVISIONAL STATUS & CERTIFICATION GATE**
> Ground truth similarity threshold `PROVISIONAL_MIN_SIMILARITY = 0.40` is centralized as provisional. Production retrieval quality certification remains **BLOCKED** until human-reviewed ground truth labels are provided.

---

## Executive Summary

Phase 2 incident memory and retrieval services have undergone comprehensive architectural and operational hardening across all 10 core requirements and audit safety findings:

1. **Similarity Threshold Centralization**:
   Centralized `PROVISIONAL_MIN_SIMILARITY = 0.40` in `phase2/config.py`. All entry points (Pipeline, FastMCP Server, Evaluator, CLI) reference this constant.

2. **Supervised Worker Isolation & Hard FastMCP Fast-Fail**:
   - `fastmcp_server.py` delegates queries to a dedicated worker process spawned via `multiprocessing.get_context('spawn')`.
   - Missing FastMCP dependencies fail fast immediately without fake stubs.
   - Caller execution is serialized via `threading.Lock()` to prevent IPC queue response consumption race conditions.
   - Hard request timeouts (15.0s) forcibly terminate (`terminate()` / `kill()`) and restart hung worker processes.

3. **Maintenance Mode & Quiescing**:
   - `fastmcp_server.shutdown_worker()` puts the server into Maintenance Mode, stopping worker processes and closing Chroma DB file descriptors before database maintenance operations.

4. **Atomic Lifecycle Swaps & Rollbacks**:
   - `phase2_lifecycle.py` implements non-destructive atomic directory swaps (`directory.rename(tombstone)`), staged restores, and automatic rollbacks on verification failure.
   - All `ignore_errors=True` flags have been eliminated. External backups generate SHA-256 `manifest.json` file integrity hashes.

5. **Cross-Platform OS Advisory Locking**:
   - `phase2/locking.py` (`StoreLock`) derives exclusive advisory locks dynamically from each store `persist_dir` (sibling file `.<store-name>.store.lock`), keeping the lock outside the store directory so atomic tombstone/staged renames remain possible while the lock is held.
   - Lock files are truncated and updated in-place without `unlink()` calls, eliminating POSIX inode race conditions.

6. **Structured Metadata Allowlist & Secret Redaction**:
   - `redact_secrets()` sanitizes credentials, tokens, AWS keys, DSNs, and URLs from free-text components.
   - Structured metadata fields are strictly bounded by `STRUCTURED_METADATA_ALLOWLIST`.

7. **Verification & Quality Suite**:
   - **Schema Drift**: `tests/verify_schema_drift.py` regenerates contracts from live Pydantic models and diffs them byte-for-byte against the committed `contracts/*.schema.json` files; CI runs the same regeneration-and-diff on every push.
   - **E2E Contract**: `tests/test_phase2_e2e.py` validates Phase 1 schema -> secret redaction -> policy -> retrieval evidence -> real Phase 3 prompt payload generation via `llm_prompt_generator.build_prompt_payload`.
   - **Drain3 Baseline**: `tests/test_drain3_compatibility.py` compares template mining outputs against committed `tests/fixtures/drain3_baseline_snapshot.bin`.
   - **Eval Metrics**: `tests/test_phase2_eval_metrics.py` verifies Recall@1/3/5, MRR, nDCG, and FPR definitions plus a deterministic calibration/test split (threshold selected on calibration cases, final metrics reported on held-out cases).
   - **Lifecycle Safety**: `tests/test_phase2_lifecycle.py` covers backup SHA-256 manifest verification, corrupted-backup rejection, pre-restore safety backup, atomic tombstone reset with rollback, tombstone retention, and lock exclusivity.
   - **Worker Safety**: `tests/test_mcp_timeout.py` exercises a real hung worker (test-only `test_sleep` action), asserting PID change, deadline tolerance, old-process death, next-request recovery, and concurrent serialization.
   - **CI Workflow**: `.github/workflows/ci.yml` installs `requirements-phase2.txt`, runs `pip check`, regenerates and diffs schemas, and enforces coverage `>=90%`.

8. **Benchmark (Real Run)**:
   `phase2_benchmark.py` executed against 1,000 schema-valid synthetic incidents: indexing throughput 23.28 records/s, 100 concurrent queries at 4 workers (19.82 QPS), latency p50=155.87 ms / p95=583.31 ms / p99=845.61 ms, RAM 784.03 MB. Artifact: `artifacts/phase2_validation/phase2_benchmark_report.json`.

---

## Certification Status

**Engineering verification complete; production retrieval-quality certification remains blocked pending human-reviewed labels.**

All metrics in `artifacts/phase2_validation/phase2_eval_report.json` are computed strictly on synthetic query cases with a deterministic calibration/test split. They demonstrate engineering correctness of the metric implementations, not production retrieval quality. Production certification requires human-reviewed ground truth labels and remains **BLOCKED**.
