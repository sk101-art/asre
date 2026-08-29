"""Typed boundary models for Phase 1 input and Phase 2 output."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


class IncidentEvent(BaseModel):
    model_config = ConfigDict(extra="allow")

    incident_id: str
    target_service: str
    priority_score: float = 0.0
    severity: str = "LOW"
    occurrence_count: int = 1


class LogSample(BaseModel):
    model_config = ConfigDict(extra="allow")

    timestamp: str
    level: str
    content: str
    trace_id: str | None = None
    span_id: str | None = None


class TelemetryEvidence(BaseModel):
    model_config = ConfigDict(extra="allow")

    log_cluster_template: str
    log_samples: list[LogSample] = Field(default_factory=list)
    metrics_snapshot: list[dict[str, Any]] = Field(default_factory=list)

class Phase1Incident(BaseModel):
    model_config = ConfigDict(extra="allow")

    incident_event: IncidentEvent
    telemetry_evidence: TelemetryEvidence
    system_context: dict[str, Any] = Field(default_factory=dict)
    infrastructure_topology: dict[str, Any] = Field(default_factory=dict)
    service_health_status: dict[str, Any] = Field(default_factory=dict)
    injected_chaos_context: dict[str, Any] = Field(default_factory=dict)


class Phase1Dataset(BaseModel):
    model_config = ConfigDict(extra="allow")

    generated_at: str
    metadata: dict[str, Any] | None = None
    system_context: dict[str, Any] = Field(default_factory=dict)
    incidents: list[Phase1Incident]


class Phase2Match(BaseModel):
    incident_id: str
    fingerprint: str
    match_type: Literal["exact", "semantic"]
    target_service: str
    severity: str
    log_cluster_template: str
    distance: float
    similarity: float
    trace_ids: list[str] = Field(default_factory=list)


class Phase2Result(BaseModel):
    schema_version: str = "1.0"
    phase: Literal["phase2"] = "phase2"
    status: Literal["SUCCEEDED", "SKIPPED", "FAILED"] = "SUCCEEDED"
    incident_id: str
    fingerprint: str
    indexed: bool
    matches: list[Phase2Match] = Field(default_factory=list)
    produced_at: str = Field(
        default_factory=lambda: datetime.now(timezone.utc).isoformat()
    )
