"""Unit tests for the thread-safe background RefreshManager."""

from __future__ import annotations

import threading
import unittest
from pathlib import Path

from conference_atlas.domain.models import BuildReport
from conference_atlas.web.refresh_manager import RefreshManager


class RefreshManagerTests(unittest.TestCase):
    def test_concurrent_trigger_returns_conflict_until_finished(self) -> None:
        gate = threading.Event()
        started_evt = threading.Event()

        def slow_builder(_db: Path, _seed: Path) -> BuildReport:
            started_evt.set()
            gate.wait(timeout=5.0)
            return BuildReport(
                counts={"CVPR": 10},
                question_count=0,
                duration_seconds=0.12,
                db_bytes=4096,
                updated_at="2026-12-08T00:00:00+00:00",
            )

        manager = RefreshManager(Path("/tmp/a.db"), Path("/tmp/seed"), builder=slow_builder)
        started, snap1 = manager.trigger()
        self.assertTrue(started)
        self.assertTrue(snap1.running)
        self.assertTrue(started_evt.wait(timeout=2.0))

        # Second concurrent trigger must be rejected
        started_again, snap2 = manager.trigger()
        self.assertFalse(started_again)
        self.assertTrue(snap2.running)

        gate.set()
        manager.wait(timeout=5.0)
        final = manager.snapshot()
        self.assertFalse(final.running)
        self.assertEqual(final.last_error, "")
        self.assertIn("Imported 10 papers", final.last_output)

    def test_builder_exception_recorded_in_snapshot(self) -> None:
        def failing_builder(_db: Path, _seed: Path) -> BuildReport:
            raise RuntimeError("Upstream 503")

        manager = RefreshManager(Path("/tmp/a.db"), Path("/tmp/seed"), builder=failing_builder)
        with self.assertLogs("conference_atlas.web.refresh_manager", level="ERROR"):
            started, _ = manager.trigger()
            self.assertTrue(started)
            manager.wait(timeout=5.0)
        snap = manager.snapshot()
        self.assertFalse(snap.running)
        self.assertIn("Upstream 503", snap.last_error)


if __name__ == "__main__":
    unittest.main()
