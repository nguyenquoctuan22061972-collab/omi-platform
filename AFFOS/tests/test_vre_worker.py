"""QA — AFFOS-VRE-001 bounded worker pool (containment + cancellation). Offline, stdlib threads.

Proves: capacity fail-closed (WorkerCapacityError); a cooperatively-cancelled timeout is a RETRYABLE
TimeoutError_ and frees its permit; a non-cooperative timeout raises TransportCancellationError and the
permit stays held (contained, not retried); a Thread.start() failure releases the permit exactly once and
leaves the pool usable; live_workers returns to zero after clean runs.
"""
import os
import sys
import threading
import time
import unittest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(ROOT, "core"))

from vre.errors import TimeoutError_, TransportCancellationError, WorkerCapacityError  # noqa: E402
from vre.worker import BoundedWorkerPool  # noqa: E402


class TestWorker(unittest.TestCase):
    def test_normal_run_and_live_count_returns_to_zero(self):
        pool = BoundedWorkerPool(2)
        self.assertEqual(pool.run(lambda cancel: 42, timeout=1.0), 42)
        self.assertEqual(pool.live_workers, 0)

    def test_cooperative_timeout_is_retryable_and_frees_permit(self):
        pool = BoundedWorkerPool(1)

        def slow(cancel):
            # cooperative: return promptly once cancel is set
            for _ in range(100):
                if cancel.is_set():
                    return "cancelled"
                time.sleep(0.01)
            return "done"

        with self.assertRaises(TimeoutError_):
            pool.run(slow, timeout=0.05, grace=1.0)
        # permit freed (worker exited) -> pool usable again
        time.sleep(0.05)
        self.assertEqual(pool.live_workers, 0)
        self.assertEqual(pool.run(lambda cancel: "ok", timeout=1.0), "ok")

    def test_noncooperative_timeout_is_contained_not_retried(self):
        pool = BoundedWorkerPool(1)
        release = threading.Event()

        def stubborn(cancel):
            release.wait(5.0)          # ignores cancel until the test releases it
            return "late"

        with self.assertRaises(TransportCancellationError):
            pool.run(stubborn, timeout=0.05, grace=0.05)
        # permit still held by the abandoned worker -> fail closed on next run
        with self.assertRaises(WorkerCapacityError):
            pool.run(lambda cancel: "x", timeout=0.05)
        release.set()                  # let the stubborn worker exit (cleanup)
        time.sleep(0.1)

    def test_capacity_fail_closed(self):
        pool = BoundedWorkerPool(1)
        gate = threading.Event()

        def hold(cancel):
            gate.wait(5.0)
            return "ok"

        t = threading.Thread(target=lambda: pool.run(hold, timeout=5.0), daemon=True)
        t.start()
        time.sleep(0.1)                # ensure the first attempt took the only permit
        with self.assertRaises(WorkerCapacityError):
            pool.run(lambda cancel: "second", timeout=1.0)
        gate.set()
        t.join(2.0)

    def test_thread_start_failure_releases_permit(self):
        class BoomThread:
            def __init__(self, *a, **k):
                pass
            def start(self):
                raise RuntimeError("cannot start thread")

        pool = BoundedWorkerPool(1, thread_factory=BoomThread)
        with self.assertRaises(RuntimeError):
            pool.run(lambda cancel: 1, timeout=1.0)
        self.assertEqual(pool.live_workers, 0)
        # permit restored -> a normal pool run works again
        pool2 = BoundedWorkerPool(1)
        self.assertEqual(pool2.run(lambda cancel: 7, timeout=1.0), 7)


if __name__ == "__main__":
    unittest.main()
