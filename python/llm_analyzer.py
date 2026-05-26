"""Analizador LLM (Anthropic Claude).

Recibe los CandidateIncident del correlador y devuelve un diagnostico
estructurado: severidad final, resumen ejecutivo, causa probable,
acciones sugeridas. Disenado para que la salida sea facilmente
serializable a Slack/email.
"""
from __future__ import annotations

import json
import os

from anthropic import Anthropic

from correlator import CandidateIncident
from models import LLMVerdict  # noqa: F401  (re-export for backward compatibility)

SYSTEM_PROMPT = """You are an SRE incident triage assistant. You receive a set of
'candidate incidents' built from Datadog signals (log patterns, metric anomalies,
recent deploys) and you must decide:

1. Is this likely a real emerging incident, or noise?
2. If real, what is the most probable root cause given the signals?
3. What 1-3 concrete next actions should the on-call engineer take?

Be concise, no fluff. Severity scale:
- low: monitor only, no immediate action.
- medium: investigate within the hour, customer impact possible.
- high: investigate now, likely active customer impact.

Return STRICT JSON with this schema (no markdown, no prose outside JSON):
{
  "incidents": [
    {
      "service": "string",
      "is_real": true,
      "severity": "low|medium|high",
      "summary": "one sentence executive summary",
      "probable_cause": "1-2 sentences",
      "next_actions": ["action 1", "action 2"],
      "confidence": 0.0
    }
  ]
}
"""


class LLMAnalyzer:
    def __init__(self) -> None:
        self._client = Anthropic(api_key=os.environ["ANTHROPIC_API_KEY"])
        self._model = os.environ.get("LLM_MODEL", "claude-sonnet-4-5")

    def analyze(self, candidates: list[CandidateIncident]) -> list[LLMVerdict]:
        if not candidates:
            return []

        user_prompt = (
            "Analyze the following candidate incidents and return the JSON described in the system prompt.\n\n"
            + "\n\n---\n\n".join(c.to_prompt_block() for c in candidates)
        )

        resp = self._client.messages.create(
            model=self._model,
            max_tokens=2000,
            system=SYSTEM_PROMPT,
            messages=[{"role": "user", "content": user_prompt}],
        )
        raw = "".join(b.text for b in resp.content if getattr(b, "type", "") == "text").strip()
        if raw.startswith("```"):
            raw = raw.strip("`")
            if raw.lower().startswith("json"):
                raw = raw[4:].strip()
        try:
            parsed = json.loads(raw)
        except json.JSONDecodeError:
            return [
                LLMVerdict(
                    service=c.service,
                    is_real=False,
                    severity="low",
                    summary="LLM did not return parseable JSON; review manually.",
                    probable_cause="",
                    next_actions=["Check agent logs and the model response."],
                    confidence=0.0,
                )
                for c in candidates
            ]
        return [LLMVerdict.from_dict(item) for item in parsed.get("incidents", [])]
