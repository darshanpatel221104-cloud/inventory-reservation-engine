"""Background worker that automatically releases expired reservations."""

from __future__ import annotations

import logging
import threading
from dataclasses import dataclass
from datetime import datetime
from typing import Callable

from .engine import InventoryReservationEngine
from .models import ExpiryRunResult

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class WorkerStats:
    """Observable metrics for the background expiry worker."""

    runs_count: int
    total_released_reservations: int
    total_released_units: int
    last_run_at: datetime | None
    last_error: str | None


class ExpiryWorker:
    """Daemon background worker that periodically releases stale reservations."""

    def __init__(
        self,
        engine: InventoryReservationEngine,
        interval_seconds: float = 5.0,
        on_released: Callable[[ExpiryRunResult], None] | None = None,
    ) -> None:
        if interval_seconds <= 0:
            raise ValueError("interval_seconds must be positive")
        self._engine = engine
        self._interval_seconds = interval_seconds
        self._on_released = on_released
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None
        self._stats_lock = threading.Lock()
        self._runs_count = 0
        self._total_released_reservations = 0
        self._total_released_units = 0
        self._last_run_at: datetime | None = None
        self._last_error: str | None = None

    @property
    def is_running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def stats(self) -> WorkerStats:
        with self._stats_lock:
            return WorkerStats(
                runs_count=self._runs_count,
                total_released_reservations=self._total_released_reservations,
                total_released_units=self._total_released_units,
                last_run_at=self._last_run_at,
                last_error=self._last_error,
            )

    def start(self) -> None:
        """Start the background expiry thread (idempotent)."""
        if self.is_running:
            return
        self._stop_event.clear()
        self._thread = threading.Thread(
            target=self._run_loop,
            name="inventory-expiry-worker",
            daemon=True,
        )
        self._thread.start()

    def stop(self, timeout: float = 5.0) -> None:
        """Signal the worker to stop and wait for it to exit."""
        self._stop_event.set()
        if self._thread is not None:
            self._thread.join(timeout=timeout)
            self._thread = None

    def run_once(self) -> ExpiryRunResult:
        """Execute a single expiry sweep synchronously."""
        result = self._engine.release_expired()
        with self._stats_lock:
            self._runs_count += 1
            self._total_released_reservations += result.released_count
            self._total_released_units += result.released_units
            self._last_run_at = result.checked_at
            self._last_error = None
        if result.released_count > 0 and self._on_released is not None:
            self._on_released(result)
        return result

    def _run_loop(self) -> None:
        while not self._stop_event.is_set():
            try:
                self.run_once()
            except Exception as exc:  # pragma: no cover - defensive logging
                logger.exception("ExpiryWorker sweep failed: %s", exc)
                with self._stats_lock:
                    self._last_error = str(exc)
            self._stop_event.wait(self._interval_seconds)
