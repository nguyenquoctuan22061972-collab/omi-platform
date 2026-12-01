"""Adapter activation layer (PRD-007 B). ADDITIVE — không đổi interface adapter.

Bổ sung: env validation, connection test (dry-run), enable flag, fail-safe fallback.
KHÔNG gọi API thật. Adapter mặc định TẮT tới khi <PREFIX>_ENABLED=true và đủ env.
"""
from __future__ import annotations

from typing import Dict, List, Mapping

from .base import Adapter
from .registry import ADAPTERS, get_adapter, registered_extensions

# enable flag env theo adapter (prefix có thể khác tên adapter).
ENABLE_FLAG = {
    "telegram": "TELEGRAM_ENABLED",
    "gmail_smtp": "SMTP_ENABLED",
    "zalo_oa": "ZALO_OA_ENABLED",
    "facebook_messenger": "FB_PAGE_ENABLED",
    "openai": "OPENAI_ENABLED",
    "vertex_ai": "VERTEX_ENABLED",
    "kalodata": "KALODATA_ENABLED",          # AFF-KD-001 (additive extension; OFF by default)
}


def _truthy(v) -> bool:
    return str(v or "").strip().lower() in ("1", "true", "yes", "on")


def is_enabled(name: str, env: Mapping[str, str]) -> bool:
    return _truthy(env.get(ENABLE_FLAG.get(name, ""), ""))


def validate_env(adapter: Adapter) -> Dict:
    """Kiểm tra đủ env chưa (không in giá trị)."""
    return {
        "adapter": adapter.name,
        "configured": adapter.is_configured(),
        "missing_env": [k for k in adapter.required_env if not adapter.config.get(k)],
    }


def connection_test(adapter: Adapter, env: Mapping[str, str]) -> Dict:
    """Dry-run connection test — KHÔNG mở kết nối/không gọi API."""
    enabled = is_enabled(adapter.name, env)
    configured = adapter.is_configured()
    return {
        "adapter": adapter.name,
        "enabled": enabled,
        "configured": configured,
        "mode": "dry-run",
        "ok": bool(enabled and configured),
        "note": "connection test dry-run — không gọi API thật",
    }


def safe_send(adapter: Adapter, payload: Dict, env: Mapping[str, str]) -> Dict:
    """Fail-safe: chỉ 'send' khi enabled+configured; ngược lại fallback, không raise."""
    if not is_enabled(adapter.name, env):
        return {"status": "skipped", "reason": "disabled", "adapter": adapter.name}
    if not adapter.is_configured():
        return {"status": "skipped", "reason": "missing_env", "adapter": adapter.name,
                "missing_env": [k for k in adapter.required_env if not adapter.config.get(k)]}
    # Enabled + configured: vẫn dry-run ở phase này (chưa gọi API thật).
    return adapter.send(payload)


def bootstrap_extensions(env: Mapping[str, str]) -> List[str]:
    """Runtime initialization hook (AFF-KD-001 KD-R3-01): flag-gated, fail-safe registration of additive
    EXTENSION adapters into the real registry, so they resolve through the SAME get_adapter /
    activation_report path as built-ins. Default (all flags off) is a no-op: nothing is imported-as-active
    and list_adapters()/this report are byte-for-byte unchanged. Never raises — an unavailable optional
    extension leaves the platform exactly as before (fail-closed: the extension stays unavailable).
    Returns the names actually activated (diagnostic).
    """
    activated: List[str] = []
    # Kalodata (AFF-KD-001) — additive, unavailable unless KALODATA_ENABLED=1.
    try:
        if _truthy(env.get(ENABLE_FLAG["kalodata"], "")):
            import os
            import sys
            core = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "AFFOS", "core"))
            if core not in sys.path:
                sys.path.insert(0, core)
            from kalodata import integration as _kd   # lazy: imported only when the flag opts in
            if _kd.activate(env):                      # registers into registry._EXTENSIONS (never ADAPTERS)
                activated.append("kalodata")
    except Exception:
        # Fail-safe: an unavailable optional extension must never break platform startup.
        pass
    return activated


def activation_report(env: Mapping[str, str]) -> List[Dict]:
    """Trạng thái kích hoạt toàn bộ adapter (built-ins + additive extensions đã bật qua cờ)."""
    bootstrap_extensions(env)                    # KD-R3-01: initialize flag-gated extensions on the real path
    names = list(ADAPTERS) + [n for n in registered_extensions() if n not in ADAPTERS]
    out = []
    for name in names:
        a = get_adapter(name, env)
        out.append(connection_test(a, env))
    return out
