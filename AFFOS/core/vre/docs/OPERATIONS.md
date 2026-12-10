# AFFOS-VRE-001 — Operations

## Modes
- **MOCK (default):** offline deterministic provider; zero cost; `is_mock=True`. All tests run here.
- **DRY-RUN:** wiring proof, no live call.
- **LIVE:** real provider transport — requires the full readiness gate (see CONFIG_SECRETS.md) and is
  **not authorized** until Stage D POC approval + a verified `EndpointSpec`.

## Enabling the module (mock) in an environment
Set `VRE_ENABLED=1` (and `AUTH_SECRET` for JWT). The `/affos/vre/*` endpoints then serve mock renders.
Leave `VRE_LIVE` unset — no live/paid render is possible without the full gate.

## YT-AOS / n8n integration boundary (NOT rebuilt)
- The Content Factory pipeline's `video` stage runner calls `RenderAdapter.submit(RenderSpec)` — VRE is
  the engine behind that stage; the pipeline itself is not rewritten.
- The render-completion **webhook** (`POST /affos/vre/webhook`) is the approved seam for n8n/YT-AOS to be
  notified of completion. Production workflows are not edited by this change.
- Downstream publish uses the existing `libs/youtube` runtime (consumes the rendered artifact).

## Health
`GET /affos/vre/health` reports `enabled`, `mode:"mock"`, `live_ready:false`, provider, market. It never
reports live readiness in this build and never opens a DB connection.

## Artifact persistence & retention
On a successful render, `status` persists artifact metadata via `ArtifactStore` to `VRE_STORAGE_DIR`
(in-memory if unset). `VRE_RETENTION_DAYS` prunes aged descriptors (0 ⇒ keep). The live download of a real
artifact to `VRE_STORAGE_TARGET` is operator-configured and gated with the live path.

## Observability / cost audit
Every render records a reservation in the cost ledger (`cost.call` + `cost.confirm`, provider-scoped).
`audit` in each response states whether the audit is `durable` (DB present) or `in-memory` (DB outage) —
never silently "durable".
