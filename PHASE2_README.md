# Auto-SRE Phase 2: Contextual Incident Memory

Phase 2 consumes the nested, Pydantic-validated Phase 1 dataset and produces
typed historical matches for Phase 3. It is read-only from the MCP client's
perspective: indexing is an explicit pipeline operation, while agents can only
perform health, exact-match, and bounded semantic-search calls.

## Contract

- Input: `frontend_data/unified_master_dataset.json` (`DatasetMeta` v2 contract).
- Exact key: normalized `(target_service, log_cluster_template)` SHA-256.
- Vector document: service, severity, error, role, and dependency context.
- Metadata: incident ID, severity, priority, occurrence count, dataset lineage,
  and JSON-encoded OpenTelemetry trace IDs.
- Output: `frontend_data/phase2_enriched.json` with schema-versioned results.
- Blank templates are quarantined per record; they never poison a full batch.

## Run

```bash
python -m pip install -r requirements-phase2.txt
python -m phase2.pipeline \
  --dataset frontend_data/unified_master_dataset.json \
  --output frontend_data/phase2_enriched.json
python fastmcp_server.py
```

The embedding model and Chroma client load lazily. A process can therefore
start and report a useful readiness failure without crashing at import time.
The MCP server binds to loopback by default; expose it only through the
authenticated internal transport selected for the complete system.

## Retrieval policy

1. Look up the exact fingerprint first.
2. If there is no exact history, run service-scoped cosine search.
3. Return only matches at or above `min_similarity` (default `0.65`).
4. Query before indexing the current incident so it cannot match itself.
5. Treat Phase 2 matches as evidence, never as permission to execute a fix.

The later RL shortcut may use validated remediation memory, but that belongs in
a separate collection and must still pass the Phase 4 shadow sandbox.

## Acceptance gate before Phase 1 integration

- Phase 1 nested fixture maps without `null`/`unknown` substitutions.
- Re-indexing the same incident is idempotent.
- Same template on another service is not an exact match.
- Trace IDs survive as retrieval metadata.
- Empty collections and blank templates fail safely.
- Similarity thresholds and `top_k` are bounded.
- A newly indexed incident never appears as its own history.
- MCP returns structured objects and exposes no write/remediation tool.
- Phase 1 and Phase 2 tests pass in CI for PRs targeting `phase2`.
- ChromaDB 1.5.9 persists and reopens exact/semantic memory in a clean CI job.

Phase 1 to Phase 2 automatic delivery is intentionally the next gate. It should
be added only after this contract is merged, using the same typed dataset and
idempotency key rather than file-copy scripts or human-triggered commands.
