# Auto-SRE Phase 2: Contextual Incident Memory

Phase 2 consumes the nested, Pydantic-validated Phase 1 incident contract,
independently filters operational noise, creates contextual incident memory,
and produces a complete evidence package for Phase 3 and the future RL
pre-check. It never proposes or executes remediation.

## Contract

- Canonical input: versioned `Phase2InputEnvelope`, one incident per event.
- Batch adapter: `frontend_data/unified_master_dataset.json` (`DatasetMeta` v2).
- Exact key: normalized `(target_service, log_cluster_template)` SHA-256.
- Vector document: service, severity, error, role, and dependency context.
- Metadata: incident ID, severity, priority, occurrence count, dataset lineage,
  and JSON-encoded OpenTelemetry trace IDs.
- Output: `frontend_data/phase2_enriched.json` with actionability, retrieval,
  full incident context, correlation, causation, and idempotency fields.
- Blank templates are quarantined per record; they never poison a full batch.
- Only actionable incidents are embedded; skipped noise cannot pollute memory.
- Exact and same-service matches are preferred; cross-service matches are
  allowed only as explicitly labeled semantic evidence.

## Run

```bash
python -m pip install -r requirements-phase2.txt
python -m phase2.pipeline \
  --dataset frontend_data/unified_master_dataset.json \
  --output frontend_data/phase2_enriched.json
python fastmcp_server.py
python llm_prompt_generator.py \
  --source frontend_data/phase2_enriched.json \
  --output llm_agent_prompt.json
```

The embedding model and Chroma client load lazily. A process can therefore
start and report a useful readiness failure without crashing at import time.
The MCP server binds to loopback by default; expose it only through the
authenticated internal transport selected for the complete system.

## Retrieval policy

1. Look up the exact fingerprint first.
2. If there is no exact history, run service-scoped cosine search.
3. Fill remaining evidence slots from labeled cross-service semantic matches.
4. Return only matches at or above `min_similarity` (default `0.65`).
5. Query before indexing the current incident so it cannot match itself.
6. Treat Phase 2 matches as evidence, never as permission to execute a fix.

## Actionability policy

The versioned policy scores only observable signals: Phase 1 severity and
priority, recurrence, ERROR/WARN samples, failure semantics, container/health
state, dependency degradation, and correlated chaos. A narrow benign-pattern
penalty applies only to LOW-severity healthy telemetry without ERROR/FATAL
samples. Every decision includes its score, threshold, contributing signals,
and reason codes. Missing service/template fields are quarantined.

The later RL shortcut may use validated remediation memory, but that belongs in
a separate collection and must still pass the Phase 4 shadow sandbox.

Phase 3's prompt generator consumes the Phase 2 batch output. Direct Phase 1
input remains available only as an explicitly labeled legacy adapter and must
not be used in the production path because it bypasses filtering and retrieval.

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
- Static JSON Schemas match the Pydantic contract models exactly.

Phase 1 to Phase 2 automatic delivery is intentionally the next gate. It should
be added only after this contract is merged, using the same typed dataset and
idempotency key rather than file-copy scripts or human-triggered commands.
