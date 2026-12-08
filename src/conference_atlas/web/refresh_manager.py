"""Thread-safe background refresh orchestration for Conference Atlas."""

from __future__ import annotations

import datetime as dt
import logging
import threading
from collections.abc import Callable
from pathlib import Path

from conference_atlas.domain.models import BuildReport, RefreshSnapshot
from conference_atlas.ingestion.pipeline import build_database

LOGGER = logging.getLogger(__name__)

BuilderFn = Callable[[Path, Path], BuildReport]


def _default_online_builder(db_path: Path, seed_dir: Path) -> BuildReport:
    return build_database(db_path, seed_dir, online=True)


class RefreshManager:
    """Serializes background online refresh jobs and exposes thread-safe status snapshots."""

    def __init__(
        self,
        db_path: Path,
        seed_dir: Path,
        *,
        builder: BuilderFn = _default_online_builder,
    ) -> None:
        self._db_path = db_path
        self._seed_dir = seed_dir
        self._builder = builder
        self._lock = threading.Lock()
        self._running = False
        self._started_at: str | None = None
        self._finished_at: str | None = None
        self._last_error = ""
        self._last_output = ""
        self._worker: threading.Thread | None = None

    def snapshot(self) -> RefreshSnapshot:
        """Return an immutable snapshot of the current refresh job state."""
        with self._lock:
            return RefreshSnapshot(
                running=self._running,
                started_at=self._started_at,
                finished_at=self._finished_at,
                last_error=self._last_error,
                last_output=self._last_output,
            )

    def trigger(self) -> tuple[bool, RefreshSnapshot]:
        """Start a background refresh if idle.

        Returns ``(started, snapshot)`` where ``started`` is False if a refresh is
        already running.
        """
        with self._lock:
            if self._running:
                return False, RefreshSnapshot(
                    running=True,
                    started_at=self._started_at,
                    finished_at=self._finished_at,
                    last_error=self._last_error,
                    last_output=self._last_output,
                )
            self._running = True
            self._started_at = dt.datetime.now(dt.UTC).isoformat()
            self._finished_at = None
            self._last_error = ""
            self._last_output = ""
            snap = RefreshSnapshot(
                running=True,
                started_at=self._started_at,
                finished_at=None,
                last_error="",
                last_output="",
            )
            worker = threading.Thread(target=self._run, name="atlas-refresh", daemon=True)
            self._worker = worker
            worker.start()
            return True, snap

    def wait(self, timeout: float | None = None) -> None:
        """Block until the active refresh thread completes (primarily for tests)."""
        with self._lock:
            worker = self._worker
        if worker is not None:
            worker.join(timeout=timeout)

    def _run(self) -> None:
        error_message = ""
        output_message = ""
        try:
            report = self._builder(self._db_path, self._seed_dir)
            summary = ", ".join(f"{k}: {v}" for k, v in report.counts.items())
            output_message = (
                f"Imported {report.total_papers} papers ({summary}) "
                f"and {report.question_count} questions in {report.duration_seconds:.2f}s"
            )
            LOGGER.info("Background refresh succeeded: %s", output_message)
        except Exception as exc:
            LOGGER.exception("Background refresh failed")
            error_message = str(exc) or exc.__class__.__name__
        finally:
            finished_at = dt.datetime.now(dt.UTC).isoformat()
            with self._lock:
                self._running = False
                self._finished_at = finished_at
                self._last_error = error_message
                self._last_output = output_message
