"""Read-only MCP interface for Phase 2 incident memory."""

from __future__ import annotations

import os
from functools import lru_cache
from typing import Any

from fastmcp import FastMCP

from phase2.memory import IncidentMemory

mcp = FastMCP("Auto-SRE Phase 2 Memory")


@lru_cache(maxsize=1)
def memory() -> IncidentMemory:
    return IncidentMemory()


@mcp.tool()
def phase2_health() -> dict[str, Any]:
    """Return readiness and indexed-record count without loading the ML model."""
    try:
        return {
            "status": "ready",
            "collection": memory().collection_name,
            "records": int(memory().collection.count()),
        }
    except Exception as exc:
        return {"status": "not_ready", "error": type(exc).__name__}


@mcp.tool()
def find_exact_incident(target_service: str, log_template: str) -> dict[str, Any]:
    """Find a deterministic exact match for a service and normalized template."""
    matches = memory().find_exact(target_service, log_template)
    return {"matches": [item.model_dump(mode="json") for item in matches]}


import concurrent.futures


@mcp.tool()
def search_historical_incidents(
    error_log: str,
    target_service: str | None = None,
    top_k: int = 5,
    min_similarity: float = 0.40,
    timeout_seconds: float = 15.0,
) -> dict[str, Any]:
    """Return bounded, thresholded semantic matches with normalized similarity."""

    def _search():
        return memory().search(
            error_log,
            target_service=target_service,
            top_k=top_k,
            min_similarity=min_similarity,
        )

    try:
        with concurrent.futures.ThreadPoolExecutor(max_workers=1) as executor:
            future = executor.submit(_search)
            matches = future.result(timeout=timeout_seconds)
            return {"matches": [item.model_dump(mode="json") for item in matches]}
    except concurrent.futures.TimeoutError:
        return {
            "error": f"Search timed out after {timeout_seconds} seconds",
            "matches": [],
        }
    except Exception as exc:
        return {"error": type(exc).__name__, "matches": []}


if __name__ == "__main__":
    mcp.run(
        transport=os.getenv("PHASE2_MCP_TRANSPORT", "http"),
        host=os.getenv("PHASE2_MCP_HOST", "127.0.0.1"),
        port=int(os.getenv("PHASE2_MCP_PORT", "8000")),
    )
