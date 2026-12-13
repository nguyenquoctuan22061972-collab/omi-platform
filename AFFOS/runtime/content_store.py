"""WP-CF-001 Content Factory persistence adapter.

Uses AFFOS-owned Postgres connection in production and SQLite only for tests/local dry-run.
Postgres schema is owned by migration 0006_content_factory.sql; this module never runs DDL
against a configured Postgres database. No provider calls, secrets, or media bytes are stored.
"""
from __future__ import annotations

import hashlib
import json
import sqlite3
import threading
import uuid
from datetime import datetime, timezone
from typing import Dict, List, Optional


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _json(value):
    return json.dumps(value if value is not None else {}, ensure_ascii=False, separators=(",", ":"))


def _decode(value):
    if value is None:
        return {}
    if isinstance(value, (dict, list)):
        return value
    try:
        return json.loads(value)
    except (TypeError, ValueError):
        return {}


class IdempotencyConflict(ValueError):
    """Idempotency key reused for a different normalized request."""


class ContentStore:
    """Small DB-API adapter. placeholder is '?' for SQLite or '%s' for Postgres."""

    def __init__(self, conn, placeholder: str = "?", *, durable: bool = False):
        if placeholder not in ("?", "%s"):
            raise ValueError("placeholder must be '?' or '%s'")
        self.conn = conn
        self.ph = placeholder
        self.durable = bool(durable)
        self._jsonb = "::jsonb" if placeholder == "%s" else ""
        self._lock = threading.RLock()

    def _q(self, sql: str) -> str:
        return sql.replace("?", self.ph)

    def _row(self, cursor, row):
        if row is None:
            return None
        names = [d[0] for d in cursor.description]
        out = dict(zip(names, row))
        for key in ("production_package", "qa_report", "approval", "provenance", "payload", "result"):
            if key in out:
                out[key] = _decode(out[key])
        return out

    def init_schema(self) -> None:
        """SQLite/local test schema only. Production Postgres schema comes from migration 0006."""
        if self.ph != "?":
            raise RuntimeError("refusing to run application DDL against Postgres")
        ddl = (
            """CREATE TABLE IF NOT EXISTS content (
                id TEXT PRIMARY KEY, channel_id TEXT, type TEXT, title TEXT, url TEXT,
                status TEXT NOT NULL DEFAULT 'draft', published_at TEXT, created_at TEXT NOT NULL
            )""",
            """CREATE TABLE IF NOT EXISTS content_workspaces (
                id TEXT PRIMARY KEY, name TEXT NOT NULL, channel_id TEXT, market TEXT NOT NULL,
                language TEXT NOT NULL, niche TEXT NOT NULL DEFAULT '', brand_voice TEXT NOT NULL DEFAULT '',
                created_by TEXT NOT NULL, created_at TEXT NOT NULL, updated_at TEXT NOT NULL
            )""",
            """CREATE TABLE IF NOT EXISTS content_packages (
                id TEXT PRIMARY KEY, workspace_id TEXT NOT NULL, content_id TEXT NOT NULL UNIQUE,
                title TEXT NOT NULL, idea TEXT NOT NULL DEFAULT '', niche TEXT NOT NULL DEFAULT '',
                market TEXT NOT NULL, language TEXT NOT NULL, format TEXT NOT NULL,
                target_duration_s INTEGER NOT NULL DEFAULT 0, status TEXT NOT NULL DEFAULT 'idea',
                version INTEGER NOT NULL DEFAULT 1, script TEXT NOT NULL DEFAULT '',
                production_package TEXT NOT NULL DEFAULT '{}', qa_report TEXT NOT NULL DEFAULT '{}',
                approval TEXT NOT NULL DEFAULT '{}', provenance TEXT NOT NULL DEFAULT '{}',
                created_by TEXT NOT NULL, created_at TEXT NOT NULL, updated_at TEXT NOT NULL
            )""",
            """CREATE TABLE IF NOT EXISTS content_jobs (
                id TEXT PRIMARY KEY, package_id TEXT NOT NULL, kind TEXT NOT NULL,
                status TEXT NOT NULL, payload TEXT NOT NULL DEFAULT '{}', result TEXT NOT NULL DEFAULT '{}',
                attempts INTEGER NOT NULL DEFAULT 0, idempotency_key TEXT, request_hash TEXT,
                created_at TEXT NOT NULL, updated_at TEXT NOT NULL
            )""",
            "CREATE UNIQUE INDEX IF NOT EXISTS ux_cf_jobs_idempotency ON content_jobs(idempotency_key) WHERE idempotency_key IS NOT NULL",
            "CREATE INDEX IF NOT EXISTS ix_cf_workspace_owner ON content_workspaces(created_by)",
            "CREATE INDEX IF NOT EXISTS ix_cf_packages_workspace ON content_packages(workspace_id, updated_at)",
            "CREATE INDEX IF NOT EXISTS ix_cf_jobs_package ON content_jobs(package_id, created_at)",
            """CREATE TABLE IF NOT EXISTS audit_logs (
                id TEXT PRIMARY KEY, event TEXT NOT NULL, actor TEXT, target TEXT, meta TEXT, ts TEXT NOT NULL
            )""",
        )
        with self._lock:
            cur = self.conn.cursor()
            for statement in ddl:
                cur.execute(statement)
            self.conn.commit()

    def create_workspace(self, data: Dict, actor: str) -> Dict:
        now, wid = _now(), "cws_" + uuid.uuid4().hex[:16]
        sql = self._q("""INSERT INTO content_workspaces
            (id,name,channel_id,market,language,niche,brand_voice,created_by,created_at,updated_at)
            VALUES (?,?,?,?,?,?,?,?,?,?)""")
        with self._lock:
            self.conn.cursor().execute(sql, (wid, data["name"], data.get("channel_id"), data["market"],
                data["language"], data.get("niche", ""), data.get("brand_voice", ""), actor, now, now))
            self.conn.commit()
        return self.get_workspace(wid)

    def get_workspace(self, workspace_id: str) -> Optional[Dict]:
        with self._lock:
            cur = self.conn.cursor()
            cur.execute(self._q("SELECT * FROM content_workspaces WHERE id=?"), (workspace_id,))
            return self._row(cur, cur.fetchone())

    def list_workspaces(self, actor: str, admin: bool = False) -> List[Dict]:
        sql, args = ("SELECT * FROM content_workspaces ORDER BY updated_at DESC", ()) if admin else (
            self._q("SELECT * FROM content_workspaces WHERE created_by=? ORDER BY updated_at DESC"), (actor,))
        with self._lock:
            cur = self.conn.cursor()
            cur.execute(sql, args)
            return [self._row(cur, row) for row in cur.fetchall()]

    def create_item(self, data: Dict, workspace: Dict, actor: str) -> Dict:
        now, item_id = _now(), "cf_" + uuid.uuid4().hex[:16]
        content_id = item_id
        fmt = data.get("format", "youtube_long")
        duration = int(data.get("target_duration_s", 0) or 0)
        json_cast = "::jsonb" if self.ph == "%s" else ""
        sql = self._q("""INSERT INTO content_packages
            (id,workspace_id,content_id,title,idea,niche,market,language,format,target_duration_s,
             status,version,script,production_package,qa_report,approval,provenance,created_by,created_at,updated_at)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,1,?,?""" + json_cast + ",?" + json_cast + ",?" + json_cast +
            ",?" + json_cast + ",?,?,?)")
        with self._lock:
            cur = self.conn.cursor()
            cur.execute(self._q("""INSERT INTO content
                (id,channel_id,type,title,url,status,published_at,created_at)
                VALUES (?,?,?,?,?,?,?,?)"""),
                (content_id, workspace.get("channel_id"), fmt, data["title"], None, "draft", None, now))
            cur.execute(sql, (item_id, workspace["id"], content_id, data["title"], data.get("idea", ""),
                data.get("niche", workspace.get("niche", "")), workspace["market"], workspace["language"],
                fmt, duration, "idea", "", _json({}), _json({}), _json({}), _json({}), actor, now, now))
            self.conn.commit()
        return self.get_item(item_id)

    def get_item(self, item_id: str) -> Optional[Dict]:
        with self._lock:
            cur = self.conn.cursor()
            cur.execute(self._q("SELECT * FROM content_packages WHERE id=?"), (item_id,))
            return self._row(cur, cur.fetchone())

    def list_items(self, actor: str, admin: bool = False, workspace_id: Optional[str] = None) -> List[Dict]:
        if admin:
            sql, args = "SELECT p.* FROM content_packages p", ()
        else:
            sql, args = self._q("""SELECT p.* FROM content_packages p
                JOIN content_workspaces w ON w.id=p.workspace_id WHERE w.created_by=?"""), (actor,)
        if workspace_id:
            sql += (" WHERE " if " WHERE " not in sql else " AND ") + "p.workspace_id=" + self.ph
            args = args + (workspace_id,)
        sql += " ORDER BY p.updated_at DESC"
        with self._lock:
            cur = self.conn.cursor()
            cur.execute(sql, args)
            return [self._row(cur, row) for row in cur.fetchall()]

    def update_item(self, item_id: str, expected_version: int, fields: Dict) -> Optional[Dict]:
        allowed = {"title", "idea", "niche", "script", "status", "target_duration_s",
                   "production_package", "qa_report", "approval", "provenance"}
        changes = {k: v for k, v in fields.items() if k in allowed}
        if not changes:
            return self.get_item(item_id)
        json_fields = {"production_package", "qa_report", "approval", "provenance"}
        sets, args = [], []
        for key, value in changes.items():
            sets.append(key + "=" + self.ph + ("::jsonb" if self.ph == "%s" and key in json_fields else ""))
            args.append(_json(value) if key in json_fields else value)
        sets.extend(["version=version+1", "updated_at=" + self.ph])
        args.extend([_now(), item_id, int(expected_version)])
        sql = "UPDATE content_packages SET " + ",".join(sets) + " WHERE id=" + self.ph + " AND version=" + self.ph
        with self._lock:
            cur = self.conn.cursor()
            cur.execute(sql, tuple(args))
            changed = cur.rowcount
            if changed == 1 and "title" in changes:
                cur.execute(self._q("UPDATE content SET title=? WHERE id=(SELECT content_id FROM content_packages WHERE id=?)"),
                            (changes["title"], item_id))
            self.conn.commit()
        return self.get_item(item_id) if changed == 1 else None

    def create_job(self, package_id: str, kind: str, status: str, payload: Dict, result: Dict,
                   *, idempotency_key: Optional[str] = None) -> Dict:
        now, jid = _now(), "cfjob_" + uuid.uuid4().hex[:16]
        normalized = _json({"package_id": package_id, "kind": kind, "payload": payload})
        request_hash = hashlib.sha256(normalized.encode("utf-8")).hexdigest()
        with self._lock:
            cur = self.conn.cursor()
            if idempotency_key:
                cur.execute(self._q("SELECT * FROM content_jobs WHERE idempotency_key=?"), (idempotency_key,))
                existing = self._row(cur, cur.fetchone())
                if existing:
                    if existing.get("request_hash") != request_hash:
                        raise IdempotencyConflict("Idempotency-Key was already used for a different request")
                    return existing
            json_cast = "::jsonb" if self.ph == "%s" else ""
            sql = self._q("""INSERT INTO content_jobs
                (id,package_id,kind,status,payload,result,attempts,idempotency_key,request_hash,created_at,updated_at)
                VALUES (?,?,?,?,?""" + json_cast + ",?" + json_cast + ",0,?,?,?,?)")
            try:
                cur.execute(sql, (jid, package_id, kind, status, _json(payload), _json(result),
                                  idempotency_key, request_hash, now, now))
                self.conn.commit()
            except Exception:
                self.conn.rollback()
                if idempotency_key:
                    cur.execute(self._q("SELECT * FROM content_jobs WHERE idempotency_key=?"), (idempotency_key,))
                    existing = self._row(cur, cur.fetchone())
                    if existing and existing.get("request_hash") == request_hash:
                        return existing
                    if existing:
                        raise IdempotencyConflict("Idempotency-Key was already used for a different request")
                raise
        return self.get_job(jid)

    def get_job(self, job_id: str) -> Optional[Dict]:
        with self._lock:
            cur = self.conn.cursor()
            cur.execute(self._q("SELECT * FROM content_jobs WHERE id=?"), (job_id,))
            return self._row(cur, cur.fetchone())

    def audit(self, event: str, actor: str, target: str, meta: Dict) -> None:
        rid = "cfa_" + uuid.uuid4().hex[:16]
        sql = self._q("INSERT INTO audit_logs (id,event,actor,target,meta,ts) VALUES (?,?,?,?,?" +
                      self._jsonb + ",?)")
        with self._lock:
            self.conn.cursor().execute(sql, (rid, event, actor, target, _json(meta), _now()))
            self.conn.commit()
