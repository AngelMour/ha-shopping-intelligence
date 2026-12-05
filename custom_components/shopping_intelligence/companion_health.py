"""Read only bounded, aggregate telemetry from the trusted local Companion share."""
import json
from datetime import datetime, timezone
from pathlib import Path

SNAPSHOT = Path("/share/shopping_intelligence/companion-health.json")
COUNTS = ("discovered", "accepted", "unchanged", "failed")
OUTCOMES = ("complete", "partial", "reconnect_required", "transient_error", "unsupported")
TRANSPORT = ("disabled", "configuration_error", "connected", "disconnected")
REPORT = ("unverified", "pairing_required", "storage_unavailable", "awaiting_report", "accepted")

def timestamp(value):
    if not isinstance(value, str) or len(value) > 64:
        raise ValueError("Invalid timestamp")
    dt = datetime.fromisoformat(value)
    if dt.tzinfo is None:
        raise ValueError("Missing timezone")
    return dt

def read_health(path=SNAPSHOT, now=None):
    now = now or datetime.now(timezone.utc)
    try:
        with Path(path).open("rb") as stream:
            raw = stream.read(4097)
        if len(raw) > 4096:
            raise ValueError("Snapshot too large")
        data = json.loads(raw)
        if not isinstance(data, dict) or type(data.get("schema")) is not int or data["schema"] != 1:
            raise ValueError("Unsupported schema")
        observed = timestamp(data["observed_at"])
        age = (now - observed).total_seconds()
        if not -60 <= age <= 180:
            return {"status": "snapshot_stale"}
        mqtt, report = data["mqtt_status"], data["report_status"]
        if mqtt not in TRANSPORT or report not in REPORT:
            raise ValueError("Invalid status")
        result = {"status": "unverified", "mqtt_status": mqtt, "report_status": report}
        if report != "accepted":
            if any(data.get(k) is not None for k in (*COUNTS, "received_at", "outcome")):
                raise ValueError("Unexpected report data")
            return result
        received = timestamp(data["received_at"])
        report_age = (now - received).total_seconds()
        if received > observed or report_age < -60:
            raise ValueError("Invalid report time")
        outcome = data["outcome"]
        if outcome not in OUTCOMES:
            raise ValueError("Invalid outcome")
        counts = {k: data[k] for k in COUNTS}
        if any(type(v) is not int or not 0 <= v <= 1000000 for v in counts.values()):
            raise ValueError("Invalid counts")
        total = counts["accepted"] + counts["unchanged"] + counts["failed"]
        if total > counts["discovered"] or (outcome == "complete" and (counts["failed"] or total != counts["discovered"])):
            raise ValueError("Inconsistent counts")
        result.update(counts, received_at=received.isoformat(), outcome=outcome)
        result["status"] = ("attention" if outcome != "complete" or report_age > 48*3600 else
                            "warning" if report_age > 26*3600 or mqtt != "connected" else "healthy")
        return result
    except FileNotFoundError:
        return {"status": "unverified"}
    except (OSError, ValueError, TypeError, KeyError, OverflowError, RecursionError):
        return {"status": "snapshot_invalid"}
