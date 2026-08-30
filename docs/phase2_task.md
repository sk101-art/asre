# SRE Phase 2 Production-Hardening Progress

## Batch 1: hygiene, dependencies, and CI
- [x] Rewrite `.gitignore` as clean UTF-8 text with no NUL bytes.
- [x] Establish dependency boundaries (`requirements-phase1.txt`, `requirements-phase2.txt`, `requirements-dev.txt`, `requirements.txt`).
- [x] Fix deployment documentation in `docs/laptop1-deployment.md`.
- [x] Replace the CI workflow `.github/workflows/ci.yml`.
- [x] Run Batch 1 targeted verification.

## Batch 2: make MCP timeouts genuinely bounded
- [x] Remove `test_sleep` from the production `handle_worker_request()`.
- [x] Implement lazy, non-blocking timeout recovery and thread-safe operations in `SupervisedWorkerManager`.
- [x] Register graceful process shutdown via `atexit`.
- [x] Update and write deterministic timeout tests in `tests/test_mcp_timeout.py`.
- [x] Run Batch 2 targeted verification.

## Batch 3: make lifecycle operations truly cross-process safe
- [x] Implement service PID/lease file creation and active process check.
- [x] Acquire store lock before operations and hold through complete reset/restore/backup operations.
- [x] Implement safe backup algorithm with manifest and file hashes.
- [x] Implement safe reset algorithm with rename and rollback.
- [x] Implement safe restore algorithm with manifest verification and rollback.
- [x] Implement/update lifecycle tests in `tests/test_phase2_lifecycle.py`.
- [x] Run Batch 3 targeted verification.

## Batch 4: isolate evaluation and benchmarks
- [x] Isolate benchmarks to not use default store.
- [x] Isolate evaluation to create its own memory.
- [x] Ensure correct metric semantics (Recall@k, MRR, nDCG).
- [x] Maintain provisional threshold statement.
- [x] Run Batch 4 targeted verification.

## Batch 5: restore strict contracts and real compatibility evidence
- [x] Ensure Phase 2 version 1.0 contracts remain strict (`extra="forbid"`).
- [x] Improve golden E2E assertions in `tests/test_phase2_e2e.py`.
- [x] Implement `tools/drain3_behavior_probe.py` for baseline snapshot verification.
- [x] Run Batch 5 targeted verification.

## Batch 6: final report and validation
- [x] Update `PHASE2_10_OF_10_REPORT.md` with honest outcomes.
- [x] Run final full-suite validation.
- [x] Commit, push, and present SHA.
