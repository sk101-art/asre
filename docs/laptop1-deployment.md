# Laptop 1 Deployment Architecture & Dual Environment Isolation Guide

This document defines the deployment architecture for running Auto-SRE Phase 1 and Phase 2 on Laptop 1 while maintaining strict dependency isolation, clean event boundaries, and operational health checks.

---

## 1. Environment Isolation Strategy

To prevent dependency conflicts (e.g. log mining parsers, `drain3-improved` fork vs legacy `drain3` dependencies, ML model runtimes), Phase 1 and Phase 2 MUST run in separate virtual environments or Docker containers on Laptop 1.

```
+--------------------------------------------------------------------------+
|                                LAPTOP 1                                  |
|                                                                          |
|  +--------------------------------+  +--------------------------------+  |
|  |    Phase 1 Environment (venv1) |  |   Phase 2 Environment (venv2)  |  |
|  | - Telemetry Ingestion          |  | - Incident Memory Store        |  |
|  | - Log Clustering (Drain3)      |  | - ChromaDB & Vector Embeddings |  |
|  | - Chaos Context Correlation    |  | - MCP FastMCP Server           |  |
|  +---------------+----------------+  +----------------+---------------+  |
|                  |                                    |                  |
|                  +------> [ Event Boundary JSON ] <---+                  |
|                           (unified_master_dataset.json)                  |
+--------------------------------------------------------------------------+
```

### Setup Virtual Environments

```bash
# Phase 1 Environment
python -m venv .venv_phase1
source .venv_phase1/bin/activate  # or .venv_phase1\Scripts\activate on Windows
pip install -r requirements-phase1.txt

# Phase 2 Environment
python -m venv .venv_phase2
source .venv_phase2/bin/activate  # or .venv_phase2\Scripts\activate on Windows
pip install -r requirements.txt
```

---

## 2. Future Event Boundary Schema

Phase 1 produces the incident dataset envelope. Phase 2 ingests this envelope boundary:

- **Producer**: Phase 1 Telemetry Pipeline
- **Artifact**: `frontend_data/unified_master_dataset.json`
- **Consumer**: Phase 2 Batch Processing (`phase2/pipeline.py`) or MCP Server (`fastmcp_server.py`)

### Input Event Schema (`Phase2InputEnvelope`)
- `event_id`: Stable UUID string (`evt_...`)
- `run_id`: Execution run identifier (`run_...`)
- `correlation_id`: End-to-end trace identifier (`trace_...`)
- `idempotency_key`: Deduplication hash key
- `incident`: Complete Phase 1 incident data model (`Phase1Incident`)

---

## 3. Operational Commands & Health Checks

### Phase 2 Memory Store Operational Commands
```bash
# Run atomic tombstone reset with safety verification
python phase2_lifecycle.py --reset --force

# Create quiesced external backup with SHA-256 manifest
python phase2_lifecycle.py --backup

# Restore from external backup with pre-restore safety backup
python phase2_lifecycle.py --restore artifacts/phase2_backups/backup_20260830_100000

# Dry-run lifecycle command preview
python phase2_lifecycle.py --reset --dry-run
```

### Health Check Endpoints & Probes
- **MCP Server Health Probe**:
  ```bash
  python fastmcp_server.py
  # Endpoint: phase2_health() -> {"status": "ready", "collection": "sre_incident_memory_v3", "records": N}
  ```

---

## 4. Drain3 Fork & Dependency Isolation Notice

> [!CAUTION]
> **Dependency Isolation Policy**: Passing automated compatibility tests for `drain3-improved` does NOT automatically approve global replacement of `drain3` in Phase 1 production environments.
>
> Phase 1 log clustering and Phase 2 vector memory MUST remain isolated in their respective Python environments on Laptop 1. Any potential migration of Phase 1 to `drain3-improved` requires separate snapshot regression testing and explicit approval.
