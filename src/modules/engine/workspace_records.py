"""Session-scoped evidence for the existing SmartBot workspace readers."""
from copy import deepcopy
from dataclasses import dataclass
from datetime import datetime, timezone
from threading import RLock


@dataclass(frozen=True)
class RecordObservation:
    state: str
    rows: tuple
    observed_at: datetime | None = None

    @property
    def description(self):
        if self.state == "ready":
            age = (datetime.now(timezone.utc) - self.observed_at).total_seconds()
            suffix = " · stale" if age > 120 else ""
            return f"{len(self.rows)} records · {self.observed_at:%H:%M:%S} UTC{suffix}"
        if self.state == "loading":
            return "Refreshing public data… · prior observations are not current" if self.observed_at else "Refreshing public data…"
        if self.state == "unavailable":
            return "Provider unavailable · prior observations may be stale"
        return "Awaiting provider observation"


class WorkspaceRecords:
    def __init__(self):
        self._lock = RLock()
        self._values = {}

    def get(self, name):
        with self._lock:
            return deepcopy(self._values.get(name, RecordObservation("idle", ())))

    def loading(self, name):
        with self._lock:
            prior = self._values.get(name, RecordObservation("idle", ()))
            self._values[name] = RecordObservation("loading", prior.rows, prior.observed_at)

    def ready(self, name, rows):
        if not isinstance(rows, (list, tuple)) or any(not isinstance(row, dict) for row in rows):
            raise ValueError("Malformed provider records")
        if len(rows) > 200:
            raise ValueError("Unbounded provider response")
        with self._lock:
            self._values[name] = RecordObservation("ready", tuple(deepcopy(rows)), datetime.now(timezone.utc))

    def unavailable(self, name):
        with self._lock:
            prior = self._values.get(name, RecordObservation("idle", ()))
            self._values[name] = RecordObservation("unavailable", prior.rows, prior.observed_at)


def embedded_records(payload, limit=50):
    if not isinstance(payload, dict):
        raise ValueError("Malformed Horizon response")
    records = payload.get("_embedded", {}).get("records")
    if not isinstance(records, list) or len(records) > limit:
        raise ValueError("Missing or oversized Horizon records")
    if any(not isinstance(r, dict) for r in records):
        raise ValueError("Malformed Horizon record")
    return records
