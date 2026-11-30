# AFF-KD-001 — Architecture Integration Report (Deliverable #7)

## Principle
Additive only. No existing engine is modified, rewritten, or forked. The module reuses repo seams and
plugs in through an explicit, feature-flagged integration helper — the committed registry/router/
orchestrator files are untouched.

## Reuse map (read-only)
| Existing seam | How AFF-KD-001 reuses it | Modified? |
|---|---|---|
| `libs/integrations/base.Adapter` | `KalodataAdapter` subclasses it (env-only, dry-run) | No |
| `libs/integrations/registry.ADAPTERS` | NOT edited; `integration.register()` adds to a COPY at runtime when enabled | No |
| `AFFOS/runtime/provider_runner` (ProvidersDisabled/live-switch/credential-gate) | mirrored by `client`/`config` gating | No |
| `AFFOS/runtime/cost_ledger` | `metering.KalodataMeter` records `cost.call` rows | No |
| `AFFOS/core/provenance` | `provenance.stamp()` composes with `is_real`/`DATA_STATES`/`PRODUCTION_SOURCES` | No |
| `affos.manifest.json` / `test_structure.py` | new path is additive; not a manifest module | No |

## Flow (Config → Registry → Adapter → Provider → Normalize → Intelligence → Report)
```
env ─▶ config.load_config ─▶ KalodataConfig (flags OFF by default)
                                   │
integration.register(copy, env) ──▶ (adds KalodataAdapter only if KALODATA_ENABLED=1)
                                   │
KalodataAdapter.fetch(Query) ─▶ resolve_provider()
      ├─ default ─────────────▶ MockKalodataProvider  (offline, 0 cost)
      └─ fully gated+transport ▶ LiveKalodataClient    (inert without operator transport)
                                   │
                        ProviderResponse(rows, provenance meta)
                                   │
normalize.normalize_response ─▶ estimate-stamped records (is_real == False)
                                   │
intelligence.score_products / market_trend / *_performance / affiliate_* (transparent)
                                   │
report.build_ceo_report ─▶ structured CEO output (ESTIMATES only) + metering summary
```

## Boundaries honored
- Economics engine, attribution, money_status, revenue_store/report, schema: **not touched**.
- No new API surface is exposed by default (integration is a no-op until the flag is set).
- Module boundary is explicit: everything lives under `AFFOS/core/kalodata/`; tests under
  `AFFOS/tests/test_kd_*.py`.
