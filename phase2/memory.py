"""Idempotent Chroma-backed incident memory with exact-first retrieval."""

from __future__ import annotations

import json
import os
import hashlib
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

from .models import Phase1Dataset, Phase1Incident, Phase2Match
from .normalization import incident_fingerprint, normalize_template


class Embedder(Protocol):
    def encode(self, sentences: Any, **kwargs: Any) -> Any: ...


@dataclass(frozen=True)
class IndexReport:
    received: int
    indexed: int
    rejected: int
    dataset_generated_at: str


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
        self.persist_dir = Path(
            persist_dir or os.getenv("PHASE2_CHROMA_DIR", "chroma_memory_db")
        )
        self.collection_name = collection_name or os.getenv(
            "PHASE2_COLLECTION", "sre_incident_memory_v2"
        )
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
                metadata={"hnsw:space": "cosine", "schema_version": "2"},
            )
        return self._collection

    @property
    def embedder(self) -> Embedder:
        if self._embedder is None:
            from sentence_transformers import SentenceTransformer

            model_name = os.getenv(
                "PHASE2_EMBED_MODEL", "sentence-transformers/all-MiniLM-L6-v2"
            )
            self._embedder = SentenceTransformer(model_name)
        return self._embedder

    def _embed(self, texts: list[str]) -> list[list[float]]:
        vectors = self.embedder.encode(
            texts, normalize_embeddings=True, show_progress_bar=False
        )
        return [vector.tolist() if hasattr(vector, "tolist") else list(vector) for vector in vectors]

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
        return "\n".join(
            part
            for part in (
                f"service: {event.target_service}",
                f"severity: {event.severity}",
                f"error: {evidence.log_cluster_template}",
                f"role: {topology.get('role', '')}",
                "dependencies: "
                + ", ".join(topology.get("downstream_dependencies", [])),
            )
            if part.split(":", 1)[-1].strip()
        )

    def index_dataset(self, raw_dataset: dict[str, Any] | Phase1Dataset) -> IndexReport:
        dataset = (
            raw_dataset
            if isinstance(raw_dataset, Phase1Dataset)
            else Phase1Dataset.model_validate(raw_dataset)
        )
        if not dataset.incidents:
            return IndexReport(0, 0, 0, dataset.generated_at)

        ids: list[str] = []
        documents: list[str] = []
        metadatas: list[dict[str, Any]] = []
        accepted: list[Phase1Incident] = []
        dataset_version = str((dataset.metadata or {}).get("dataset_version", "unknown"))

        for incident in dataset.incidents:
            event = incident.incident_event
            template = incident.telemetry_evidence.log_cluster_template
            if not template.strip() or not event.target_service.strip():
                continue
            fingerprint = incident_fingerprint(event.target_service, template)
            trace_ids = self._trace_ids(incident)
            # Preserve separate incidents while keeping repeated indexing idempotent.
            record_id = hashlib.sha256(
                f"{fingerprint}::{event.incident_id}".encode("utf-8")
            ).hexdigest()
            ids.append(record_id)
            documents.append(self._document(incident))
            accepted.append(incident)
            metadatas.append(
                {
                    "fingerprint": fingerprint,
                    "incident_id": event.incident_id,
                    "target_service": event.target_service,
                    "severity": event.severity,
                    "priority_score": float(event.priority_score),
                    "occurrence_count": int(event.occurrence_count),
                    "normalized_template": normalize_template(template),
                    "log_cluster_template": template,
                    "trace_ids_json": json.dumps(trace_ids),
                    "dataset_generated_at": dataset.generated_at,
                    "dataset_version": dataset_version,
                }
            )

        self.collection.upsert(
            ids=ids,
            embeddings=self._embed(documents),
            documents=documents,
            metadatas=metadatas,
        )
        return IndexReport(
            received=len(dataset.incidents),
            indexed=len(accepted),
            rejected=len(dataset.incidents) - len(accepted),
            dataset_generated_at=dataset.generated_at,
        )

    @staticmethod
    def _as_matches(results: dict[str, Any], match_type: str) -> list[Phase2Match]:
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
        return self._as_matches(shaped, "exact")

    def search(
        self,
        log_template: str,
        *,
        target_service: str | None = None,
        top_k: int = 5,
        min_similarity: float = 0.65,
    ) -> list[Phase2Match]:
        if not log_template.strip():
            raise ValueError("log_template cannot be blank")
        if not 1 <= top_k <= 50:
            raise ValueError("top_k must be between 1 and 50")
        if not 0.0 <= min_similarity <= 1.0:
            raise ValueError("min_similarity must be between 0 and 1")

        count = int(self.collection.count())
        if count == 0:
            return []
        where = {"target_service": target_service} if target_service else None
        query_text = (
            f"service: {target_service}\nerror: {log_template}"
            if target_service
            else f"error: {log_template}"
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
            for match in self._as_matches(results, "semantic")
            if match.similarity >= min_similarity
        ]
