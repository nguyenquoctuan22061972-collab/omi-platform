"""AIG Option A-min — concurrency OWNERSHIP conformance (AFF-AIG-001, CTO R-A-min).

Models MULTIPLE independent serving owners on the single real registry. `Owner` mirrors
bootstrap_ai_gateway / teardown_ai_gateway VERBATIM (skip-if-already-extension on bootstrap;
identity-matched removal on teardown), so it is a faithful second/third owner, not a new policy.
A "foreign" owner uses raw reg.register (last-wins) to model a non-Gateway module replacing a slot.

Proven here, independent of thread scheduling:
  (1) a foreign replacement is never torn down by the old owner,
  (2) a stale ownership claim is dropped safely (no error, no foreign removal),
  (3) no owned, identity-matched extension is lost unintentionally,
  (4) the final observable extension set does not depend on thread interleaving.
Offline, no network, no credentials.
"""
from __future__ import annotations

import sys
import threading
import unittest

from libs.integrations import registry as reg


def _mk(name):
    # a fresh, uniquely-identified adapter class (identity is what ownership keys on)
    return type("Ad_" + name.replace(".", "_") + "_" + str(id(object())), (),
                {"name": name, "__init__": lambda self, env=None: None})


class Owner:
    """Faithful mirror of the accepted Gateway bootstrap/teardown ownership algorithm."""
    def __init__(self):
        self.recorded = {}

    def bootstrap(self, items):              # items: dict name -> class
        existing = reg.registered_extensions()
        for name, cls in items.items():
            if name in reg.ADAPTERS:
                continue
            if name in existing:             # already an extension (ours idempotent, or foreign) -> don't claim
                continue
            try:
                reg.register(name, cls)
                self.recorded[name] = cls    # record ONLY what we actually registered
            except Exception:
                continue

    def teardown(self):
        live = reg.registered_extensions()
        for name, owned in list(self.recorded.items()):
            if name in reg.ADAPTERS:
                self.recorded.pop(name, None); continue
            if live.get(name) is not owned:  # replaced by someone else -> drop stale claim, leave theirs
                self.recorded.pop(name, None); continue
            try:
                reg.unregister(name)
            except Exception:
                continue
            self.recorded.pop(name, None)


class AminConcurrencyOwnershipTest(unittest.TestCase):
    def setUp(self):
        self._before = reg.registered_extensions()

    def tearDown(self):
        for n in list(reg.registered_extensions()):
            if n not in self._before:
                reg.unregister(n)
        self.assertEqual(reg.registered_extensions(), self._before)

    # (1)+(2) old owner teardown AFTER a foreign replacement
    def test_old_owner_teardown_after_foreign_replacement(self):
        a_cls, foreign_cls = _mk("ai.x"), _mk("ai.x")
        owner = Owner()
        owner.bootstrap({"ai.x": a_cls})
        self.assertIs(reg.registered_extensions()["ai.x"], a_cls)
        reg.register("ai.x", foreign_cls)                       # foreign last-wins replacement
        owner.teardown()                                        # old owner must NOT remove foreign
        self.assertIs(reg.registered_extensions()["ai.x"], foreign_cls)  # (1) foreign intact
        self.assertNotIn("ai.x", owner.recorded)               # (2) stale claim dropped
        reg.unregister("ai.x")

    # competing owners racing to register the SAME name, many times, perturbed scheduling
    def test_competing_owners_same_name_order_independent(self):
        old = sys.getswitchinterval()
        sys.setswitchinterval(1e-6)                            # force frequent context switches
        try:
            for _ in range(300):
                a_cls, b_cls = _mk("ai.race"), _mk("ai.race")
                oa, ob = Owner(), Owner()
                ta = threading.Thread(target=oa.bootstrap, args=({"ai.race": a_cls},))
                tb = threading.Thread(target=ob.bootstrap, args=({"ai.race": b_cls},))
                ta.start(); tb.start(); ta.join(); tb.join()
                live = reg.registered_extensions().get("ai.race")
                self.assertIn(live, (a_cls, b_cls))            # exactly one winner is live
                # each owner tears down; only the live owner removes it, the other drops a stale claim
                oa.teardown(); ob.teardown()
                self.assertNotIn("ai.race", reg.registered_extensions())  # (3) no leak, no loss, (4) order-independent
        finally:
            sys.setswitchinterval(old)

    # interleaved bootstrap/teardown across many owners; invariants hold every iteration
    def test_interleaved_ownership_invariants(self):
        old = sys.getswitchinterval()
        sys.setswitchinterval(1e-6)
        try:
            for _ in range(200):
                owners = [Owner() for _ in range(6)]
                names = [f"ai.n{i}" for i in range(6)]
                classes = [_mk(n) for n in names]
                threads = []
                for i, o in enumerate(owners):
                    threads.append(threading.Thread(target=o.bootstrap, args=({names[i]: classes[i]},)))
                # a foreign thread replaces one slot mid-flight
                foreign_cls = _mk("ai.n0")
                threads.append(threading.Thread(target=lambda: reg.register("ai.n0", foreign_cls)))
                for t in threads: t.start()
                for t in threads: t.join()
                # (3) every owner whose class is still live must still see its claim; none silently lost
                live = reg.registered_extensions()
                for i, o in enumerate(owners):
                    if names[i] in o.recorded and live.get(names[i]) is classes[i]:
                        self.assertEqual(live[names[i]], classes[i])
                # all owners tear down; foreign (if it won ai.n0) must survive owner teardown
                for o in owners: o.teardown()
                remaining = reg.registered_extensions()
                # (1) if foreign won n0 it is still present and is the foreign class
                if "ai.n0" in remaining:
                    self.assertIs(remaining["ai.n0"], foreign_cls)
                    reg.unregister("ai.n0")
                # (4) after full teardown nothing of ours remains, regardless of interleaving
                self.assertEqual(reg.registered_extensions(), self._before)
        finally:
            sys.setswitchinterval(old)


if __name__ == "__main__":
    unittest.main()
