"""AFFOS-VRE-001 — Bounded worker containment + cancellation. VRE-local (D-1); stdlib threads only.

PYTHON THREAD-TERMINATION LIMITATION (documented, by design):
  CPython cannot forcibly kill a thread. Cancellation is COOPERATIVE: the worker is handed a
  `threading.Event` and MUST return promptly when it is set. A well-behaved transport is cancelled and
  its permit released as soon as it returns. A NON-cooperative transport cannot be killed; we do not
  pretend otherwise — we CONTAIN it:

  * every attempt runs under a BoundedSemaphore of `max_workers` permits;
  * a permit is released ONLY when the worker thread actually exits (its `finally`), so an abandoned,
    still-running worker keeps holding its permit — capacity never over-reports availability;
  * when no permit is free we FAIL CLOSED (WorkerCapacityError) instead of spawning another thread, so
    abandoned workers can never accumulate without bound;
  * a timed-out-but-cancelled attempt (worker exited) raises a RETRYABLE TimeoutError_; a timed-out-and-
    still-running attempt raises a NON-retryable TransportCancellationError, so a retry never overlaps a
    running request.

Clean-room re-implementation of the accepted Kalodata worker (not importable on this base branch).
"""
from __future__ import annotations

import threading
from typing import Callable

from .errors import TimeoutError_, TransportCancellationError, WorkerCapacityError


class BoundedWorkerPool:
    """A fixed-capacity pool that runs one cancellable attempt at a time per permit."""

    def __init__(self, max_workers: int = 2,
                 thread_factory: Callable[..., "threading.Thread"] = threading.Thread):
        if not isinstance(max_workers, int) or isinstance(max_workers, bool) or max_workers < 1:
            raise ValueError(f"max_workers must be an int >= 1, got {max_workers!r}")
        self.max_workers = max_workers
        self._sem = threading.BoundedSemaphore(max_workers)
        self._lock = threading.Lock()
        self._live = 0
        self._thread_factory = thread_factory

    @property
    def live_workers(self) -> int:
        with self._lock:
            return self._live

    def run(self, invoke: Callable[["threading.Event"], object], *, timeout: float,
            grace: float = 2.0) -> object:
        """Run `invoke(cancel_event)` under one permit with a real timeout + cooperative cancellation.

        Fails closed with WorkerCapacityError if no permit is free (never spawns past the cap).
        """
        if not self._sem.acquire(blocking=False):
            raise WorkerCapacityError(
                f"worker pool exhausted ({self.max_workers} permits in use) — failing closed")
        with self._lock:
            self._live += 1

        cancel = threading.Event()
        box: dict = {}
        err: dict = {}

        def _runner() -> None:
            try:
                box["v"] = invoke(cancel)
            except BaseException as e:  # noqa: BLE001
                err["e"] = e
            finally:
                # Permit + live-count released ONLY when the thread actually exits.
                with self._lock:
                    self._live -= 1
                self._sem.release()

        started = False
        try:
            t = self._thread_factory(target=_runner, daemon=True)
            t.start()
            started = True
        except BaseException:
            # start() failed: release the permit + restore live-count exactly once (never double release).
            if not started:
                with self._lock:
                    self._live -= 1
                self._sem.release()
            raise

        t.join(timeout)
        if t.is_alive():
            cancel.set()                     # ask the worker to wind down cooperatively
            t.join(grace)
            if t.is_alive():
                # Still running: cannot confirm cancellation. Non-retryable (no overlapping retry).
                raise TransportCancellationError(
                    f"attempt exceeded {timeout}s and did not cancel within {grace}s grace — "
                    f"contained (permit held until it exits), not retried")
            # Cancelled cleanly (worker exited) -> retryable timeout.
            raise TimeoutError_(f"attempt exceeded {timeout}s timeout (cancelled cleanly)")

        if "e" in err:
            raise err["e"]
        return box.get("v")
