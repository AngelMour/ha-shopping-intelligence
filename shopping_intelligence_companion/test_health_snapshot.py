"""Regression tests for the opt-in local health export and its HA reader."""
import importlib.util
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
import tempfile
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import patch
import server

spec = importlib.util.spec_from_file_location("companion_health_reader", Path(__file__).resolve().parents[1] / "custom_components/shopping_intelligence/companion_health.py")
reader = importlib.util.module_from_spec(spec)
spec.loader.exec_module(reader)


class SnapshotTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.path = Path(self.directory.name) / "health.json"
        self.now = datetime.now(timezone.utc)
        self.valid = dict(schema=1, observed_at=self.now.isoformat(), received_at=self.now.isoformat(),
                          mqtt_status="connected", report_status="accepted", outcome="complete",
                          discovered=243, accepted=0, unchanged=243, failed=0)

    def read(self, **overrides):
        self.path.write_text(json.dumps({**self.valid, **overrides}))
        return reader.read_health(self.path, self.now)

    def test_missing_and_malformed(self):
        self.assertEqual(reader.read_health(self.path, self.now)["status"], "unverified")
        for raw in ("invalid", "[]", "x"*4097):
            self.path.write_text(raw)
            self.assertEqual(reader.read_health(self.path, self.now)["status"], "snapshot_invalid")

    def test_freshness_and_transport(self):
        self.assertEqual(self.read()["status"], "healthy")
        self.assertEqual(self.read(mqtt_status="disconnected")["status"], "warning")
        for hours, expected in [(26,"healthy"), (27,"warning"), (48,"warning"), (49,"attention")]:
            self.assertEqual(self.read(received_at=(self.now-timedelta(hours=hours)).isoformat())["status"],expected)
        self.assertEqual(self.read(observed_at=(self.now-timedelta(seconds=181)).isoformat())["status"],"snapshot_stale")
        self.assertEqual(self.read(observed_at=(self.now+timedelta(seconds=61)).isoformat())["status"],"snapshot_stale")

    def test_invalid_counts_and_timestamps(self):
        for changes in (dict(accepted=True),dict(discovered=-1),dict(accepted=1),
                        dict(failed=1,unchanged=242),dict(received_at="2026-12-05"),
                        dict(received_at=(self.now+timedelta(seconds=1)).isoformat()),dict(schema=True),
                        dict(outcome="unknown"),dict(mqtt_status="unknown")):
            with self.subTest(changes=changes):
                self.assertEqual(self.read(**changes)["status"],"snapshot_invalid")
        self.assertEqual(self.read(outcome="partial",unchanged=242,failed=1)["status"],"attention")

    def test_unverified_and_revoked(self):
        blank=dict(received_at=None,outcome=None,discovered=None,accepted=None,unchanged=None,failed=None)
        for state in ("unverified","awaiting_report","pairing_required","storage_unavailable"):
            self.assertEqual(self.read(report_status=state,**blank)["status"],"unverified")
        self.assertEqual(self.read(report_status="pairing_required")["status"],"snapshot_invalid")

    def test_atomic_export_roundtrip(self):
        stop=threading.Event()
        snapshot={k:v for k,v in self.valid.items() if k!="observed_at"}
        def wait(_):
            stop.set()
            return True
        with patch.object(server,"health_snapshot",return_value=snapshot) as health, patch.object(stop,"wait",side_effect=wait):
            server.export_health(stop,self.path)
            health.assert_called_once_with(local_export=True)
        self.assertEqual(reader.read_health(self.path)["status"],"healthy")
        self.assertEqual(list(self.path.parent.iterdir()),[self.path])
        self.assertEqual(self.path.stat().st_mode & 0o777,0o644)

    def test_real_snapshot_projection(self):
        ready=threading.Event()
        ready.set()
        report={k:self.valid[k] for k in ("outcome","discovered","accepted","unchanged","failed")}
        report.update(sequence=99,sent_at=int(self.now.timestamp()))
        pairing=SimpleNamespace(status=lambda _:{"last_verified":1},latest_report=lambda _:{"received":self.now.timestamp(),"report":report})
        subscriber=SimpleNamespace(owner="private-owner",ready=ready,receiver=SimpleNamespace(bindings={"private-key":(object(),pairing)}))
        with patch.object(server,"MQTT_SUBSCRIBER",subscriber):
            projected=server.health_snapshot(local_export=True)
        self.assertEqual(projected["accepted"],0)
        self.assertEqual(projected["report_status"],"accepted")
        self.assertEqual(set(projected),set(self.valid)-{"observed_at"})
        self.assertNotIn("private",json.dumps(projected))
