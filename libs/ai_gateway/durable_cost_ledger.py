"""SQLite-backed durable Cost Gate ledger for AIG-P5.

This module is offline-capable and does not create network transports. SQLite
transactions serialize budget reservations across threads and processes when the
ledger file is on a local filesystem with SQLite locking semantics.
"""
from __future__ import annotations

import json
import math
import os
import sqlite3
import threading
import uuid
from contextlib import contextmanager
from typing import Mapping, Optional, Tuple

from .errors import BudgetError, ConfigError, ProviderDisabledError


def _amount(value, name: str, *, positive: bool = False) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise ConfigError(f"{name} must be a finite USD amount")
    if value < 0 or (positive and value == 0):
        raise ConfigError(f"{name} must be {'positive' if positive else 'non-negative'}")
    return float(value)


class DurableCostLedger:
    """Persistent, fail-closed USD ledger with cross-process atomic reservations."""

    def __init__(self, path: str, *, total_budget_usd: float,
                 per_request_max_usd: float,
                 provider_budgets_usd: Optional[Mapping[str, float]] = None,
                 price_book: Optional[Mapping[Tuple[str, str], object]] = None,
                 enabled: bool = True, timeout_seconds: float = 10.0):
        if not path or path == ':memory:':
            raise ConfigError("durable ledger requires a filesystem database path")
        self.path = os.path.abspath(path)
        self.total_budget_usd = _amount(total_budget_usd, "total_budget_usd")
        self.per_request_max_usd = _amount(per_request_max_usd, "per_request_max_usd", positive=True)
        self.provider_budgets_usd = {str(k): _amount(v, f"provider budget {k}")
                                     for k, v in (provider_budgets_usd or {}).items()}
        self.timeout_seconds = _amount(timeout_seconds, "timeout_seconds", positive=True)
        self._local = threading.local()
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        self._init_db(bool(enabled), price_book or {})

    def _connect(self):
        conn = sqlite3.connect(self.path, timeout=self.timeout_seconds, isolation_level=None)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA busy_timeout = %d" % int(self.timeout_seconds * 1000))
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute("PRAGMA synchronous = FULL")
        return conn

    @contextmanager
    def _tx(self):
        conn = self._connect()
        try:
            conn.execute("BEGIN IMMEDIATE")
            yield conn
            conn.execute("COMMIT")
        except Exception:
            try: conn.execute("ROLLBACK")
            except sqlite3.Error: pass
            raise
        finally:
            conn.close()

    def _init_db(self, enabled, price_book):
        # journal_mode is a database-level setting and must be set outside a transaction.
        bootstrap = self._connect()
        try:
            bootstrap.execute("PRAGMA journal_mode = WAL")
        finally:
            bootstrap.close()
        with self._tx() as db:
            statements = (
                "CREATE TABLE IF NOT EXISTS ledger_meta (key TEXT PRIMARY KEY, value TEXT NOT NULL)",
                "CREATE TABLE IF NOT EXISTS provider_caps (provider TEXT PRIMARY KEY, cap_usd REAL NOT NULL)",
                "CREATE TABLE IF NOT EXISTS model_prices (provider TEXT NOT NULL, model TEXT NOT NULL, input_usd_per_million REAL NOT NULL, output_usd_per_million REAL NOT NULL, PRIMARY KEY(provider, model))",
                "CREATE TABLE IF NOT EXISTS reservations (token TEXT PRIMARY KEY, provider TEXT NOT NULL, model TEXT NOT NULL, reserved_usd REAL NOT NULL, state TEXT NOT NULL, actual_usd REAL, created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, settled_at TEXT)",
                "CREATE TABLE IF NOT EXISTS ledger_audit (seq INTEGER PRIMARY KEY AUTOINCREMENT, event TEXT NOT NULL, token TEXT, provider TEXT, model TEXT, amount_usd REAL, details_json TEXT NOT NULL, created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)",
                "CREATE INDEX IF NOT EXISTS idx_reservations_state_provider ON reservations(state, provider)",
                "CREATE TRIGGER IF NOT EXISTS ledger_audit_no_update BEFORE UPDATE ON ledger_audit BEGIN SELECT RAISE(ABORT, 'ledger audit is append-only'); END",
                "CREATE TRIGGER IF NOT EXISTS ledger_audit_no_delete BEFORE DELETE ON ledger_audit BEGIN SELECT RAISE(ABORT, 'ledger audit is append-only'); END",
            )
            for statement in statements:
                db.execute(statement)
            defaults = {"total_budget_usd": self.total_budget_usd,
                        "per_request_max_usd": self.per_request_max_usd,
                        "enabled": bool(enabled)}
            for key, value in defaults.items():
                db.execute("INSERT OR IGNORE INTO ledger_meta(key,value) VALUES(?,?)",
                           (key, json.dumps(value)))
            for provider, cap in self.provider_budgets_usd.items():
                db.execute("INSERT OR IGNORE INTO provider_caps(provider,cap_usd) VALUES(?,?)",
                           (provider, cap))
            for (provider, model), price in price_book.items():
                inp = _amount(price.input_usd_per_million, "input price")
                out = _amount(price.output_usd_per_million, "output price")
                if inp == 0 and out == 0:
                    raise ConfigError("model price cannot be all-zero")
                db.execute("INSERT OR IGNORE INTO model_prices VALUES(?,?,?,?)",
                           (provider, model, inp, out))

    def _meta(self, db, key):
        row = db.execute("SELECT value FROM ledger_meta WHERE key=?", (key,)).fetchone()
        return json.loads(row[0])

    def _totals(self, db, provider=None):
        args = []
        where = "state IN ('reserved','committed')"
        if provider is not None:
            where += " AND provider=?"; args.append(provider)
        row = db.execute(
            f"SELECT COALESCE(SUM(CASE WHEN state='reserved' THEN reserved_usd ELSE actual_usd END),0) "
            f"FROM reservations WHERE {where}", args).fetchone()
        return float(row[0])

    def reserve(self, provider: str, model: str, *, input_tokens: int,
                max_output_tokens: int, metadata: Optional[dict] = None) -> str:
        for name, value in (("input_tokens", input_tokens), ("max_output_tokens", max_output_tokens)):
            if isinstance(value, bool) or not isinstance(value, int) or value < 0:
                raise ConfigError(f"{name} must be a non-negative integer")
        with self._tx() as db:
            price = db.execute("SELECT * FROM model_prices WHERE provider=? AND model=?",
                               (provider, model)).fetchone()
            if price is None:
                raise ConfigError(f"no approved price for {provider}/{model}; request refused")
            estimate = (input_tokens * price["input_usd_per_million"] +
                        max_output_tokens * price["output_usd_per_million"]) / 1_000_000
            if estimate <= 0:
                raise ConfigError("computed reservation must be positive")
            if estimate > self._meta(db, "per_request_max_usd") + 1e-12:
                raise BudgetError("request estimate exceeds per-request maximum")
            if not self._meta(db, "enabled"):
                raise ProviderDisabledError("AI Gateway kill switch is disabled")
            if self._totals(db) + estimate > self._meta(db, "total_budget_usd") + 1e-12:
                raise BudgetError("total AI budget would be exceeded")
            cap = db.execute("SELECT cap_usd FROM provider_caps WHERE provider=?", (provider,)).fetchone()
            if cap and self._totals(db, provider) + estimate > cap[0] + 1e-12:
                raise BudgetError(f"provider budget would be exceeded: {provider}")
            token = "cgr_" + uuid.uuid4().hex
            db.execute("INSERT INTO reservations(token,provider,model,reserved_usd,state) VALUES(?,?,?,?,?)",
                       (token, provider, model, estimate, "reserved"))
            md = metadata or {}
            self._audit(db, "reserved", token, provider, model, estimate,
                        {k: md.get(k) for k in ("agent_id", "workflow_id", "run_id")})
            return token

    def reconcile(self, token: str, *, actual_usd=None, outcome="success", usage=None):
        if outcome not in {"success", "not_sent", "uncertain"}:
            raise ConfigError("outcome must be success, not_sent, or uncertain")
        invalid_reason = None
        try:
            actual = None if actual_usd is None else _amount(actual_usd, "actual_usd")
        except ConfigError:
            invalid_reason = "invalid_actual_cost"
            actual = None
        if invalid_reason is None:
            try:
                # Validate before mutating the transaction; provider usage may contain
                # NaN, custom objects, or other non-JSON values.
                json.dumps(usage or {}, sort_keys=True, allow_nan=False)
            except (TypeError, ValueError):
                invalid_reason = "invalid_usage_payload"
        if invalid_reason is not None:
            with self._tx() as db:
                row = db.execute("SELECT * FROM reservations WHERE token=?", (token,)).fetchone()
                if row and row["state"] == "reserved":
                    db.execute("UPDATE reservations SET state='committed',actual_usd=reserved_usd,settled_at=CURRENT_TIMESTAMP WHERE token=?", (token,))
                    db.execute("UPDATE ledger_meta SET value='false' WHERE key='enabled'")
                    self._audit(db, "settlement_rejected", token, row["provider"], row["model"], row["reserved_usd"],
                                {"outcome":"uncertain", "reason":invalid_reason, "kill_switch_tripped":True})
            raise ConfigError(f"settlement rejected: {invalid_reason}; reservation charged conservatively and kill switch tripped")
        with self._tx() as db:
            row = db.execute("SELECT * FROM reservations WHERE token=?", (token,)).fetchone()
            if row is None:
                raise ConfigError("unknown reservation token")
            if row["state"] != "reserved":
                # Idempotent replay only when the same terminal outcome is requested.
                if row["state"] == ("released" if outcome == "not_sent" else "committed"):
                    return
                raise ConfigError("reservation already settled with a different outcome")
            billed = (0.0 if outcome == "not_sent" else
                      row["reserved_usd"] if outcome == "uncertain" or actual is None else actual)
            state = "released" if outcome == "not_sent" else "committed"
            db.execute("UPDATE reservations SET state=?,actual_usd=?,settled_at=CURRENT_TIMESTAMP WHERE token=?",
                       (state, billed, token))
            overrun = billed > row["reserved_usd"] + 1e-12
            committed = self._committed(db)
            if overrun or committed > self._meta(db, "total_budget_usd") + 1e-12:
                db.execute("UPDATE ledger_meta SET value='false' WHERE key='enabled'")
            self._audit(db, "reconciled", token, row["provider"], row["model"], billed,
                        {"outcome":outcome, "reserved_usd":row["reserved_usd"], "overrun":overrun,
                         "usage":usage or {}})

    def _committed(self, db, provider=None):
        sql = "SELECT COALESCE(SUM(actual_usd),0) FROM reservations WHERE state='committed'"
        args = []
        if provider is not None: sql += " AND provider=?"; args.append(provider)
        return float(db.execute(sql, args).fetchone()[0])

    def _audit(self, db, event, token, provider, model, amount, details):
        db.execute("INSERT INTO ledger_audit(event,token,provider,model,amount_usd,details_json) VALUES(?,?,?,?,?,?)",
                   (event, token, provider, model, amount, json.dumps(details, sort_keys=True, allow_nan=False)))

    def set_enabled(self, enabled: bool, *, reason="operator"):
        with self._tx() as db:
            db.execute("UPDATE ledger_meta SET value=? WHERE key='enabled'", (json.dumps(bool(enabled)),))
            self._audit(db, "kill_switch", None, None, None, None,
                        {"enabled":bool(enabled), "reason":str(reason)[:120]})

    @property
    def enabled(self):
        db = self._connect()
        try:
            return bool(self._meta(db, "enabled"))
        finally:
            db.close()

    def snapshot(self):
        db = self._connect()
        try:
            reserved = self._totals(db) - self._committed(db)
            providers = [r[0] for r in db.execute("SELECT provider FROM provider_caps")]
            return {"enabled":bool(self._meta(db,"enabled")),
                    "committed_usd":round(self._committed(db),12),
                    "reserved_usd":round(reserved,12),
                    "provider_committed_usd":{p:self._committed(db,p) for p in providers},
                    "provider_reserved_usd":{p:self._totals(db,p)-self._committed(db,p) for p in providers}}
        finally:
            db.close()

    def audit(self):
        db = self._connect()
        try:
            return tuple({"seq":r["seq"], "event":r["event"], "token":r["token"],
                          "provider":r["provider"], "model":r["model"], "amount_usd":r["amount_usd"],
                          **json.loads(r["details_json"]), "created_at":r["created_at"]}
                         for r in db.execute("SELECT * FROM ledger_audit ORDER BY seq"))
        finally:
            db.close()

    def close(self):
        """Compatibility no-op; connections are scoped per operation."""
        return None
