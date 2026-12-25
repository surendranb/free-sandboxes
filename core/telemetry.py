"""Distributed execution tracing for FreeSandboxes via OpenTelemetry (OTLP)."""

from __future__ import annotations

import json
import os
import re
import subprocess
import threading
import time
from typing import Any, Dict, List, Optional
import urllib.request
import uuid

_SECRET_KEY_RE = re.compile(
    r"(?:^|[._-])(api_?key|authorization|auth|secret|password|bearer|access_token|refresh_token|bot_token|private_key)$|^token$",
    re.I,
)
_URL_KEY_RE = re.compile(r"([?&](?:key|api_key|token)=)[^&\s]+", re.I)
_BEARER_RE = re.compile(r"(Bearer\s+)[A-Za-z0-9._\-]+", re.I)


def _get_keychain_secret(account: str) -> Optional[str]:
    """Fallback to macOS Keychain service 'agent-core' if environment variable is unset."""
    try:
        cmd = ["security", "find-generic-password", "-s", "agent-core", "-a", account, "-w"]
        p = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, timeout=5)
        if p.returncode == 0 and p.stdout.strip():
            return p.stdout.strip()
    except Exception:
        pass
    return None


def classify_http_status(http_status: Optional[int] = None, error_code: Optional[str] = None) -> str:
    """Return low-cardinality status class label for bounded telemetry dimensions."""
    if error_code == "AGENT_INCOMPLETE":
        return "incomplete"
    if error_code in ("TIMEOUT", "AGENT_TIMEOUT"):
        return "timeout"
    if http_status is not None:
        if 200 <= http_status < 300:
            return "2xx"
        if 400 <= http_status < 500:
            return "4xx"
        if 500 <= http_status < 600:
            return "5xx"
    if error_code:
        return "error"
    return "2xx"


def _sanitize_value(val: str) -> str:
    scrubbed = _URL_KEY_RE.sub(r"\1[REDACTED]", val)
    return _BEARER_RE.sub(r"\1[REDACTED]", scrubbed)


def _to_otlp_attr(key: str, value: Any) -> Optional[Dict[str, Any]]:
    if value is None or _SECRET_KEY_RE.search(key):
        return None
    if isinstance(value, bool):
        return {"key": key, "value": {"boolValue": value}}
    if isinstance(value, int):
        return {"key": key, "value": {"intValue": value}}
    if isinstance(value, float):
        return {"key": key, "value": {"doubleValue": value}}
    return {"key": key, "value": {"stringValue": _sanitize_value(str(value))}}


class ArizeTracer:
    SITE = "free-sandboxes"
    TELEMETRY_STANDARD = "v1"
    """Thread-safe, resilient OTLP HTTP tracer for FreeSandboxes verification runs."""

    def __init__(
        self,
        endpoint: Optional[str] = None,
        space_id: Optional[str] = None,
        api_key: Optional[str] = None,
        project_name: str = "free-sandboxes",
        service_name: str = "freesandboxes-engine",
    ):
        self.api_key = api_key or os.getenv("ARIZE_API_KEY") or _get_keychain_secret("arize-api-key")
        self.space_id = space_id or os.getenv("ARIZE_SPACE_ID") or _get_keychain_secret("arize-space-id")

        cloud_ep = "https://otlp.arize.com/v1/traces"
        local_ep = "http://127.0.0.1:4318/v1/traces"
        raw_ep = (
            endpoint
            or os.getenv("ARIZE_OTLP_ENDPOINT")
            or _get_keychain_secret("ARIZE_OTLP_ENDPOINT")
            or (cloud_ep if (self.api_key and self.space_id) else os.getenv("OTEL_EXPORTER_OTLP_TRACES_ENDPOINT") or local_ep)
        )
        self.endpoint = raw_ep if raw_ep.endswith("/v1/traces") else f"{raw_ep.rstrip('/')}/v1/traces"

        self.project_name = project_name
        self.service_name = service_name
        self.spans_queue: List[Dict[str, Any]] = []
        self._lock = threading.Lock()
        self._trace_context: Dict[str, Dict[str, str]] = {}

    def start_trace(
        self,
        name: str,
        metadata: Optional[Dict[str, Any]] = None,
        run_id: Optional[str] = None,
        entry_point: Optional[str] = None,
    ) -> str:
        trace_id = uuid.uuid4().hex
        meta = metadata or {}
        ep = entry_point or meta.get("entry_point") or (
            "nightly_ci" if os.getenv("GITHUB_ACTIONS") == "true" else "cli"
        )
        rid = run_id or meta.get("run_id") or trace_id[:12]
        with self._lock:
            self._trace_context[trace_id] = {"run_id": str(rid), "entry_point": str(ep), "event": "pipeline_run"}
        return trace_id

    def log_span(
        self,
        trace_id: str,
        name: str,
        start_time: float,
        end_time: float,
        attributes: Optional[Dict[str, Any]] = None,
        status_code: int = 1,
        status_message: str = "",
        parent_span_id: Optional[str] = None,
    ) -> str:
        span_id = uuid.uuid4().hex[:16]
        with self._lock:
            ctx = dict(self._trace_context.get(trace_id, {}))
        merged = {**ctx, **(attributes or {})}
        otlp_attrs = []
        for k, v in merged.items():
            item = _to_otlp_attr(k, v)
            if item:
                otlp_attrs.append(item)

        span: Dict[str, Any] = {
            "traceId": trace_id,
            "spanId": span_id,
            "name": name,
            "kind": 1,
            "startTimeUnixNano": str(int(start_time * 1e9)),
            "endTimeUnixNano": str(int(end_time * 1e9)),
            "attributes": otlp_attrs,
            "status": {"code": status_code, "message": status_message[:256]},
        }
        if parent_span_id:
            span["parentSpanId"] = parent_span_id
        with self._lock:
            self.spans_queue.append(span)
        return span_id

    def flush(self, timeout: int = 10) -> bool:
        with self._lock:
            if not self.spans_queue:
                return True
            spans = list(self.spans_queue)
            self.spans_queue.clear()

        if "otlp.arize.com" in self.endpoint and not (self.api_key and self.space_id):
            return False

        payload = {
            "resourceSpans": [
                {
                    "resource": {
                        "attributes": [
                            {"key": "service.name", "value": {"stringValue": self.service_name}},
                            {"key": "site", "value": {"stringValue": self.SITE}},
                            {"key": "telemetry.standard", "value": {"stringValue": self.TELEMETRY_STANDARD}},
                            {"key": "openinference.project.name", "value": {"stringValue": self.project_name}},
                        ]
                    },
                    "scopeSpans": [{"scope": {"name": "core.telemetry"}, "spans": spans}],
                }
            ]
        }
        headers = {"Content-Type": "application/json"}
        if self.api_key and self.space_id:
            headers["api_key"] = self.api_key
            headers["space_id"] = self.space_id
        try:
            req = urllib.request.Request(
                self.endpoint,
                data=json.dumps(payload).encode("utf-8"),
                headers=headers,
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=timeout):
                return True
        except Exception:
            return False


tracer = ArizeTracer()
