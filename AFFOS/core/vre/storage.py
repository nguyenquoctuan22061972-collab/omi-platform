"""AFFOS-VRE-001 — Artifact persistence to AFFOS-controlled storage + retention. Stdlib only.

In dry-run/mock the artifact's metadata (and, for a mock, a small placeholder descriptor) is persisted to
a local directory (VRE_STORAGE_DIR) so the copy/retention path is exercised without any provider account
or real download. The LIVE copy (downloading a real artifact to an operator-configured target,
VRE_STORAGE_TARGET) is intentionally NOT implemented here — it requires operator config and a real
transport, and is gated exactly like the live render path. No network in committed code.
"""
from __future__ import annotations

import json
import os
import re
import time
from dataclasses import asdict
from typing import List, Optional

from .contracts import Artifact
from .errors import PersistenceError

# A safe artifact id for use in a filesystem path / dict key: no separators, no traversal, no NUL.
_SAFE_ID = re.compile(r"[A-Za-z0-9._-]+")


def _safe_name(job_id: str) -> str:
    """Return job_id if it is a safe single path segment; else raise PersistenceError.

    A provider-controlled id such as '../../outside' or 'a/b' must never be interpolated into a path.
    """
    if not isinstance(job_id, str) or not job_id:
        raise PersistenceError(f"unsafe artifact id (empty/not a string): {job_id!r}")
    if job_id in (".", "..") or "/" in job_id or "\\" in job_id or "\x00" in job_id:
        raise PersistenceError(f"unsafe artifact id (path traversal): {job_id!r}")
    if os.path.basename(job_id) != job_id or not _SAFE_ID.fullmatch(job_id):
        raise PersistenceError(f"unsafe artifact id (disallowed characters): {job_id!r}")
    return job_id


class ArtifactStore:
    """Persist artifact descriptors locally (dry-run) and prune by retention age.

    base_dir="" → in-memory only (no filesystem writes); still returns a stored_ref so the lifecycle is
    testable. retention_days=0 → keep (manual retention).
    """

    def __init__(self, base_dir: str = "", retention_days: int = 0):
        self.base_dir = base_dir or ""
        self.retention_days = max(0, int(retention_days))
        self._mem: dict = {}

    def persist(self, artifact: Artifact) -> Artifact:
        """Write the artifact descriptor and return a copy carrying its stored_ref.

        The artifact id is sanitized to a single safe path segment (no traversal), and — for file-backed
        storage — the resolved destination is verified to stay inside the configured root (defense in
        depth). A provider-controlled id such as '../../outside' is rejected with PersistenceError.
        """
        name = _safe_name(artifact.job_id)
        descriptor = {**asdict(artifact), "_persisted_at": time.time()}
        if not self.base_dir:
            self._mem[name] = descriptor
            return Artifact(**{**asdict(artifact), "stored_ref": f"mem://vre/{name}"})
        try:
            os.makedirs(self.base_dir, exist_ok=True)
            root = os.path.realpath(self.base_dir)
            path = os.path.join(root, f"{name}.json")
            if os.path.commonpath([root, os.path.realpath(path)]) != root:
                raise PersistenceError(f"artifact path escapes storage root: {artifact.job_id!r}")
            with open(path, "w", encoding="utf-8") as fh:
                json.dump(descriptor, fh, ensure_ascii=False)
        except OSError as e:
            raise PersistenceError(f"failed to persist artifact {name}: {e}") from None
        return Artifact(**{**asdict(artifact), "stored_ref": f"file://{path}"})

    def persist_bytes(self, artifact: Artifact, data: bytes, *, ext: str = "mp4") -> Artifact:
        """Write the downloaded artifact BYTES path-safely and return a copy carrying its stored_ref.

        Used by the live transfer path (transfer.download_and_store) to copy a render into AFFOS-controlled
        storage. The id is sanitized to a single safe segment and the resolved destination is verified to
        stay inside the configured root. base_dir="" keeps bytes in memory (testable, no filesystem write).
        """
        if not isinstance(data, (bytes, bytearray)):
            raise PersistenceError("artifact bytes must be a bytes object")
        name = _safe_name(artifact.job_id)
        safe_ext = _SAFE_ID.fullmatch(ext) and ext or "bin"
        if not self.base_dir:
            self._mem[name] = {**asdict(artifact), "_bytes": len(data), "_persisted_at": time.time()}
            return Artifact(**{**asdict(artifact), "bytes": len(data), "stored_ref": f"mem://vre/{name}.{safe_ext}"})
        try:
            os.makedirs(self.base_dir, exist_ok=True)
            root = os.path.realpath(self.base_dir)
            path = os.path.join(root, f"{name}.{safe_ext}")
            if os.path.commonpath([root, os.path.realpath(path)]) != root:
                raise PersistenceError(f"artifact path escapes storage root: {artifact.job_id!r}")
            with open(path, "wb") as fh:
                fh.write(data)
        except OSError as e:
            raise PersistenceError(f"failed to persist artifact bytes {name}: {e}") from None
        return Artifact(**{**asdict(artifact), "bytes": len(data), "stored_ref": f"file://{path}"})

    def prune(self, now: Optional[float] = None) -> List[str]:
        """Remove descriptors older than retention_days. Returns the list of pruned job_ids.

        retention_days=0 keeps everything. READ-SAFE: never raises on a single bad file; skips it.
        """
        if self.retention_days <= 0:
            return []
        now = now if now is not None else time.time()
        cutoff = now - self.retention_days * 86400
        pruned: List[str] = []
        if not self.base_dir:
            for job_id, d in list(self._mem.items()):
                if d.get("_persisted_at", now) < cutoff:
                    del self._mem[job_id]
                    pruned.append(job_id)
            return pruned
        if not os.path.isdir(self.base_dir):
            return []
        for fname in os.listdir(self.base_dir):
            if not fname.endswith(".json"):
                continue
            path = os.path.join(self.base_dir, fname)
            try:
                with open(path, encoding="utf-8") as fh:
                    d = json.load(fh)
                if d.get("_persisted_at", now) < cutoff:
                    os.remove(path)
                    pruned.append(fname[:-5])
            except (OSError, ValueError):
                continue
        return pruned
