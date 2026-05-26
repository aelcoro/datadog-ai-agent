# Datadog AI Incident Triage Agent — MVP

A small AI agent that pulls signals from Datadog (logs, metrics, events),
correlates them, and asks Claude (Anthropic) to triage whether they look
like an emerging incident before they escalate. Verdicts are routed to
Slack and/or email when severity crosses a threshold.

**Status:** working MVP. Built as a personal prototype to explore the
"Triage Agent" pattern referenced in agentic-ops frameworks I have been
studying. Not production-grade — see [Honest limitations](#honest-limitations).

---

## TL;DR

```bash
# Run the full pipeline end-to-end with synthetic data, no credentials needed:
cd python
pip install -r requirements-demo.txt
python agent.py --demo
```

You will see the agent ingest synthetic logs/metrics/events, correlate
them, get a verdict from a pre-computed LLM response, and print the
Slack notification it would have sent.

---

## Why this exists

Datadog monitors fire on thresholds you already know to watch. This agent
tries to catch the "in-between" cases:

- **Bursts of new error patterns** that don't have a monitor yet.
- **Deploy + mild degradation** that individually wouldn't trigger
  anything but together suggest a regression.
- **Multi-signal correlation** that a human would eventually spot, but
  later than ideal.

The goal isn't to replace Datadog monitors — it's to be the first
attentive set of eyes when something starts to wobble.

---

## Architecture

```
┌─────────────────────────────┐
│       Datadog API           │
│  logs · metrics · events    │
└──────────┬──────────────────┘
           │  pull every N min
           ▼
┌─────────────────────────────┐
│  Datadog client (or Demo)   │   Synthetic fixtures in demo mode
└──────────┬──────────────────┘
           ▼
┌─────────────────────────────┐
│         Correlator          │   Groups signals per service + time window.
│                             │   Detects:
│                             │   · log bursts (template normalisation)
│                             │   · metric anomalies (z-score)
│                             │   · deploy event within lookback
└──────────┬──────────────────┘
           ▼
┌─────────────────────────────┐
│    LLM analyzer (Claude)    │   Sees only correlated candidates, not
│                             │   raw signal noise. Returns structured
│                             │   verdict (severity, summary, cause,
│                             │   next actions, confidence).
└──────────┬──────────────────┘
           ▼
┌─────────────────────────────┐
│         Notifier            │   If severity ≥ threshold AND is_real:
│                             │   · Slack webhook
│                             │   · Email SMTP
└─────────────────────────────┘
```

Key design choices:

1. **Correlator filters first, LLM analyses second.** The LLM only sees
   pre-filtered "candidate incidents", which keeps token cost predictable
   and avoids asking the model to do statistics it's bad at.

2. **Log template normalisation.** Request IDs, UUIDs, and numbers get
   replaced with placeholders so 50 occurrences of the same error with
   different request IDs collapse into one pattern.

3. **Structured LLM output.** The system prompt enforces strict JSON. A
   fallback path handles JSON parse errors by returning conservative
   "low / not real" verdicts rather than crashing.

4. **Demo mode.** The same code runs against synthetic fixtures with a
   pre-computed LLM response. Lets anyone evaluate the agent end-to-end
   in seconds, with no credentials.

---

## Running it

### Demo mode (recommended first run, no credentials)

```bash
cd python
pip install -r requirements-demo.txt
python agent.py --demo
```

**What you'll see:**
- The agent ingests 10 synthetic logs across 3 services
- Correlator flags 2 candidates (checkout-service with high severity hint,
  api-gateway with medium)
- The LLM (pre-computed in demo mode) confirms checkout-service is real,
  attributes it to a recent deploy, suggests 3 concrete next actions
- A formatted "Slack notification" prints to console showing exactly what
  would be sent to `#ops-alerts`

### Smoke test

```bash
cd python
python tests/test_demo_smoke.py
```

Validates the full pipeline: ingestion → correlation → LLM → notification.
No external dependencies needed.

### Real mode (requires credentials)

```bash
cd python
pip install -r requirements.txt
cp ../.env.example ../.env
# Fill in DD_API_KEY, DD_APP_KEY, ANTHROPIC_API_KEY, SLACK_WEBHOOK_URL, etc.
python agent.py --once   # single cycle
python agent.py --loop   # run continuously
```

---

## Project structure

```
datadog-ai-agent/
├── README.md
├── .env.example
├── config/
│   └── services.yaml          # services to watch + baselines
└── python/
    ├── requirements.txt        # full deps (production mode)
    ├── requirements-demo.txt   # minimal deps (demo mode only)
    ├── agent.py                # entry point: --once / --loop / --demo
    ├── models.py               # pure data models (LogEntry, MetricPoint, ...)
    ├── datadog_client.py       # real Datadog API wrapper
    ├── correlator.py           # heuristic signal correlation
    ├── llm_analyzer.py         # Anthropic Claude integration
    ├── notifier.py             # Slack + SMTP delivery
    ├── demo_mode.py            # synthetic-fixture replacements
    ├── fixtures/
    │   └── synthetic_data.py   # demo scenario data
    └── tests/
        └── test_demo_smoke.py  # end-to-end smoke test
```

---

## The demo scenario

The synthetic fixtures simulate a realistic incident:

| Signal | What the agent sees |
|---|---|
| **Logs** | 6 "DB timeout on order_create" errors in checkout-service over 6 minutes, each with a different request ID. 2 connection pool warnings. |
| **Metrics** | checkout-service error rate jumps from 0.1% baseline to 4.2% (z-score >> 2.5). p95 latency jumps from 400ms to 4.8s. CPU also elevated. |
| **Events** | Deploy of checkout-service v2.34.1 to prod 12 minutes ago. PR #4521 "Optimize order_create query plan". |
| **Other services** | api-gateway shows minor noise (no clear pattern). auth-service is quiet. |

The correlator should:
- Normalise the 6 different-request-ID errors into one template burst
- Flag the metric z-score anomaly
- Match the deploy event to the service
- Score checkout-service as high-severity candidate

The LLM should:
- Confirm checkout-service is a real incident (high severity, high confidence)
- Attribute root cause to the recent deploy (it has the deploy context)
- Suggest concrete next actions (rollback being action #1)

---

## Honest limitations

This is a personal MVP. It is **not** production-ready as-is:

- **No persistence.** The agent doesn't remember past incidents, so it
  could re-notify the same issue every cycle. Adding SQLite/Postgres
  storage is item #1 in the roadmap.
- **No feedback loop.** If the agent's verdict is wrong (false positive
  or missed real incident), nothing learns from that today.
- **Single LLM call per cycle.** No retries on transient failures, no
  prompt caching, no model routing for cost optimisation.
- **Datadog-only.** Production triage usually needs PagerDuty,
  Opsgenie, AWS CloudWatch context, and so on.
- **No eval suite.** The prompt is hand-tuned but I haven't built a
  regression test set of incident scenarios.
- **No guardrails on cost.** A misconfigured loop could rack up
  Anthropic spend. In production this would need per-cycle and per-day
  budget caps.

If this were going to production, the next phase would be: persistence,
cost gates, eval scenarios, multi-signal sources, and prompt versioning.

---

## Why I built it

Two reasons:

1. **To feel the friction.** I can't lead a team building agentic ops
   tooling at scale if I haven't hit the walls myself: MCP auth, prompt
   determinism, LLM JSON parsing failures, cost behaviour, structured
   output reliability. Building this surfaced all of them.

2. **To validate the pattern.** The "correlator filters, LLM analyses"
   shape is what I'd recommend at scale. Building the small version
   confirmed the boundaries: the correlator is the cheap-and-strict
   layer; the LLM is the expensive-but-flexible layer. Get the
   correlator wrong and you either drown the LLM in noise or starve it
   of context.

---

## Roadmap (rough order)

1. **Persistence + deduplication.** SQLite table of recent verdicts;
   skip notifications for incidents the agent has already flagged
   within a window.
2. **Feedback loop.** Slack reaction (✅ / ❌) writes back to the
   verdict store; periodic recalibration of severity thresholds.
3. **Multi-signal sources.** PagerDuty, AWS CloudWatch, GitHub deploy
   webhooks.
4. **Prompt versioning + eval suite.** Captured scenarios run on every
   prompt change; regression rate gates merge.
5. **Cost guardrails.** Per-cycle budget cap, per-day cap, automatic
   pause on anomaly.

---

## Cost (back of envelope, real mode)

- Datadog API: covered by existing plan (mind rate limits).
- Anthropic Claude Sonnet 4.5: ~$3/M input, ~$15/M output tokens. With a
  15-minute lookback and ~10K tokens per cycle, this is **~$0.10–0.30/hour**
  of continuous operation, i.e. ~$70–200/month.
- Hosting: any cron-friendly runtime — Cloud Run, Fargate, k8s CronJob.
