"""Synthetic Datadog log entries.

Scenario: checkout-service is showing a burst of database timeout errors
following a recent deployment. api-gateway shows some noise but no clear
pattern. auth-service is quiet.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

# Generate timestamps over the last 15 minutes
_NOW = datetime.now(timezone.utc)


def _ts(minutes_ago: int) -> str:
    return (_NOW - timedelta(minutes=minutes_ago)).isoformat()


# checkout-service: clear burst of DB timeouts with different request IDs
# (the correlator should normalize these to a single template)
CHECKOUT_LOGS = [
    {
        "timestamp": _ts(2),
        "service": "checkout-service",
        "status": "error",
        "message": "DB timeout on order_create after 5000ms, request_id=7a3f1c2e-9d4b-4f8a-b6e1-2c5a8d7e3f0a",
        "host": "checkout-prod-7",
    },
    {
        "timestamp": _ts(3),
        "service": "checkout-service",
        "status": "error",
        "message": "DB timeout on order_create after 5000ms, request_id=8b4e2d3f-0c5a-5e9b-c7f2-3d6b9e8f4a1b",
        "host": "checkout-prod-3",
    },
    {
        "timestamp": _ts(4),
        "service": "checkout-service",
        "status": "error",
        "message": "DB timeout on order_create after 5000ms, request_id=9c5f3e4a-1d6b-6f0c-d8a3-4e7c0f9a5b2c",
        "host": "checkout-prod-7",
    },
    {
        "timestamp": _ts(5),
        "service": "checkout-service",
        "status": "error",
        "message": "DB timeout on order_create after 5000ms, request_id=0d6a4f5b-2e7c-7a1d-e9b4-5f8d1a0b6c3d",
        "host": "checkout-prod-3",
    },
    {
        "timestamp": _ts(6),
        "service": "checkout-service",
        "status": "error",
        "message": "DB timeout on order_create after 5000ms, request_id=1e7b5a6c-3f8d-8b2e-f0c5-6a9e2b1c7d4e",
        "host": "checkout-prod-7",
    },
    {
        "timestamp": _ts(7),
        "service": "checkout-service",
        "status": "error",
        "message": "DB timeout on order_create after 5000ms, request_id=2f8c6b7d-4a9e-9c3f-a1d6-7b0f3c2d8e5f",
        "host": "checkout-prod-3",
    },
    {
        "timestamp": _ts(8),
        "service": "checkout-service",
        "status": "warn",
        "message": "Connection pool exhausted, waiting 200ms for available connection",
        "host": "checkout-prod-7",
    },
    {
        "timestamp": _ts(10),
        "service": "checkout-service",
        "status": "warn",
        "message": "Connection pool exhausted, waiting 300ms for available connection",
        "host": "checkout-prod-3",
    },
]

# api-gateway: low-level noise, no clear pattern (should not trigger)
API_GATEWAY_LOGS = [
    {
        "timestamp": _ts(3),
        "service": "api-gateway",
        "status": "warn",
        "message": "Upstream slow response 1200ms for /api/v1/products",
        "host": "gw-prod-1",
    },
    {
        "timestamp": _ts(11),
        "service": "api-gateway",
        "status": "error",
        "message": "Client disconnected mid-request 0x7f3a2b",
        "host": "gw-prod-2",
    },
]

# auth-service: quiet
AUTH_LOGS = []

ALL_LOGS = CHECKOUT_LOGS + API_GATEWAY_LOGS + AUTH_LOGS


# Synthetic metric series. Each entry: (timestamp_seconds, value)
# checkout-service error rate: baseline 0.1%, spiking to 4.2% (z-score >> 2.5)
_now_ts = int(_NOW.timestamp())


def _metric_series(baseline: float, current: float, spike_at: int = -1) -> list[tuple[float, float]]:
    """Build a 12-point series: 11 baseline + 1 current at end (or spike_at)."""
    points = []
    for i in range(12):
        ts = float(_now_ts - (12 - i) * 60)
        if i == 11 or (spike_at >= 0 and i >= spike_at):
            val = current
        else:
            # Small natural variation around baseline
            jitter = baseline * 0.1 * ((i % 3) - 1)
            val = baseline + jitter
        points.append((ts, val))
    return points


METRICS = {
    "checkout-service": [
        {
            "metric": "avg:trace.http.request.errors{service:checkout-service,env:prod}.as_rate()",
            "points": _metric_series(baseline=0.001, current=0.042),  # 0.1% → 4.2%
        },
        {
            "metric": "p95:trace.http.request.duration{service:checkout-service,env:prod}",
            "points": _metric_series(baseline=400, current=4800),  # 400ms → 4.8s
        },
        {
            "metric": "avg:system.cpu.user{service:checkout-service,env:prod}",
            "points": _metric_series(baseline=35, current=78),  # CPU also elevated
        },
        {
            "metric": "avg:system.mem.used{service:checkout-service,env:prod}",
            "points": _metric_series(baseline=4_200_000_000, current=4_350_000_000),  # stable
        },
    ],
    "api-gateway": [
        {
            "metric": "avg:trace.http.request.errors{service:api-gateway,env:prod}.as_rate()",
            "points": _metric_series(baseline=0.005, current=0.006),  # stable
        },
        {
            "metric": "p95:trace.http.request.duration{service:api-gateway,env:prod}",
            "points": _metric_series(baseline=250, current=280),  # stable
        },
        {
            "metric": "avg:system.cpu.user{service:api-gateway,env:prod}",
            "points": _metric_series(baseline=45, current=48),
        },
        {
            "metric": "avg:system.mem.used{service:api-gateway,env:prod}",
            "points": _metric_series(baseline=3_000_000_000, current=3_050_000_000),
        },
    ],
    "auth-service": [
        {
            "metric": "avg:trace.http.request.errors{service:auth-service,env:prod}.as_rate()",
            "points": _metric_series(baseline=0.002, current=0.002),
        },
        {
            "metric": "p95:trace.http.request.duration{service:auth-service,env:prod}",
            "points": _metric_series(baseline=150, current=148),
        },
        {
            "metric": "avg:system.cpu.user{service:auth-service,env:prod}",
            "points": _metric_series(baseline=25, current=26),
        },
        {
            "metric": "avg:system.mem.used{service:auth-service,env:prod}",
            "points": _metric_series(baseline=2_000_000_000, current=2_010_000_000),
        },
    ],
}


# Synthetic Datadog events: a recent deploy of checkout-service
EVENTS = [
    {
        "title": "Deploy checkout-service v2.34.1 to prod",
        "text": "Deployed commit a7b3c9d to prod. PR #4521: Optimize order_create query plan.",
        "tags": ["service:checkout-service", "env:prod", "source:github", "deploy"],
        "timestamp": _now_ts - 12 * 60,  # 12 min ago
        "source": "github",
    },
    {
        "title": "CI build success for api-gateway",
        "text": "Build #8923 passed on branch main",
        "tags": ["service:api-gateway", "source:ci"],
        "timestamp": _now_ts - 45 * 60,
        "source": "ci",
    },
]


# Pre-computed LLM verdict for the demo scenario. This avoids requiring an
# Anthropic API key to run the demo while keeping the output realistic.
LLM_VERDICT_RESPONSE = {
    "incidents": [
        {
            "service": "checkout-service",
            "is_real": True,
            "severity": "high",
            "summary": "Checkout-service order_create endpoint degrading: error rate up 42x and p95 latency up 12x within minutes of v2.34.1 deploy.",
            "probable_cause": "The v2.34.1 deploy 12 minutes ago changed the order_create query plan (PR #4521). The new plan is likely causing DB timeouts and exhausting the connection pool. Pattern is consistent with a missing or wrong index for the new query shape.",
            "next_actions": [
                "Rollback checkout-service to v2.34.0 immediately — error rate at 4.2% with active customer impact.",
                "Verify connection pool saturation on checkout-prod-3 and checkout-prod-7 hosts.",
                "After rollback, ask DB team to EXPLAIN the new query plan from PR #4521 before re-attempting deploy."
            ],
            "confidence": 0.92
        }
    ]
}
