"""Request IDs, structured logs and in-process runtime counters."""

import json
import logging
import re
import threading
import time
import uuid
from collections import Counter, deque
from typing import Any, Deque, Dict

from flask import Flask, g, request

from src.api_client import API_COUNTERS, openalex_list_blocked_seconds

_REQUEST_ID = re.compile(r"^[A-Za-z0-9_-]{8,64}$")
logger = logging.getLogger("retractguard.http")


class JsonFormatter(logging.Formatter):
    """One JSON object per line. Request bodies and document text are never logged."""

    def format(self, record: logging.LogRecord) -> str:
        entry: Dict[str, Any] = {
            "time": self.formatTime(record, "%Y-%m-%dT%H:%M:%S%z"), "level": record.levelname,
            "logger": record.name, "message": record.getMessage(), **getattr(record, "fields", {}),
        }
        if record.exc_info:
            entry["exception"] = self.formatException(record.exc_info)
        return json.dumps(entry, default=str)


def configure_logging(level: str = "INFO", as_json: bool = True) -> None:
    handler = logging.StreamHandler()
    handler.setFormatter(JsonFormatter() if as_json else logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    root = logging.getLogger()
    root.handlers[:] = [handler]
    root.setLevel(level)


class RuntimeStats:
    """Counters and recent latencies for this worker process."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.started = time.time()
        self.requests: Counter = Counter()
        self.events: Counter = Counter()
        self.latency: Dict[str, Deque[float]] = {}

    def record_request(self, endpoint: str, status: int, seconds: float) -> None:
        with self._lock:
            self.requests[f"{endpoint}.{status // 100}xx"] += 1
            self.latency.setdefault(endpoint, deque(maxlen=500)).append(seconds)

    def count(self, event: str) -> None:
        with self._lock:
            self.events[event] += 1

    def snapshot(self) -> Dict[str, Any]:
        with self._lock:
            latency = {}
            for endpoint, values in self.latency.items():
                ordered = sorted(values)
                latency[endpoint] = {
                    "samples": len(ordered),
                    "p50_ms": round(1000 * ordered[len(ordered) // 2], 1),
                    "p95_ms": round(1000 * ordered[min(len(ordered) - 1, int(0.95 * len(ordered)))], 1),
                }
            return {
                "scope": "this worker process", "uptime_seconds": round(time.time() - self.started),
                "requests": dict(self.requests), "events": dict(self.events), "latency": latency,
                "external_apis": dict(API_COUNTERS),
                "openalex_budget_resets_in_seconds": round(openalex_list_blocked_seconds()),
            }


STATS = RuntimeStats()


def install(app: Flask) -> None:
    @app.before_request
    def _begin() -> None:
        supplied = request.headers.get("X-Request-ID", "")
        g.request_id = supplied if _REQUEST_ID.match(supplied) else uuid.uuid4().hex[:16]
        g.started = time.perf_counter()

    @app.after_request
    def _finish(response):
        seconds = time.perf_counter() - g.get("started", time.perf_counter())
        endpoint = request.endpoint or "unmatched"
        STATS.record_request(endpoint, response.status_code, seconds)
        response.headers["X-Request-ID"] = g.get("request_id", "")
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers.setdefault("Cache-Control", "no-store")
        logger.info("%s %s", request.method, endpoint, extra={"fields": {
            "request_id": g.get("request_id"), "status": response.status_code, "duration_ms": round(1000 * seconds, 1)}})
        return response
