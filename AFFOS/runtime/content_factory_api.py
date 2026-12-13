"""WP-CF-001 Content Factory API — additive, authenticated, dry-run by default.

This API is a thin AFFOS Runtime facade over the existing content-factory modules and AFFOS store.
It does not invoke AI providers, renderers, n8n, or YouTube publishing. Generation returns a prompt
and a dry-run route plan only; render/live-publish remain disabled until their dependencies and gates
are separately verified.
"""
from __future__ import annotations

import json
import math
import os
import re
import sys
from datetime import datetime, timezone
from typing import Dict, Mapping, Optional, Tuple
from urllib.parse import parse_qs, urlparse

_HERE = os.path.dirname(__file__)
_ROOT = os.path.abspath(os.path.join(_HERE, "..", ".."))
for _p in (_HERE, _ROOT):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import revenue_api  # noqa: E402

BASE = "/affos/content/v1"
MAX_BODY_BYTES = 65536
READ = "content:read"
WRITE = "content:write"
APPROVE = "content:approve"
PUBLISH = "content:publish"


def _response(status: str, data=None, *, mode="dry-run", warnings=None, integrity=None) -> Dict:
    return {"status": status, "mode": mode, "data": data or {}, "warnings": warnings or [],
            "integrity": integrity or {"is_mock": True, "source_state": "SIMULATED", "verified": False}}


