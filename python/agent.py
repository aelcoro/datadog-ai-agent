"""Punto de entrada del agente.

Uso:
    python agent.py --once          # un ciclo y sale (requiere credenciales reales)
    python agent.py --loop          # bucle indefinido cada POLL_INTERVAL_SECONDS
    python agent.py --demo          # ejecuta con fixtures sintéticas, sin credenciales

Variables de entorno: ver .env.example
"""
from __future__ import annotations

import argparse
import logging
import os
import sys
import time
from pathlib import Path

import yaml
from dotenv import load_dotenv

from correlator import Correlator

logging.basicConfig(
    level=os.environ.get("LOG_LEVEL", "INFO"),
    format="%(asctime)s %(levelname)s %(name)s — %(message)s",
)
log = logging.getLogger("dd-ai-agent")


def load_config() -> dict:
    config_path = Path(os.environ.get("CONFIG_PATH", "../config/services.yaml"))
    if not config_path.is_absolute():
        config_path = (Path(__file__).parent / config_path).resolve()
    with open(config_path, "r", encoding="utf-8") as f:
        return yaml.safe_load(f)


def expand_metrics(metric_templates: list[str], svc: dict) -> list[str]:
    return [
        m.replace("$SERVICE", svc["name"]).replace("$ENV", svc.get("env", "prod"))
        for m in metric_templates
    ]


def run_once(dd, correlator, llm, notifier, config: dict, lookback: int) -> int:
    log.info("Ciclo iniciado (lookback=%dmin)", lookback)

    all_logs = []
    for svc in config["services"]:
        try:
            logs = dd.search_logs(svc["log_query"], lookback)
            log.info("  · %s: %d logs", svc["name"], len(logs))
            all_logs.extend(logs)
        except Exception as e:
            log.warning("  · %s: error logs: %s", svc["name"], e)

    metrics: dict[str, list] = {}
    for svc in config["services"]:
        metrics[svc["name"]] = []
        for q in expand_metrics(config.get("metrics", []), svc):
            try:
                metrics[svc["name"]].append(dd.query_metric(q, lookback))
            except Exception as e:
                log.warning("  · métrica %s: %s", q, e)

    events = []
    try:
        events = dd.list_events(config.get("event_tags", []), lookback)
        log.info("  · %d eventos en la ventana", len(events))
    except Exception as e:
        log.warning("  · eventos: %s", e)

    candidates = correlator.correlate(all_logs, metrics, events)
    log.info("Correlator: %d candidate incidents", len(candidates))
    if not candidates:
        log.info("No anomalies detected this cycle.")
        return 0

    for c in candidates:
        log.info("  · Candidate: %s [hint=%s] %d reason(s)",
                 c.service, c.severity_hint, len(c.reasons))

    verdicts = llm.analyze(candidates)
    for v in verdicts:
        log.info("  -> %s [%s] real=%s conf=%.0f%% %s",
                 v.service, v.severity, v.is_real, v.confidence * 100, v.summary)

    delivered = notifier.notify(verdicts)
    log.info("Notificados: %d", len(delivered))
    return len(delivered)


def build_real_clients():
    from datadog_client import DatadogClient
    from llm_analyzer import LLMAnalyzer
    from notifier import Notifier
    return DatadogClient(), LLMAnalyzer(), Notifier()


def build_demo_clients():
    from demo_mode import DemoDatadogClient, DemoLLMAnalyzer, DemoNotifier
    return DemoDatadogClient(), DemoLLMAnalyzer(), DemoNotifier()


def main() -> int:
    load_dotenv()
    parser = argparse.ArgumentParser()
    g = parser.add_mutually_exclusive_group(required=True)
    g.add_argument("--once", action="store_true", help="Ejecuta un solo ciclo y sale")
    g.add_argument("--loop", action="store_true", help="Bucle indefinido")
    g.add_argument("--demo", action="store_true",
                   help="Ejecuta con fixtures sinteticas (no requiere credenciales)")
    args = parser.parse_args()

    config = load_config()
    lookback = int(os.environ.get("LOOKBACK_MINUTES", "15"))
    interval = int(os.environ.get("POLL_INTERVAL_SECONDS", "300"))

    if args.demo:
        log.info("=" * 70)
        log.info("DEMO MODE - using synthetic fixtures, no external API calls")
        log.info("Scenario: checkout-service degrading after v2.34.1 deploy")
        log.info("=" * 70)
        dd, llm, notifier = build_demo_clients()
    else:
        dd, llm, notifier = build_real_clients()

    correlator = Correlator(config["services"])

    if args.once or args.demo:
        run_once(dd, correlator, llm, notifier, config, lookback)
        return 0

    log.info("Modo loop, intervalo=%ds", interval)
    while True:
        try:
            run_once(dd, correlator, llm, notifier, config, lookback)
        except Exception as e:
            log.exception("Error en ciclo: %s", e)
        time.sleep(interval)


if __name__ == "__main__":
    sys.exit(main())
