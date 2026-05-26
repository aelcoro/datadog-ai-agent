"""Envía los veredictos a Slack y/o Email."""
from __future__ import annotations

import os
import smtplib
from email.mime.text import MIMEText
from typing import Iterable

import requests

from models import LLMVerdict

SEVERITY_ORDER = {"low": 0, "medium": 1, "high": 2}


def _meets_threshold(severity: str, threshold: str) -> bool:
    return SEVERITY_ORDER.get(severity, 0) >= SEVERITY_ORDER.get(threshold, 1)


def _format_slack(v: LLMVerdict) -> dict:
    color = {"low": "#3AA3E3", "medium": "#F2C744", "high": "#E01E5A"}.get(v.severity, "#888")
    actions = "\n".join(f"• {a}" for a in v.next_actions) or "—"
    return {
        "attachments": [
            {
                "color": color,
                "title": f"[{v.severity.upper()}] {v.service} — possible incident",
                "text": v.summary,
                "fields": [
                    {"title": "Probable cause", "value": v.probable_cause or "—", "short": False},
                    {"title": "Next actions", "value": actions, "short": False},
                    {"title": "Confidence", "value": f"{v.confidence:.0%}", "short": True},
                ],
                "footer": "Datadog AI Agent (MVP)",
            }
        ]
    }


def _format_email_body(v: LLMVerdict) -> str:
    actions = "\n".join(f"  - {a}" for a in v.next_actions) or "  - (ninguna)"
    return (
        f"Service: {v.service}\n"
        f"Severity: {v.severity.upper()}\n"
        f"Confidence: {v.confidence:.0%}\n\n"
        f"Summary:\n  {v.summary}\n\n"
        f"Probable cause:\n  {v.probable_cause}\n\n"
        f"Next actions:\n{actions}\n"
    )


class Notifier:
    def __init__(self) -> None:
        self._slack_webhook = os.environ.get("SLACK_WEBHOOK_URL", "").strip()
        self._smtp_host = os.environ.get("SMTP_HOST", "").strip()
        self._smtp_port = int(os.environ.get("SMTP_PORT", "587"))
        self._smtp_user = os.environ.get("SMTP_USER", "").strip()
        self._smtp_pass = os.environ.get("SMTP_PASS", "")
        self._email_to = os.environ.get("ALERT_EMAIL_TO", "").strip()
        self._threshold = os.environ.get("SEVERITY_THRESHOLD", "medium").lower()
        self._dry_run = os.environ.get("DRY_RUN", "false").lower() == "true"

    def notify(self, verdicts: Iterable[LLMVerdict]) -> list[LLMVerdict]:
        delivered: list[LLMVerdict] = []
        for v in verdicts:
            if not v.is_real:
                continue
            if not _meets_threshold(v.severity, self._threshold):
                continue
            if self._dry_run:
                print(f"[DRY_RUN] Would notify {v.service} ({v.severity}): {v.summary}")
                delivered.append(v)
                continue
            self._send_slack(v)
            self._send_email(v)
            delivered.append(v)
        return delivered

    def _send_slack(self, v: LLMVerdict) -> None:
        if not self._slack_webhook:
            return
        try:
            r = requests.post(self._slack_webhook, json=_format_slack(v), timeout=10)
            r.raise_for_status()
        except Exception as e:  # noqa: BLE001
            print(f"[notifier] Slack falló: {e}")

    def _send_email(self, v: LLMVerdict) -> None:
        if not (self._smtp_host and self._smtp_user and self._email_to):
            return
        msg = MIMEText(_format_email_body(v))
        msg["Subject"] = f"[{v.severity.upper()}] {v.service} — posible incidencia"
        msg["From"] = self._smtp_user
        msg["To"] = self._email_to
        try:
            with smtplib.SMTP(self._smtp_host, self._smtp_port, timeout=10) as s:
                s.starttls()
                s.login(self._smtp_user, self._smtp_pass)
                s.sendmail(self._smtp_user, [self._email_to], msg.as_string())
        except Exception as e:  # noqa: BLE001
            print(f"[notifier] Email falló: {e}")
