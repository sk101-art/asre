"""Idempotent Chroma-backed incident memory with exact-first retrieval and strict secret redaction."""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
from typing import Any, Protocol

from .config import (DEFAULT_CHROMA_DIR, DEFAULT_COLLECTION_NAME,
                     DEFAULT_EMBED_MODEL, PROVISIONAL_MIN_SIMILARITY,
                     STRUCTURED_METADATA_ALLOWLIST)
from .locking import StoreLock
from .models import IndexReport, Phase1Dataset, Phase1Incident, Phase2Match
from .normalization import (incident_fingerprint, normalize_template,
                            redact_secrets)


class Embedder(Protocol):
    def encode(self, sentences: Any, **kwargs: Any) -> Any: ...


class IncidentMemory:
    """Owns the Phase 2 collection; dependencies are lazy for fast health checks."""

    def __init__(
        self,
        persist_dir: str | Path | None = None,
        collection_name: str | None = None,
        *,
        collection: Any | None = None,
        embedder: Embedder | None = None,
    ) -> None:
        self.persist_dir = Path(persist_dir or DEFAULT_CHROMA_DIR)
        self.collection_name = collection_name or DEFAULT_COLLECTION_NAME
        self._collection = collection
        self._embedder = embedder

    @property
    def collection(self) -> Any:
        if self._collection is None:
            import chromadb

            self.persist_dir.mkdir(parents=True, exist_ok=True)
            client = chromadb.PersistentClient(path=str(self.persist_dir))
            self._collection = client.get_or_create_collection(
                name=self.collection_name,
                metadata={
                    "hnsw:space": "cosine",
                    "schema_version": "3",
                    "embedding_model": DEFAULT_EMBED_MODEL,
                },
            )
        return self._collection

    @property
    def embedder(self) -> Embedder:
        if self._embedder is None:
            from sentence_transformers import SentenceTransformer

            self._embedder = SentenceTransformer(DEFAULT_EMBED_MODEL)
        return self._embedder

    def _embed(self, texts: list[str]) -> list[list[float]]:
        # Ensure only sanitized texts reach the embedder
        sanitized_texts = [redact_secrets(t) for t in texts]
        vectors = self.embedder.encode(
            sanitized_texts, normalize_embeddings=True, show_progress_bar=False
        )
        return [
            vector.tolist() if hasattr(vector, "tolist") else list(vector)
            for vector in vectors
        ]

    @staticmethod
    def _trace_ids(incident: Phase1Incident) -> list[str]:
        return sorted(
            {
                sample.trace_id
                for sample in incident.telemetry_evidence.log_samples
                if sample.trace_id
            }
        )

    @staticmethod
    def _document(incident: Phase1Incident) -> str:
        event = incident.incident_event
        evidence = incident.telemetry_evidence
        topology = incident.infrastructure_topology
        health = incident.service_health_status
        metrics = evidence.metrics_snapshot
        cpu_values = [
            float(item.get("cpu_percent", 0.0))
            for item in metrics
            if item.get("cpu_percent") is not None
        ]
        memory_values = [
            float(item.get("memory_usage_percent", 0.0))
            for item in metrics
            if item.get("memory_usage_percent") is not None
        ]
        raw_chaos = str(
            incident.injected_chaos_context.get("active_infrastructure_mutations", "")
        ).strip()

        # Sanitize free-text components before document construction
        clean_service = redact_secrets(event.target_service)
        clean_severity = redact_secrets(event.severity)
        clean_error = redact_secrets(evidence.log_cluster_template)
        clean_role = redact_secrets(str(topology.get("role", "")))
        clean_deps = ", ".join(
            redact_secrets(str(dep))
            for dep in topology.get("downstream_dependencies", [])
        )
        clean_docker = redact_secrets(str(health.get("docker_status", "")))
        clean_health = redact_secrets(str(health.get("health_check", "")))
        clean_dep_states = redact_secrets(
            json.dumps(health.get("dependency_states", {}), sort_keys=True)
        )
        clean_chaos = redact_secrets(raw_chaos)

        parts = (
            f"service: {clean_service}",
            f"severity: {clean_severity}",
            f"error: {clean_error}",
            f"role: {clean_role}",
            f"dependencies: {clean_deps}",
            f"docker_status: {clean_docker}",
            f"health_check: {clean_health}",
            f"dependency_states: {clean_dep_states}",
            (
                f"average_cpu_percent: {sum(cpu_values) / len(cpu_values):.3f}"
                if cpu_values
                else ""
            ),
            (
                f"average_memory_percent: {sum(memory_values) / len(memory_values):.3f}"
                if memory_values
                else ""
            ),
            f"correlated_chaos: {clean_chaos}" if clean_chaos else "",
        )
        return "\n".join(
            part for part in parts if part.split(":", 1)[-1].strip()
        )

    def index_dataset(
        self,
        raw_dataset: dict[str, Any] | Phase1Dataset,
        *,
        eligible_incident_ids: set[str] | None = None,
        quarantined_incident_ids: set[str] | None = None,
    ) -> IndexReport:
        dataset = (
            raw_dataset
            if isinstance(raw_dataset, Phase1Dataset)
            else Phase1Dataset.model_validate(raw_dataset)
        )
        if not dataset.incidents:
            return IndexReport(
                received=0,
                indexed=0,
                skipped=0,
                quarantined=0,
                dataset_generated_at=dataset.generated_at,
            )

        ids: list[str] = []
        documents: list[str] = []
        metadatas: list[dict[str, Any]] = []
        accepted: list[Phase1Incident] = []
        dataset_version = str(
            (dataset.metadata or {}).get("dataset_version", "unknown")
        )

        for incident in dataset.incidents:
            event = incident.incident_event
            template = incident.telemetry_evidence.log_cluster_template
            if (
                not template.strip()
                or not event.target_service.strip()
                or (
                    eligible_incident_ids is not None
                    and event.incident_id not in eligible_incident_ids
                )
            ):
                continue
            fingerprint = incident_fingerprint(event.target_service, template)
            trace_ids = self._trace_ids(incident)
            record_id = hashlib.sha256(
                f"{fingerprint}::{event.incident_id}".encode("utf-8")
            ).hexdigest()
            ids.append(record_id)
            documents.append(self._document(incident))
            accepted.append(incident)

            # Build metadata: keep structured fields exact, redact free-text log_cluster_template
            meta = {
                "fingerprint": fingerprint,
                "incident_id": event.incident_id,
                "target_service": event.target_service,
                "severity": event.severity,
                "priority_score": float(event.priority_score),
                "occurrence_count": int(event.occurrence_count),
                "normalized_template": normalize_template(template),
                "log_cluster_template": redact_secrets(template),
                "trace_ids_json": json.dumps(trace_ids),
                "dataset_generated_at": dataset.generated_at,
                "dataset_version": dataset_version,
            }
            metadatas.append(meta)

        if ids:
            with StoreLock():
                self.collection.upsert(
                    ids=ids,
                    embeddings=self._embed(documents),
                    documents=documents,
                    metadatas=metadatas,
                )
        quarantined = len(quarantined_incident_ids or set())
        return IndexReport(
            received=len(dataset.incidents),
            indexed=len(accepted),
            skipped=max(len(dataset.incidents) - len(accepted) - quarantined, 0),
            quarantined=quarantined,
            dataset_generated_at=dataset.generated_at,
        )

    @staticmethod
    def _as_matches(
        results: dict[str, Any],
        match_type: str,
        query_target_service: str | None = None,
    ) -> list[Phase2Match]:
        ids = (results.get("ids") or [[]])[0]
        documents = (results.get("documents") or [[]])[0]
        metadatas = (results.get("metadatas") or [[]])[0]
        distances = (results.get("distances") or [[0.0] * len(ids)])[0]
        matches: list[Phase2Match] = []
        for record_id, document, metadata, distance in zip(
            ids, documents, metadatas, distances
        ):
            distance = max(0.0, float(distance))
            matches.append(
                Phase2Match(
                    incident_id=str(metadata["incident_id"]),
                    fingerprint=str(metadata.get("fingerprint", record_id)),
                    match_type=match_type,  # type: ignore[arg-type]
                    retrieval_scope=(
                        "same_service"
                        if query_target_service is None
                        or str(metadata["target_service"]) == query_target_service
                        else "cross_service"
                    ),
                    target_service=str(metadata["target_service"]),
                    severity=str(metadata["severity"]),
                    log_cluster_template=str(
                        metadata.get("log_cluster_template", document)
                    ),
                    distance=round(distance, 6),
                    similarity=round(max(0.0, min(1.0, 1.0 - distance)), 6),
                    trace_ids=json.loads(metadata.get("trace_ids_json", "[]")),
                )
            )
        return matches

    def find_exact(self, target_service: str, log_template: str) -> list[Phase2Match]:
        fingerprint = incident_fingerprint(target_service, log_template)
        with StoreLock():
            result = self.collection.get(
                where={"fingerprint": fingerprint},
                include=["documents", "metadatas"],
            )
        if not result.get("ids"):
            return []
        shaped = {
            "ids": [result["ids"]],
            "documents": [result.get("documents", [])],
            "metadatas": [result.get("metadatas", [])],
            "distances": [[0.0] * len(result["ids"])],
        }
        return self._as_matches(shaped, "exact", target_service)

    def search(
        self,
        log_template: str,
        *,
        target_service: str | None = None,
        query_target_service: str | None = None,
        top_k: int = 5,
        min_similarity: float = PROVISIONAL_MIN_SIMILARITY,
    ) -> list[Phase2Match]:
        if not log_template.strip():
            raise ValueError("log_template cannot be blank")
        if not 1 <= top_k <= 50:
            raise ValueError("top_k must be between 1 and 50")
        if not 0.0 <= min_similarity <= 1.0:
            raise ValueError("min_similarity must be between 0 and 1")

        with StoreLock():
            count = int(self.collection.count())
            if count == 0:
                return []
            where = {"target_service": target_service} if target_service else None
            clean_query = redact_secrets(log_template)
            query_text = (
                f"service: {target_service}\nerror: {clean_query}"
                if target_service
                else f"error: {clean_query}"
            )
            kwargs: dict[str, Any] = {
                "query_embeddings": self._embed([query_text]),
                "n_results": min(top_k, count),
                "include": ["documents", "metadatas", "distances"],
            }
            if where:
                kwargs["where"] = where
            results = self.collection.query(**kwargs)

        return [
            match
            for match in self._as_matches(
                results, "semantic", query_target_service or target_service
            )
            if match.similarity >= min_similarity
        ]