def _decode(raw: bytes) -> Tuple[Optional[Dict], Optional[Tuple[int, Dict]]]:
    if len(raw or b"") > MAX_BODY_BYTES:
        return None, (413, {"error": {"code": "BODY_TOO_LARGE", "message": "request body exceeds limit"}})
    try:
        value = json.loads((raw or b"{}").decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        return None, (400, {"error": {"code": "INVALID_JSON", "message": "request body must be valid JSON"}})
    if not isinstance(value, dict):
        return None, (400, {"error": {"code": "INVALID_BODY", "message": "request body must be an object"}})
    return value, None


def _authorize(headers, env, permission, verify):
    token = revenue_api.bearer_from_header(headers.get("authorization", ""))
    return (verify or revenue_api._default_verify)(token, env.get("AUTH_SECRET", ""), permission, env)


def _owned(store, item_id: str, actor: str, admin: bool):
    item = store.get_item(item_id)
    if not item:
        return None
    workspace = store.get_workspace(item["workspace_id"])
    if not workspace or (not admin and workspace.get("created_by") != actor):
        return None
    return item


def _workspace_visible(store, workspace_id: str, actor: str, admin: bool):
    workspace = store.get_workspace(workspace_id)
    if not workspace or (not admin and workspace.get("created_by") != actor):
        return None
    return workspace


def _validate_workspace(body):
    name = body.get("name")
    market = body.get("market", "US")
    language = body.get("language", "en-US")
    if not isinstance(name, str) or not name.strip() or len(name) > 120:
        return "name is required (max 120 chars)"
    if not isinstance(market, str) or not re.fullmatch(r"[A-Z]{2,3}", market):
        return "market must be a 2–3 character uppercase code"
    if not isinstance(language, str) or not re.fullmatch(r"[a-z]{2,3}(-[A-Z]{2})?", language):
        return "language must be a valid language tag such as en-US or vi-VN"
    return None


def _validate_item(body):
    title, workspace_id = body.get("title"), body.get("workspace_id")
    if not isinstance(title, str) or not title.strip() or len(title) > 200:
        return "title is required (max 200 chars)"
    if not isinstance(workspace_id, str) or not workspace_id:
        return "workspace_id is required"
    fmt = body.get("format", "youtube_long")
    if fmt not in ("youtube_long", "shorts"):
        return "format must be youtube_long or shorts"
    duration = body.get("target_duration_s", 0)
    if isinstance(duration, bool) or not isinstance(duration, int) or duration < 0 or duration > 3600:
        return "target_duration_s must be an integer in [0,3600]"
    return None


def _prompt_plan(item, env):
    from libs.prompts.registry import PromptRegistry
    from libs.ai_router.router import AIRouter
    registry = PromptRegistry()
    category = "youtube_long" if item["format"] == "youtube_long" else "shorts"
    prompt = registry.render(category, topic=item["idea"] or item["title"])
    router = AIRouter(env=env)
    route = router.route(prompt)
    return {"category": category, "version": registry.latest_version(category), "prompt": prompt,
            "routing": route, "provider_invoked": False,
            "note": "Prompt and route plan only. No model provider was called."}


def handle_request(method: str, path: str, raw_body: bytes, headers: Mapping[str, str],
                   env: Optional[Mapping[str, str]], store, *, verify=None) -> Tuple[int, Dict]:
    env = dict(env if env is not None else os.environ)
    headers = {str(k).lower(): v for k, v in (headers or {}).items()}
    parsed = urlparse(path)
    route = parsed.path.rstrip("/") or "/"
    if not route.startswith(BASE):
        return 404, {"error": {"code": "NOT_FOUND", "message": "route not found"}}
    suffix = route[len(BASE):] or "/"
    body, body_error = _decode(raw_body) if method in ("POST", "PATCH") else ({}, None)
    if body_error:
        return body_error

    permission = READ
    if method in ("POST", "PATCH"):
        permission = APPROVE if suffix.endswith("/approve") else (PUBLISH if suffix.endswith("/publish") else WRITE)
    try:
        claims = _authorize(headers, env, permission, verify)
    except revenue_api.AuthFailure as exc:
        return exc.code, {"error": {"code": "UNAUTHORIZED" if exc.code == 401 else "FORBIDDEN",
                                    "message": exc.message}}
    actor = str(claims.get("sub") or "")
    roles = claims.get("roles") or []
    admin = "Admin" in roles

    if method == "GET" and suffix == "/health":
        return 200, _response("ok", {"service": "content-factory", "enabled": True,
            "persistence": "durable" if getattr(store, "durable", False) else "ephemeral",
            "ai_mode": "dry-run", "render_enabled": False, "publish_enabled": False})
    if method == "GET" and suffix == "/workspaces":
        return 200, _response("ok", {"items": store.list_workspaces(actor, admin)})
    if method == "GET" and suffix == "/analytics":
        visible_items = store.list_items(actor, admin)
        by_status = {}
        by_format = {}
        for record in visible_items:
            by_status[record["status"]] = by_status.get(record["status"], 0) + 1
            by_format[record["format"]] = by_format.get(record["format"], 0) + 1
        return 200, _response("ok", {"item_count": len(visible_items), "by_status": by_status,
            "by_format": by_format, "views": None, "revenue": None,
            "analytics_state": "NOT_CONNECTED",
            "note": "No YouTube Analytics or revenue data is connected; no metrics are inferred."})
    if method == "POST" and suffix == "/workspaces":
        error = _validate_workspace(body)
        if error:
            return 400, {"error": {"code": "VALIDATION_ERROR", "message": error}}
        workspace = store.create_workspace(body, actor)
        store.audit("content.workspace_created", actor, workspace["id"], {"market": workspace["market"]})
        return 201, _response("created", workspace)

    if method == "GET" and suffix == "/items":
        query = parse_qs(parsed.query)
        workspace_id = (query.get("workspace_id") or [None])[0]
        if workspace_id and not _workspace_visible(store, workspace_id, actor, admin):
            return 404, {"error": {"code": "NOT_FOUND", "message": "workspace not found"}}
        return 200, _response("ok", {"items": store.list_items(actor, admin, workspace_id)})
    if method == "POST" and suffix == "/items":
        error = _validate_item(body)
        if error:
            return 400, {"error": {"code": "VALIDATION_ERROR", "message": error}}
        workspace = _workspace_visible(store, body["workspace_id"], actor, admin)
        if not workspace:
            return 404, {"error": {"code": "NOT_FOUND", "message": "workspace not found"}}
        item = store.create_item(body, workspace, actor)
        store.audit("content.created", actor, item["id"], {"format": item["format"], "market": item["market"]})
        return 201, _response("created", item)

    match = re.fullmatch(r"/items/([A-Za-z0-9_-]+)", suffix)
    if match:
        item_id = match.group(1)
        item = _owned(store, item_id, actor, admin)
        if not item:
            return 404, {"error": {"code": "NOT_FOUND", "message": "content item not found"}}
        if method == "GET":
            return 200, _response("ok", item)
        if method == "PATCH":
            expected = body.get("version")
            if isinstance(expected, bool) or not isinstance(expected, int):
                return 400, {"error": {"code": "VERSION_REQUIRED", "message": "version integer is required"}}
            allowed = {k: body[k] for k in ("title", "idea", "niche", "script", "target_duration_s") if k in body}
            if not allowed:
                return 400, {"error": {"code": "NO_CHANGES", "message": "no editable fields supplied"}}
            for field in ("title", "idea", "niche", "script"):
                if field in allowed and (not isinstance(allowed[field], str) or len(allowed[field]) > (200 if field == "title" else 20000)):
                    return 400, {"error": {"code": "INVALID_FIELD", "message": field + " must be text within its length limit"}}
            if "title" in allowed and not allowed["title"].strip():
                return 400, {"error": {"code": "INVALID_FIELD", "message": "title cannot be blank"}}
            if "target_duration_s" in allowed and (isinstance(allowed["target_duration_s"], bool)
                or not isinstance(allowed["target_duration_s"], int)
                or not 0 <= allowed["target_duration_s"] <= 3600):
                return 400, {"error": {"code": "INVALID_FIELD", "message": "target_duration_s must be an integer in [0,3600]"}}
            # Any creative edit invalidates the prior manifest, QA and approval. No stale approval can survive edits.
            allowed.update({"status": "idea", "production_package": {}, "qa_report": {}, "approval": {}})
            updated = store.update_item(item_id, expected, allowed)
            if not updated:
                return 409, {"error": {"code": "VERSION_CONFLICT", "message": "content changed; reload before editing"}}
            store.audit("content.updated", actor, item_id, {"fields": sorted(allowed)})
            return 200, _response("updated", updated)

    match = re.fullmatch(r"/items/([A-Za-z0-9_-]+)/(research|generate-script|production-package|qa|approve|render|publish-plan|publish)", suffix)
    if match and method == "POST":
        item_id, action = match.groups()
        item = _owned(store, item_id, actor, admin)
        if not item:
            return 404, {"error": {"code": "NOT_FOUND", "message": "content item not found"}}
        if action == "research":
            notes = body.get("notes", "")
            sources = body.get("sources", [])
            if not isinstance(notes, str) or len(notes) > 20000:
                return 400, {"error": {"code": "INVALID_RESEARCH_NOTES", "message": "notes must be text up to 20000 characters"}}
            if not isinstance(sources, list) or len(sources) > 50:
                return 400, {"error": {"code": "INVALID_RESEARCH_SOURCES", "message": "sources must be a list of at most 50 references"}}
            normalized_sources = []
            for idx, source in enumerate(sources, 1):
                if not isinstance(source, dict) or not isinstance(source.get("url"), str) or not source["url"].startswith(("https://", "http://")):
                    return 400, {"error": {"code": "INVALID_RESEARCH_SOURCE", "message": f"source {idx} requires an http(s) URL"}}
                normalized_sources.append({"url": source["url"][:2048],
                    "title": str(source.get("title") or "")[:300], "description": str(source.get("description") or "")[:1000],
                    "retrieval_state": "USER_SUPPLIED_NOT_FETCHED"})
            provenance = dict(item.get("provenance") or {})
            provenance["research"] = {"notes": notes, "sources": normalized_sources,
                "retrieval_performed": False, "recorded_at": datetime.now(timezone.utc).isoformat(),
                "recorded_by": actor}
            updated = store.update_item(item_id, item["version"],
                {"provenance": provenance, "status": "researched" if notes.strip() or normalized_sources else item["status"],
                 "production_package": {}, "qa_report": {}, "approval": {}})
            if not updated:
                return 409, {"error": {"code": "VERSION_CONFLICT", "message": "content changed; reload"}}
            store.audit("content.research_recorded", actor, item_id,
                {"source_count": len(normalized_sources), "retrieval_performed": False})
            return 200, _response("recorded", {"item": updated, "research": provenance["research"]},
                warnings=["References were recorded only; no competitor page, transcript, or URL was fetched."])
        if action == "generate-script":
            idem = (headers.get("idempotency-key") or "").strip()
            if not idem:
                return 400, {"error": {"code": "IDEMPOTENCY_KEY_REQUIRED", "message": "Idempotency-Key header is required"}}
            plan = _prompt_plan(item, env)
            try:
                job = store.create_job(item_id, "script_generation_plan", "planned",
                    {"format": item["format"], "package_version": item["version"]}, plan, idempotency_key=idem)
            except Exception as exc:
                from content_store import IdempotencyConflict
                if isinstance(exc, IdempotencyConflict):
                    return 409, {"error": {"code": "IDEMPOTENCY_CONFLICT", "message": str(exc)}}
                raise
            store.audit("content.script_plan_created", actor, item_id, {"job_id": job["id"], "provider_invoked": False})
            return 200, _response("planned", {"job": job, "plan": plan},
                warnings=["No AI provider was invoked; this is a prompt/routing plan, not generated script."])
        if action == "production-package":
            scenes = body.get("scenes")
            if not isinstance(scenes, list) or not 1 <= len(scenes) <= 100:
                return 400, {"error": {"code": "VALIDATION_ERROR", "message": "scenes must contain 1–100 entries"}}
            for idx, scene in enumerate(scenes, 1):
                if not isinstance(scene, dict) or isinstance(scene.get("duration_s"), bool) or not isinstance(scene.get("duration_s"), (int, float)) or not math.isfinite(float(scene["duration_s"])) or scene["duration_s"] <= 0:
                    return 400, {"error": {"code": "INVALID_SCENE", "message": f"scene {idx} requires finite positive duration_s"}}
                if not isinstance(scene.get("visual_prompt"), str) or not scene["visual_prompt"].strip() or len(scene["visual_prompt"]) > 4000:
                    return 400, {"error": {"code": "INVALID_SCENE", "message": f"scene {idx} requires visual_prompt text up to 4000 chars"}}
                if not isinstance(scene.get("voiceover", ""), str) or len(scene.get("voiceover", "")) > 10000:
                    return 400, {"error": {"code": "INVALID_SCENE", "message": f"scene {idx} voiceover must be text up to 10000 chars"}}
            total_duration = sum(float(s["duration_s"]) for s in scenes)
            if not math.isfinite(total_duration) or total_duration > 3600:
                return 400, {"error": {"code": "INVALID_DURATION", "message": "total production duration must be finite and <= 3600 seconds"}}
            manifest = {"version": 1, "scenes": scenes, "duration_s": total_duration,
                        "market": item["market"], "language": item["language"], "mode": "DRY-RUN"}
            updated = store.update_item(item_id, item["version"],
                {"production_package": manifest, "status": "production_ready", "qa_report": {}, "approval": {}})
            if not updated:
                return 409, {"error": {"code": "VERSION_CONFLICT", "message": "content changed; reload"}}
            store.audit("content.production_package_created", actor, item_id, {"scene_count": len(scenes)})
            return 200, _response("validated", {"item": updated, "manifest": manifest})
        if action == "qa":
            package = item.get("production_package") or {}
            if not item.get("script", "").strip() or not package.get("scenes"):
                return 409, {"error": {"code": "PRODUCTION_PACKAGE_REQUIRED",
                    "message": "a non-empty script and validated production manifest are required before QA"}}
            required = ("originality_reviewed", "fact_check_passed", "rights_cleared",
                        "ai_disclosure_reviewed", "technical_reviewed")
            checks = {key: body.get(key) is True for key in required}
            passed = all(checks.values())
            report = {"status": "passed" if passed else "blocked", "review_type": "manual_attestation",
                      "checks": checks, "verified_by_automation": False,
                      "package_version": item["version"] + 1}
            updated = store.update_item(item_id, item["version"],
                {"qa_report": report, "status": "qa_passed" if passed else "blocked"})
            if not updated:
                return 409, {"error": {"code": "VERSION_CONFLICT", "message": "content changed; reload"}}
            store.audit("content.qa_completed", actor, item_id, report)
            return 200, _response("passed" if passed else "blocked", {"item": updated, "qa_report": report})
        if action == "approve":
            qa_report = item.get("qa_report") or {}
            if item["status"] != "qa_passed" or qa_report.get("status") != "passed" or qa_report.get("package_version") != item["version"]:
                return 409, {"error": {"code": "QA_REQUIRED", "message": "current package version must pass all hard QA gates before approval"}}
            approval = {"decision": "approved", "actor": actor, "at": datetime.now(timezone.utc).isoformat(),
                        "package_version": item["version"] + 1}
            updated = store.update_item(item_id, item["version"],
                {"approval": approval, "status": "approved_for_publish"})
            if not updated:
                return 409, {"error": {"code": "VERSION_CONFLICT", "message": "content changed; reload"}}
            store.audit("content.approval_granted", actor, item_id, approval)
            return 200, _response("approved", updated)
        if action == "render":
            package = item.get("production_package") or {}
            if not package.get("scenes"):
                return 409, {"error": {"code": "PRODUCTION_PACKAGE_REQUIRED",
                    "message": "a validated production manifest is required before rendering"}}
            idem = (headers.get("idempotency-key") or "").strip()
            if not idem:
                return 400, {"error": {"code": "IDEMPOTENCY_KEY_REQUIRED", "message": "Idempotency-Key header is required"}}
            try:
                import vre_api
            except ImportError:
                return 503, {"error": {"code": "RENDER_DEPENDENCY_UNAVAILABLE",
                    "message": "VRE-001 is not available on this branch. No render was attempted."}}
            # WP-CF-001 is mock-only. Even if operator environment contains live VRE settings,
            # this facade deliberately strips the live switch and zeroes the budget.
            render_env = dict(env)
            render_env.pop("VRE_LIVE", None)
            render_env.pop("VRE_COST_PER_RENDER_USD", None)
            render_env["VRE_BUDGET_USD"] = "0"
            render_spec = {
                "template_id": body.get("template_id", "content-factory-default"),
                "variables": {"title": item["title"], "script": item.get("script", ""),
                              "scenes": package["scenes"]},
                "aspect_ratio": body.get("aspect_ratio", "16:9" if item["format"] == "youtube_long" else "9:16"),
                "duration_s": package.get("duration_s"),
                "assets": body.get("assets", []),
                "subtitles": {"enabled": body.get("subtitles_enabled", True),
                              "language": item["language"], "source": "transcription"},
                "output_format": "mp4",
                "market": item["market"],
            }
            vre_headers = {"Authorization": headers.get("authorization", "")}
            code, render_result = vre_api.handle_submit(json.dumps(render_spec).encode("utf-8"),
                vre_headers, render_env, store=store)
            if code != 200:
                return code, render_result
            job_state = render_result.get("state", "queued")
            try:
                job = store.create_job(item_id, "render", job_state, {"render_spec": render_spec},
                    render_result, idempotency_key="render:" + idem)
            except Exception as exc:
                from content_store import IdempotencyConflict
                if isinstance(exc, IdempotencyConflict):
                    return 409, {"error": {"code": "IDEMPOTENCY_CONFLICT", "message": str(exc)}}
                raise
            store.audit("content.render_submitted", actor, item_id,
                {"content_job_id": job["id"], "render_job_id": render_result.get("job_id"),
                 "mode": "mock"})
            return 200, _response("submitted", {"job": job, "render": render_result},
                mode="mock", warnings=["Mock render only. No live provider call, paid render, or production upload occurred."])
        if action == "publish-plan":
            approval = item.get("approval") or {}
            if item["status"] != "approved_for_publish" or approval.get("decision") != "approved" or approval.get("package_version") != item["version"]:
                return 409, {"error": {"code": "APPROVAL_REQUIRED", "message": "current package version requires CEO approval first"}}
            idem = (headers.get("idempotency-key") or "").strip()
            if not idem:
                return 400, {"error": {"code": "IDEMPOTENCY_KEY_REQUIRED", "message": "Idempotency-Key header is required"}}
            from libs.youtube.runtime import YouTubeRuntime, build_metadata
            metadata = build_metadata(item["title"], body.get("description", ""), body.get("tags", []), "private")
            plan = YouTubeRuntime(env=env).upload("MOCK_ARTIFACT_NOT_A_REAL_VIDEO", metadata)
            try:
                job = store.create_job(item_id, "youtube_publish_plan", "dry-run",
                    {"metadata": metadata, "package_version": item["version"]}, plan, idempotency_key=idem)
            except Exception as exc:
                from content_store import IdempotencyConflict
                if isinstance(exc, IdempotencyConflict):
                    return 409, {"error": {"code": "IDEMPOTENCY_CONFLICT", "message": str(exc)}}
                raise
            store.audit("content.publish_plan_created", actor, item_id, {"job_id": job["id"], "published": False})
            return 200, _response("dry-run", {"job": job, "publish_plan": plan, "published": False},
                warnings=["This is a publish plan only. No YouTube API call or upload occurred."])
        if action == "publish":
            return 409, {"error": {"code": "PUBLISH_DISABLED", "message": "live publishing is disabled in WP-CF-001"}}

    match = re.fullmatch(r"/renders/([A-Za-z0-9_-]+)", suffix)
    if method == "GET" and match:
        content_job = store.get_job(match.group(1))
        if not content_job or content_job.get("kind") != "render":
            return 404, {"error": {"code": "NOT_FOUND", "message": "render job not found"}}
        item = _owned(store, content_job["package_id"], actor, admin)
        if not item:
            return 404, {"error": {"code": "NOT_FOUND", "message": "render job not found"}}
        try:
            import vre_api
        except ImportError:
            return 503, {"error": {"code": "RENDER_DEPENDENCY_UNAVAILABLE",
                "message": "VRE-001 is not available on this branch. No render status was requested."}}
        render_env = dict(env)
        render_env.pop("VRE_LIVE", None)
        render_env.pop("VRE_COST_PER_RENDER_USD", None)
        render_env["VRE_BUDGET_USD"] = "0"
        render_job_id = (content_job.get("result") or {}).get("job_id")
        if not render_job_id:
            return 409, {"error": {"code": "RENDER_JOB_ID_MISSING", "message": "VRE job id is unavailable"}}
        vre_headers = {"Authorization": headers.get("authorization", "")}
        code, status = vre_api.handle_status({"job_id": render_job_id}, vre_headers, render_env, store=store)
        return code, _response("ok", {"content_job": content_job, "render_status": status},
            mode="mock", warnings=["VRE status is mock-only; artifact is not a verified production video."])

    match = re.fullmatch(r"/jobs/([A-Za-z0-9_-]+)", suffix)
    if method == "GET" and match:
        job = store.get_job(match.group(1))
        if not job:
            return 404, {"error": {"code": "NOT_FOUND", "message": "job not found"}}
        item = _owned(store, job["package_id"], actor, admin)
        if not item:
            return 404, {"error": {"code": "NOT_FOUND", "message": "job not found"}}
        return 200, _response("ok", job)

    return 404, {"error": {"code": "NOT_FOUND", "message": "route not found"}}
