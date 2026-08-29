import json
import unittest

from phase2.memory import IncidentMemory


class FakeVector(list):
    def tolist(self):
        return list(self)


class FakeEmbedder:
    def encode(self, texts, **kwargs):
        return [FakeVector([float(len(text)), 1.0]) for text in texts]


class FakeCollection:
    def __init__(self):
        self.rows = {}

    def count(self):
        return len(self.rows)

    def upsert(self, ids, embeddings, documents, metadatas):
        for key, vector, document, metadata in zip(
            ids, embeddings, documents, metadatas
        ):
            self.rows[key] = (vector, document, metadata)

    def get(self, where=None, include=None):
        selected = [
            (key, row)
            for key, row in self.rows.items()
            if not where
            or all(row[2].get(name) == value for name, value in where.items())
        ]
        return {
            "ids": [key for key, _ in selected],
            "documents": [row[1] for _, row in selected],
            "metadatas": [row[2] for _, row in selected],
        }

    def query(self, query_embeddings, n_results, include, where=None):
        selected = [
            (key, row)
            for key, row in self.rows.items()
            if not where
            or all(row[2].get(name) == value for name, value in where.items())
        ][:n_results]
        return {
            "ids": [[key for key, _ in selected]],
            "documents": [[row[1] for _, row in selected]],
            "metadatas": [[row[2] for _, row in selected]],
            "distances": [[0.2 for _ in selected]],
        }


def sample_dataset(incident_id="auth-service_1"):
    return {
        "generated_at": "2026-08-15T10:00:00Z",
        "system_context": {},
        "metadata": {"dataset_version": "2.0.0"},
        "incidents": [
            {
                "incident_event": {
                    "incident_id": incident_id,
                    "target_service": "auth-service",
                    "priority_score": 65.5,
                    "severity": "HIGH",
                    "occurrence_count": 5,
                },
                "telemetry_evidence": {
                    "log_cluster_template": "Token secret missing",
                    "log_samples": [
                        {
                            "timestamp": "2026-08-15T10:00:00Z",
                            "level": "ERROR",
                            "content": "Token secret missing",
                            "trace_id": "trace-1",
                        }
                    ],
                    "metrics_snapshot": [],
                },
                "infrastructure_topology": {
                    "role": "authentication-service",
                    "downstream_dependencies": ["redis"],
                },
            }
        ],
    }


class MemoryTests(unittest.TestCase):
    def test_indexing_is_idempotent_and_retains_trace_metadata(self):
        collection = FakeCollection()
        memory = IncidentMemory(collection=collection, embedder=FakeEmbedder())
        first = memory.index_dataset(sample_dataset())
        second = memory.index_dataset(sample_dataset())
        self.assertEqual(first.indexed, 1)
        self.assertEqual(second.indexed, 1)
        self.assertEqual(collection.count(), 1)
        metadata = next(iter(collection.rows.values()))[2]
        self.assertEqual(json.loads(metadata["trace_ids_json"]), ["trace-1"])

    def test_blank_template_is_quarantined_without_rejecting_dataset(self):
        raw = sample_dataset()
        raw["incidents"][0]["telemetry_evidence"]["log_cluster_template"] = " "
        memory = IncidentMemory(collection=FakeCollection(), embedder=FakeEmbedder())
        report = memory.index_dataset(raw)
        self.assertEqual(report.received, 1)
        self.assertEqual(report.indexed, 0)
        self.assertEqual(report.rejected, 1)

    def test_exact_match_is_service_scoped_and_returns_similarity_one(self):
        memory = IncidentMemory(collection=FakeCollection(), embedder=FakeEmbedder())
        memory.index_dataset(sample_dataset())
        matches = memory.find_exact("auth-service", "Token secret missing")
        self.assertEqual(len(matches), 1)
        self.assertEqual(matches[0].match_type, "exact")
        self.assertEqual(matches[0].similarity, 1.0)
        self.assertEqual(
            memory.find_exact("payment-service", "Token secret missing"), []
        )

    def test_semantic_search_applies_service_filter_and_threshold(self):
        memory = IncidentMemory(collection=FakeCollection(), embedder=FakeEmbedder())
        memory.index_dataset(sample_dataset())
        self.assertEqual(
            len(
                memory.search(
                    "secret unavailable",
                    target_service="auth-service",
                    min_similarity=0.8,
                )
            ),
            1,
        )
        self.assertEqual(
            memory.search(
                "secret unavailable", target_service="payment-service"
            ),
            [],
        )
        self.assertEqual(
            memory.search("secret unavailable", min_similarity=0.81), []
        )
