"""Read-only MCP interface for Phase 2 incident memory with long-lived supervised worker process isolation."""

from __future__ import annotations

import multiprocessing as mp
import os
import queue
import traceback
import uuid
from typing import Any

try:
    from fastmcp import FastMCP
except (ImportError, AttributeError):
    try:
        from mcp.server.fastmcp import FastMCP  # type: ignore
    except (ImportError, AttributeError):
        class FastMCP:  # type: ignore
            def __init__(self, name: str) -> None:
                self.name = name

            def tool(self) -> Any:
                def decorator(fn: Any) -> Any:
                    return fn

                return decorator

            def run(self, **kwargs: Any) -> None:
                pass

from phase2.config import (DEFAULT_TIMEOUT_SECONDS,
                           PROVISIONAL_MIN_SIMILARITY)

mcp = FastMCP("Auto-SRE Phase 2 Memory")


def _worker_loop(request_queue: mp.Queue, response_queue: mp.Queue) -> None:
    """Worker process loop: initializes memory once and handles query requests sequentially."""
    try:
        from phase2.memory import IncidentMemory

        memory = IncidentMemory()
        memory._embed(["warmup query"])
    except Exception as init_exc:
        print(f"WORKER_INIT_ERROR: {init_exc}\n{traceback.format_exc()}", flush=True)
        response_queue.put({"error": f"WorkerInitError: {init_exc}"})
        return

    while True:
        try:
            req = request_queue.get()
            if req is None or req == "STOP":
                break

            req_id = req.get("request_id")
            action = req.get("action")
            params = req.get("params", {})

            if action == "find_exact":
                matches = memory.find_exact(
                    params.get("target_service", ""),
                    params.get("log_template", ""),
                )
                res_data = {"matches": [m.model_dump(mode="json") for m in matches]}
            elif action == "search":
                matches = memory.search(
                    params.get("error_log", ""),
                    target_service=params.get("target_service"),
                    top_k=params.get("top_k", 5),
                    min_similarity=params.get(
                        "min_similarity", PROVISIONAL_MIN_SIMILARITY
                    ),
                )
                res_data = {"matches": [m.model_dump(mode="json") for m in matches]}
            elif action == "health":
                res_data = {
                    "status": "ready",
                    "collection": memory.collection_name,
                    "records": int(memory.collection.count()),
                }
            else:
                res_data = {"error": f"Unknown action: {action}"}

            response_queue.put({"request_id": req_id, "data": res_data})
        except Exception as exc:
            response_queue.put(
                {
                    "request_id": req.get("request_id") if isinstance(req, dict) else None,
                    "error": type(exc).__name__,
                    "details": str(exc),
                }
            )


class SupervisedWorkerManager:
    """Manages a single long-lived supervised worker process with IPC queues and timeout termination."""

    def __init__(self) -> None:
        self.ctx = mp.get_context("spawn")
        self.request_queue: mp.Queue = self.ctx.Queue(maxsize=50)
        self.response_queue: mp.Queue = self.ctx.Queue(maxsize=50)
        self.process: mp.Process | None = None
        self._ensure_worker()

    def _ensure_worker(self) -> None:
        if self.process is None or not self.process.is_alive():
            self.process = self.ctx.Process(
                target=_worker_loop,
                args=(self.request_queue, self.response_queue),
                daemon=True,
            )
            self.process.start()

    def restart_worker(self) -> None:
        """Force terminate worker, discard queues, and spawn fresh worker."""
        if self.process and self.process.is_alive():
            self.process.terminate()
            self.process.join(timeout=0.5)
            if self.process.is_alive():
                self.process.kill()
                self.process.join(timeout=0.5)

        self.request_queue.close()
        self.response_queue.close()
        self.request_queue = self.ctx.Queue(maxsize=50)
        self.response_queue = self.ctx.Queue(maxsize=50)
        self.process = None
        self._ensure_worker()

    def execute_request(
        self, action: str, params: dict[str, Any], timeout_seconds: float = 15.0
    ) -> dict[str, Any]:
        self._ensure_worker()
        req_id = str(uuid.uuid4())
        payload = {"request_id": req_id, "action": action, "params": params}

        try:
            self.request_queue.put(payload, timeout=2.0)
        except queue.Full:
            return {"error": "RequestQueueFull", "matches": []}

        try:
            res = self.response_queue.get(timeout=timeout_seconds)
            if res.get("request_id") != req_id and "error" not in res:
                self.restart_worker()
                return {"error": "RequestIDMismatch", "matches": []}
            if "error" in res and res["error"] is not None and res["error"] != "ready":
                return {"error": res["error"], "matches": []}
            return res.get("data") if isinstance(res, dict) and "data" in res else res
        except queue.Empty:
            self.restart_worker()
            return {
                "error": f"Search timed out after {timeout_seconds} seconds",
                "matches": [],
            }


_worker_manager: SupervisedWorkerManager | None = None


def get_worker_manager() -> SupervisedWorkerManager:
    global _worker_manager
    if _worker_manager is None:
        _worker_manager = SupervisedWorkerManager()
    return _worker_manager


@mcp.tool()
def phase2_health() -> dict[str, Any]:
    """Return readiness and indexed-record count via worker process."""
    return get_worker_manager().execute_request("health", {}, timeout_seconds=15.0)


@mcp.tool()
def find_exact_incident(target_service: str, log_template: str) -> dict[str, Any]:
    """Find a deterministic exact match for a service and normalized template."""
    return get_worker_manager().execute_request(
        "find_exact",
        {"target_service": target_service, "log_template": log_template},
        timeout_seconds=10.0,
    )


@mcp.tool()
def search_historical_incidents(
    error_log: str,
    target_service: str | None = None,
    top_k: int = 5,
    min_similarity: float = PROVISIONAL_MIN_SIMILARITY,
    timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS,
) -> dict[str, Any]:
    """Return bounded, thresholded semantic matches with supervised worker process isolation."""
    return get_worker_manager().execute_request(
        "search",
        {
            "error_log": error_log,
            "target_service": target_service,
            "top_k": top_k,
            "min_similarity": min_similarity,
        },
        timeout_seconds=timeout_seconds,
    )


if __name__ == "__main__":
    mcp.run(
        transport=os.getenv("PHASE2_MCP_TRANSPORT", "http"),
        host=os.getenv("PHASE2_MCP_HOST", "127.0.0.1"),
        port=int(os.getenv("PHASE2_MCP_PORT", "8000")),
    )
