"""Pure data models used by correlator, LLM analyzer, and notifier.

Separated from datadog_client so demo mode can run without the
datadog-api-client SDK installed.
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass
class LogEntry:
    timestamp: str
    service: str
    status: str
    message: str
    host: str | None = None
    trace_id: str | None = None

    def short(self) -> str:
        msg = (self.message or "").replace("\n", " ")[:300]
        return f"[{self.timestamp}] {self.status.upper()} {self.service}: {msg}"


@dataclass
class MetricPoint:
    metric: str
    points: list[tuple[float, float]]  # (timestamp_seconds, value)

    def latest(self) -> float | None:
        return self.points[-1][1] if self.points else None

    def baseline(self) -> float | None:
        """Media simple excluyendo el último 20% de la ventana."""
        if len(self.points) < 5:
            return None
        cutoff = int(len(self.points) * 0.8)
        sample = [v for _, v in self.points[:cutoff] if v is not None]
        return sum(sample) / len(sample) if sample else None


@dataclass
class DDEvent:
    title: str
    text: str
    tags: list[str]
    timestamp: int
    source: str | None = None


@dataclass
class LLMVerdict:
    """Structured output from the LLM analyzer."""
    service: str
    is_real: bool
    severity: str
    summary: str
    probable_cause: str
    next_actions: list[str]
    confidence: float

    @classmethod
    def from_dict(cls, d: dict) -> "LLMVerdict":
        return cls(
            service=str(d.get("service", "unknown")),
            is_real=bool(d.get("is_real", False)),
            severity=str(d.get("severity", "low")).lower(),
            summary=str(d.get("summary", "")),
            probable_cause=str(d.get("probable_cause", "")),
            next_actions=list(d.get("next_actions") or []),
            confidence=float(d.get("confidence") or 0.0),
        )
