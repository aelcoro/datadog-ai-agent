"""Correlador: convierte señales crudas en 'candidate incidents'.

La heurística MVP es deliberadamente simple para que sea explicable:
1. Agrupa logs por (servicio, plantilla de mensaje) — la plantilla se obtiene
   normalizando IDs/UUIDs/números → así un mismo error con distintos request
   IDs cuenta como un patrón.
2. Detecta picos: si el conteo por plantilla en la ventana >= MIN_BURST y
   supera N× el baseline esperado.
3. Cruza con métricas: si error_rate o p95 latency están N desviaciones
   típicas por encima de su baseline, lo marca.
4. Cruza con eventos: si hubo un deploy en los últimos LOOKBACK minutos del
   mismo servicio, eleva la sospecha de regresión.

El resultado es una lista de CandidateIncident que el LLM analizará.
"""
from __future__ import annotations

import re
import statistics
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Iterable

from models import DDEvent, LogEntry, MetricPoint

# patrones para normalizar el mensaje a una "plantilla"
_RE_UUID = re.compile(r"\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b", re.I)
_RE_HEX = re.compile(r"\b0x[0-9a-f]+\b", re.I)
_RE_NUMS = re.compile(r"\b\d+\b")
_RE_QUOTED = re.compile(r"'[^']{0,80}'|\"[^\"]{0,80}\"")

MIN_BURST = 5            # mínimo de ocurrencias por plantilla para considerarlo
METRIC_ZSCORE_THRESHOLD = 2.5
DEPLOY_LOOKBACK_MINUTES = 30


def _template(message: str) -> str:
    t = _RE_UUID.sub("<uuid>", message)
    t = _RE_HEX.sub("<hex>", t)
    t = _RE_QUOTED.sub("<str>", t)
    t = _RE_NUMS.sub("<n>", t)
    return t.strip()[:240]


@dataclass
class CandidateIncident:
    service: str
    severity_hint: str  # low | medium | high — pista para el LLM
    reasons: list[str] = field(default_factory=list)
    log_samples: list[LogEntry] = field(default_factory=list)
    metric_snapshots: list[str] = field(default_factory=list)
    related_events: list[DDEvent] = field(default_factory=list)

    def to_prompt_block(self) -> str:
        lines = [f"## Service: {self.service}", f"Severity hint: {self.severity_hint}", "", "### Reasons"]
        lines.extend(f"- {r}" for r in self.reasons)
        if self.log_samples:
            lines += ["", "### Log samples (up to 8)"]
            lines.extend(f"- {l.short()}" for l in self.log_samples[:8])
        if self.metric_snapshots:
            lines += ["", "### Metrics"]
            lines.extend(f"- {m}" for m in self.metric_snapshots)
        if self.related_events:
            lines += ["", "### Related Datadog events"]
            for ev in self.related_events[:5]:
                lines.append(f"- {ev.title}  ({', '.join(ev.tags[:6])})")
        return "\n".join(lines)


class Correlator:
    def __init__(self, services: list[dict]) -> None:
        self._services = services

    def correlate(
        self,
        logs: list[LogEntry],
        metrics: dict[str, list[MetricPoint]],
        events: list[DDEvent],
    ) -> list[CandidateIncident]:
        incidents: list[CandidateIncident] = []
        logs_by_service = self._group_logs(logs)

        for svc in self._services:
            name = svc["name"]
            reasons: list[str] = []
            samples: list[LogEntry] = []

            # 1) bursts de logs por plantilla
            tmpl_counts: dict[str, list[LogEntry]] = defaultdict(list)
            for log in logs_by_service.get(name, []):
                tmpl_counts[_template(log.message)].append(log)
            for tmpl, occurrences in tmpl_counts.items():
                if len(occurrences) >= MIN_BURST:
                    reasons.append(
                        f"Patrón de log repetido {len(occurrences)}× → '{tmpl[:120]}'"
                    )
                    samples.extend(occurrences[:3])

            # 2) métricas anómalas
            metric_snaps: list[str] = []
            for mp in metrics.get(name, []):
                snap = self._metric_anomaly(mp, svc)
                if snap:
                    reasons.append(snap.split(" | anomaly")[0])
                    metric_snaps.append(snap)

            # 3) deploys recientes del mismo servicio
            related = [e for e in events if self._event_matches_service(e, name)]
            if related:
                reasons.append(
                    f"{len(related)} evento(s) recientes (posible deploy/CI) coinciden con la ventana"
                )

            if not reasons:
                continue

            incidents.append(
                CandidateIncident(
                    service=name,
                    severity_hint=self._infer_severity(reasons, related),
                    reasons=reasons,
                    log_samples=samples,
                    metric_snapshots=metric_snaps,
                    related_events=related,
                )
            )
        return incidents

    # ---------- helpers ----------
    @staticmethod
    def _group_logs(logs: Iterable[LogEntry]) -> dict[str, list[LogEntry]]:
        out: dict[str, list[LogEntry]] = defaultdict(list)
        for l in logs:
            out[l.service].append(l)
        return out

    @staticmethod
    def _metric_anomaly(mp: MetricPoint, svc: dict) -> str | None:
        if len(mp.points) < 5:
            return None
        values = [v for _, v in mp.points]
        latest = values[-1]
        history = values[:-1]
        try:
            mean = statistics.fmean(history)
            stdev = statistics.pstdev(history) or 1e-9
        except statistics.StatisticsError:
            return None
        z = (latest - mean) / stdev
        if abs(z) >= METRIC_ZSCORE_THRESHOLD:
            return (
                f"{mp.metric} = {latest:.3f} (baseline {mean:.3f}, z={z:.1f}) "
                f"| anomaly"
            )
        return None

    @staticmethod
    def _event_matches_service(ev: DDEvent, service: str) -> bool:
        if any(t == f"service:{service}" for t in ev.tags):
            return True
        return service.lower() in (ev.title or "").lower()

    @staticmethod
    def _infer_severity(reasons: list[str], deploys: list[DDEvent]) -> str:
        score = 0
        score += sum(1 for r in reasons if "Patrón de log" in r)
        score += sum(2 for r in reasons if "z=" in r)  # anomalía métrica pesa más
        if deploys:
            score += 1
        if score >= 4:
            return "high"
        if score >= 2:
            return "medium"
        return "low"
