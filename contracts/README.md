# Phase 2 Contract Boundary

These JSON Schemas are generated from `phase2.models` and are the source of
truth for Phase 1 producers, Phase 2 transports, Phase 3 consumers, HERMES, and
the future RL matcher.

## Ownership boundary

### Phase 1 owns

- collecting logs, traces, metrics, service health, and chaos state;
- masking and normalizing telemetry;
- stitching stack traces and clustering log templates;
- correlating trace IDs, service topology, and injected chaos;
- assigning incident identity, severity, priority, and occurrence count; and
- publishing a schema-valid incident with dataset lineage.

### Phase 2 owns

- rejecting malformed incident boundaries into quarantine;
- independently suppressing explainable operational noise;
- computing the canonical `(target_service, log_cluster_template)` fingerprint;
- retrieving exact, same-service semantic, and labeled cross-service history;
- persisting only actionable incidents in versioned contextual memory; and
- emitting a complete evidence package without proposing or executing a fix.

Phase 2 must not recluster raw logs, invent missing Phase 1 telemetry, run the
multi-agent debate, approve remediation, or bypass the shadow sandbox.

## Schemas

- `phase2_input_v1.schema.json`: one Phase 1 incident plus event identity,
  correlation, idempotency, timestamp, and dataset lineage.
- `phase2_result_v1.schema.json`: actionability decision, retrieval summary,
  matches, the complete forwarded incident context, and output event identity.
- `phase2_batch_output_v1.schema.json`: compatibility artifact for today's
  Phase 1 dataset file; contains the index report and per-incident results.

Unknown fields are forbidden in Phase 2-owned envelopes. Phase 1 incident
objects remain additive (`extra=allow`) so Phase 1 can safely add evidence
without breaking Phase 2 before a major schema version change.

Regenerate after an intentional model change:

```bash
python -m phase2.schema --output-dir contracts
```

CI regenerates these schemas and fails on uncommitted contract drift.
