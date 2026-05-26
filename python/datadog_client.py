"""Wrapper minimal del SDK oficial de Datadog.

Expone tres operaciones que el agente necesita en cada ciclo:
- search_logs: logs en una ventana temporal con una query Datadog
- query_metric: serie temporal de una metrica
- list_events: eventos (deploys, alertas de monitor, CI) en la ventana
"""
from __future__ import annotations

import os
from datetime import datetime, timedelta, timezone

from datadog_api_client import ApiClient, Configuration
from datadog_api_client.v1.api.events_api import EventsApi
from datadog_api_client.v1.api.metrics_api import MetricsApi
from datadog_api_client.v2.api.logs_api import LogsApi
from datadog_api_client.v2.model.logs_list_request import LogsListRequest
from datadog_api_client.v2.model.logs_list_request_page import LogsListRequestPage
from datadog_api_client.v2.model.logs_query_filter import LogsQueryFilter
from datadog_api_client.v2.model.logs_sort import LogsSort

from models import DDEvent, LogEntry, MetricPoint  # noqa: F401  (re-export)


class DatadogClient:
    def __init__(self) -> None:
        api_key = os.environ["DD_API_KEY"]
        app_key = os.environ["DD_APP_KEY"]
        site = os.environ.get("DD_SITE", "datadoghq.com")

        configuration = Configuration()
        configuration.api_key["apiKeyAuth"] = api_key
        configuration.api_key["appKeyAuth"] = app_key
        configuration.server_variables["site"] = site
        self._configuration = configuration

    def search_logs(self, query: str, lookback_minutes: int, limit: int = 200) -> list[LogEntry]:
        now = datetime.now(timezone.utc)
        frm = now - timedelta(minutes=lookback_minutes)
        body = LogsListRequest(
            filter=LogsQueryFilter(query=query, _from=frm.isoformat(), to=now.isoformat()),
            sort=LogsSort.TIMESTAMP_DESCENDING,
            page=LogsListRequestPage(limit=limit),
        )
        with ApiClient(self._configuration) as api_client:
            api = LogsApi(api_client)
            resp = api.list_logs(body=body)
        out: list[LogEntry] = []
        for item in resp.data or []:
            attrs = item.attributes or {}
            tags = attrs.tags if hasattr(attrs, "tags") else []
            service = self._tag_value(tags, "service") or attrs.service or "unknown"
            out.append(
                LogEntry(
                    timestamp=str(attrs.timestamp),
                    service=service,
                    status=str(attrs.status or "info"),
                    message=str(attrs.message or ""),
                    host=attrs.host if hasattr(attrs, "host") else None,
                )
            )
        return out

    def query_metric(self, query: str, lookback_minutes: int) -> MetricPoint:
        now = int(datetime.now(timezone.utc).timestamp())
        frm = now - lookback_minutes * 60
        with ApiClient(self._configuration) as api_client:
            api = MetricsApi(api_client)
            resp = api.query_metrics(_from=frm, to=now, query=query)
        series = resp.series or []
        points: list[tuple[float, float]] = []
        if series:
            for ts_ms, val in series[0].pointlist or []:
                if val is not None:
                    points.append((float(ts_ms) / 1000.0, float(val)))
        return MetricPoint(metric=query, points=points)

    def list_events(self, tags: list[str], lookback_minutes: int) -> list[DDEvent]:
        now = int(datetime.now(timezone.utc).timestamp())
        frm = now - lookback_minutes * 60
        with ApiClient(self._configuration) as api_client:
            api = EventsApi(api_client)
            resp = api.list_events(
                start=frm,
                end=now,
                tags=",".join(tags) if tags else None,
            )
        out: list[DDEvent] = []
        for ev in resp.events or []:
            out.append(
                DDEvent(
                    title=str(ev.title or ""),
                    text=str(ev.text or ""),
                    tags=list(ev.tags or []),
                    timestamp=int(ev.date_happened or 0),
                    source=str(ev.source) if hasattr(ev, "source") else None,
                )
            )
        return out

    @staticmethod
    def _tag_value(tags: list[str] | None, key: str) -> str | None:
        for t in tags or []:
            if t.startswith(f"{key}:"):
                return t.split(":", 1)[1]
        return None
