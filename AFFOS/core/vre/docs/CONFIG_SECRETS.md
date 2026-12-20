# AFFOS-VRE-001 — Configuration & Secrets

**Secret env-only (constitution §3).** No key/token/secret is ever committed; values live in the
environment / secret store. The module reads credential values by NAME at run time.

## Environment variables (names only)
| Env var | Purpose | Default |
|---|---|---|
| `VRE_ENABLED` | master feature flag (`"1"` to enable the module's endpoints) | OFF |
| `VRE_LIVE` | second deliberate switch for live renders | OFF |
| `VRE_PROVIDER` | provider id | `creatomate` |
| `VRE_BASE_URL` | provider base URL (operator, from official docs) | "" |
| `CREATOMATE_API_KEY` | **secret** — provider credential (value in secret store) | — |
| `VRE_WEBHOOK_SECRET` | **secret** — HMAC secret for webhook verification | — |
| `VRE_BUDGET_USD` | approved paid-render ceiling (0 ⇒ live disabled) | 0 |
| `VRE_COST_PER_RENDER_USD` | evidence-based unit cost (never hardcoded) | unset ⇒ paid call refused |
| `VRE_STORAGE_DIR` | local dir for dry-run artifact persistence | "" (in-memory) |
| `VRE_STORAGE_TARGET` | AFFOS-controlled storage target (live copy; operator) | "" |
| `VRE_RETENTION_DAYS` | artifact retention window (0 ⇒ keep) | 0 |
| `VRE_MARKET` / `VRE_CURRENCY` | market defaults | `VN` / `VND` |

## Live-readiness gate (all required)
`VRE_ENABLED=1` **and** `VRE_LIVE=1` **and** `VRE_BUDGET_USD>0` **and** credential present **and**
`VRE_BASE_URL` set **and** a verified `EndpointSpec` for the operation **and** a cancellable transport
injected. Any missing gate ⇒ the live client refuses before any network call (mock remains the default).

## Packaging
The module lives under `AFFOS/core/vre/` and ships via `deploy/Dockerfile.affos-runtime`'s existing
`COPY AFFOS /app/AFFOS` — **no Dockerfile change**. `libs/` is already copied (adapter base import works).
Secrets are supplied at deploy time via the compose env-file, never baked into the image.
