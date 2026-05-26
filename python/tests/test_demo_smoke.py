"""Smoke test for the demo mode flow.

Runs the agent end-to-end with synthetic fixtures and asserts the
expected outcomes: candidate detection, LLM verdict, and notification.

This is the minimal test we run on every commit (no external deps needed).

Usage:
    python -m pytest tests/test_demo_smoke.py -v
    # or directly:
    python tests/test_demo_smoke.py
"""
from __future__ import annotations

import sys
from pathlib import Path

# Make project root importable
sys.path.insert(0, str(Path(__file__).parent.parent))

from correlator import Correlator
from demo_mode import DemoDatadogClient, DemoLLMAnalyzer, DemoNotifier
from agent import expand_metrics, load_config


def test_demo_flow_end_to_end():
    """Full pipeline: ingest -> correlate -> LLM -> notify."""
    config = load_config()
    dd = DemoDatadogClient()
    correlator = Correlator(config["services"])
    llm = DemoLLMAnalyzer()
    notifier = DemoNotifier()

    # 1. Ingest from fixtures
    all_logs = []
    for svc in config["services"]:
        all_logs.extend(dd.search_logs(svc["log_query"], 15))

    # Expect 10 logs total (8 checkout + 2 api-gateway)
    assert len(all_logs) == 10, f"Expected 10 logs, got {len(all_logs)}"

    checkout_logs = [l for l in all_logs if l.service == "checkout-service"]
    assert len(checkout_logs) == 8, f"Expected 8 checkout logs, got {len(checkout_logs)}"

    # 2. Metrics
    metrics = {}
    for svc in config["services"]:
        metrics[svc["name"]] = [
            dd.query_metric(q, 15)
            for q in expand_metrics(config.get("metrics", []), svc)
        ]
    assert "checkout-service" in metrics
    assert len(metrics["checkout-service"]) == 4

    # 3. Events
    events = dd.list_events(config.get("event_tags", []), 15)
    assert len(events) == 2, f"Expected 2 events, got {len(events)}"
    assert any("checkout-service" in str(e.tags) for e in events), \
        "Expected a deploy event for checkout-service"

    # 4. Correlate
    candidates = correlator.correlate(all_logs, metrics, events)
    candidate_services = [c.service for c in candidates]
    assert "checkout-service" in candidate_services, \
        f"Correlator should flag checkout-service, got {candidate_services}"

    # checkout-service should be flagged with high severity hint
    checkout_candidate = next(c for c in candidates if c.service == "checkout-service")
    assert checkout_candidate.severity_hint == "high", \
        f"Expected high severity hint, got {checkout_candidate.severity_hint}"
    assert len(checkout_candidate.reasons) >= 4, \
        f"Expected >=4 reasons for checkout, got {len(checkout_candidate.reasons)}"

    # 5. LLM analysis (deterministic in demo mode)
    verdicts = llm.analyze(candidates)
    assert len(verdicts) >= 1, "LLM should return at least one verdict"

    checkout_verdict = next(v for v in verdicts if v.service == "checkout-service")
    assert checkout_verdict.is_real is True
    assert checkout_verdict.severity == "high"
    assert checkout_verdict.confidence >= 0.8
    assert len(checkout_verdict.next_actions) >= 2

    # 6. Notify
    delivered = notifier.notify(verdicts)
    assert len(delivered) >= 1, "Notifier should deliver high-severity verdict"

    print("\n[OK] All smoke test assertions passed.")
    return True


def test_correlator_template_normalization():
    """Verify that the correlator normalizes log messages with different
    UUIDs into the same template (so a burst is detected even with unique IDs)."""
    from correlator import _template
    msg1 = "DB timeout on order_create after 5000ms, request_id=7a3f1c2e-9d4b-4f8a-b6e1-2c5a8d7e3f0a"
    msg2 = "DB timeout on order_create after 5000ms, request_id=8b4e2d3f-0c5a-5e9b-c7f2-3d6b9e8f4a1b"
    assert _template(msg1) == _template(msg2), \
        "UUIDs should be normalized into the same template"
    print(f"[OK] Template normalization: '{_template(msg1)[:80]}...'")


def test_metric_zscore_detection():
    """Verify that a clear metric spike triggers the z-score detection."""
    from models import MetricPoint
    from correlator import Correlator
    # baseline 0.1, current 4.2 should be way above z=2.5
    points = [(float(i), 0.1) for i in range(11)] + [(11.0, 4.2)]
    mp = MetricPoint(metric="test.metric", points=points)
    snap = Correlator._metric_anomaly(mp, {"name": "test"})
    assert snap is not None, "Expected anomaly detection on clear spike"
    assert "anomaly" in snap
    print(f"[OK] Z-score detection: {snap}")


if __name__ == "__main__":
    test_correlator_template_normalization()
    test_metric_zscore_detection()
    test_demo_flow_end_to_end()
    print("\n[SUCCESS] All tests passed.")
