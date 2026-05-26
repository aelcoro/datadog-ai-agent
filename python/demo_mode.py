"""Demo mode: drop-in replacements for DatadogClient and LLMAnalyzer that
use synthetic fixtures instead of real APIs. Lets anyone run the agent
end-to-end without Datadog or Anthropic credentials.
"""
from __future__ import annotations

import logging
import time

from correlator import CandidateIncident
from fixtures.synthetic_data import (
    ALL_LOGS,
    EVENTS,
    LLM_VERDICT_RESPONSE,
    METRICS,
)
from models import DDEvent, LLMVerdict, LogEntry, MetricPoint

log = logging.getLogger("dd-ai-agent.demo")


class DemoDatadogClient:
    """Drop-in replacement for DatadogClient that returns synthetic data."""

    def __init__(self) -> None:
        log.info("[DEMO MODE] Using synthetic Datadog fixtures — no real API calls")

    def search_logs(self, query: str, lookback_minutes: int, limit: int = 200) -> list[LogEntry]:
        # Filter fixture logs by what's in the query (basic service: match)
        service_filter = None
        if "service:" in query:
            service_filter = query.split("service:")[1].split(" ")[0]

        out: list[LogEntry] = []
        for entry in ALL_LOGS:
            if service_filter and entry["service"] != service_filter:
                continue
            out.append(LogEntry(
                timestamp=entry["timestamp"],
                service=entry["service"],
                status=entry["status"],
                message=entry["message"],
                host=entry.get("host"),
            ))
        # Simulate API latency
        time.sleep(0.05)
        return out

    def query_metric(self, query: str, lookback_minutes: int) -> MetricPoint:
        # Extract service from query like "...{service:checkout-service,env:prod}..."
        service = None
        if "service:" in query:
            service = query.split("service:")[1].split(",")[0].split("}")[0]

        if service and service in METRICS:
            for m in METRICS[service]:
                if m["metric"] == query:
                    time.sleep(0.02)
                    return MetricPoint(metric=query, points=list(m["points"]))

        # Unknown metric → empty
        return MetricPoint(metric=query, points=[])

    def list_events(self, tags: list[str], lookback_minutes: int) -> list[DDEvent]:
        out: list[DDEvent] = []
        for ev in EVENTS:
            out.append(DDEvent(
                title=ev["title"],
                text=ev["text"],
                tags=list(ev["tags"]),
                timestamp=ev["timestamp"],
                source=ev.get("source"),
            ))
        time.sleep(0.03)
        return out


class DemoLLMAnalyzer:
    """Drop-in replacement for LLMAnalyzer that returns a pre-computed verdict.

    In real usage this would call Claude via Anthropic API. In demo mode we
    return a realistic verdict that matches the synthetic scenario, so the
    end-to-end flow can be demonstrated without an API key.
    """

    def __init__(self) -> None:
        log.info("[DEMO MODE] Using pre-computed LLM verdict — no Anthropic API call")

    def analyze(self, candidates: list[CandidateIncident]) -> list[LLMVerdict]:
        if not candidates:
            return []

        # Simulate LLM thinking latency
        log.info("[DEMO MODE] Simulating LLM analysis of %d candidate(s)...", len(candidates))
        time.sleep(1.2)

        # Only return verdicts for services that the correlator flagged
        flagged_services = {c.service for c in candidates}
        verdicts: list[LLMVerdict] = []
        for item in LLM_VERDICT_RESPONSE["incidents"]:
            if item["service"] in flagged_services:
                verdicts.append(LLMVerdict.from_dict(item))

        return verdicts


class DemoNotifier:
    """Drop-in replacement for Notifier that prints to console instead of
    sending real Slack/email notifications.
    """

    def __init__(self) -> None:
        log.info("[DEMO MODE] Notifications will print to console instead of Slack/email")

    def notify(self, verdicts: list[LLMVerdict]) -> list[LLMVerdict]:
        delivered: list[LLMVerdict] = []
        for v in verdicts:
            if not v.is_real:
                log.info("[DEMO] Skipping non-real verdict for %s", v.service)
                continue
            if v.severity not in ("medium", "high"):
                log.info("[DEMO] Skipping low-severity verdict for %s", v.service)
                continue

            self._print_slack_preview(v)
            delivered.append(v)
        return delivered

    @staticmethod
    def _print_slack_preview(v: LLMVerdict) -> None:
        emoji = {"high": "🚨", "medium": "⚠️", "low": "ℹ️"}.get(v.severity, "•")
        print()
        print("=" * 70)
        print(f"  SLACK NOTIFICATION (would be sent to #ops-alerts)")
        print("=" * 70)
        print(f"{emoji}  *Incident detected — {v.service}*  [{v.severity.upper()}]")
        print(f"   Confidence: {v.confidence * 100:.0f}%")
        print()
        print(f"*Summary*: {v.summary}")
        print()
        print(f"*Probable cause*: {v.probable_cause}")
        print()
        print("*Suggested next actions*:")
        for i, action in enumerate(v.next_actions, 1):
            print(f"   {i}. {action}")
        print("=" * 70)
        print()
