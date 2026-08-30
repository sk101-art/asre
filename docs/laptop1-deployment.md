# Laptop 1 Dual-Environment Deployment & Dependency Isolation Guide

This document defines the deployment architecture for running Phase 1 and Phase 2 on Laptop 1 using isolated Python virtual environments to prevent dependency conflicts and unnecessary memory overhead.

---

## Environment Architecture

```
Laptop 1 Workstation
 ├── Python VirtualEnv 1: .venv_phase1
 │    └── Requirements: requirements-phase1.txt
 │    └── Workload: Log collection, telemetry processing, Drain3 log parsing
 │
 └── Python VirtualEnv 2: .venv_phase2
      └── Requirements: requirements-phase2.txt, requirements-dev.txt
      └── Workload: Incident memory vector store, supervised FastMCP worker process, semantic search
```

Clearly note: Phase 1 and Phase 2 are separate processes running in isolated virtual environments on Laptop 1.

---

## Setup Instructions

### Environment 1: Phase 1 Processing
```bash
python -m venv .venv_phase1
# Activate environment (e.g. source .venv_phase1/bin/activate or .venv_phase1\Scripts\activate on Windows)
python -m pip install --upgrade pip
python -m pip install -r requirements-phase1.txt
python -m pip check
```

### Environment 2: Phase 2 Memory & Vector Search
```bash
python -m venv .venv_phase2
# Activate environment (e.g. source .venv_phase2/bin/activate or .venv_phase2\Scripts\activate on Windows)
python -m pip install --upgrade pip
python -m pip install -r requirements-phase2.txt
python -m pip install -r requirements-dev.txt
python -m pip check
```

---

## Operation & Maintenance Guidelines

1. **Database Locking**: Phase 2 uses OS process advisory locking (`StoreLock`). Ensure Phase 1 and Phase 2 run under non-root user accounts with access to `chroma_memory_db/.store.lock`.
2. **Lifecycle Maintenance Mode**: Before running database resets, backups, or restores via `phase2_lifecycle.py`, shut down `fastmcp_server.py` to quiesce Chroma file descriptors.
3. **Supervised Worker Isolation**: FastMCP delegates queries to a single long-lived worker process via `multiprocessing.get_context('spawn')`. Hard timeouts (15s) automatically terminate and restart hung workers.
