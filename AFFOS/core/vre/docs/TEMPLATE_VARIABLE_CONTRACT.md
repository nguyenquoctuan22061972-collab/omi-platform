# AFFOS-VRE-001 — Template Variable Contract

A render is `template_id` + `variables` (+ assets, subtitles, aspect/duration). This keeps AFFOS
provider-neutral: the same `RenderSpec` maps onto any provider's template system via that provider's
operator-supplied `EndpointSpec.field_map`.

## RenderSpec fields
| Field | Type | Notes |
|---|---|---|
| `template_id` | str (required) | provider template identifier; `fail:*` triggers a deterministic mock failure |
| `variables` | dict | template placeholder → value (text, colors, numbers, asset refs) |
| `aspect_ratio` | enum | `9:16` (default), `16:9`, `1:1`, `4:5` |
| `duration_s` | float? | 0 < d ≤ 3600; mock artifact duration follows this (default 15s) |
| `assets` | list[str] | must be http(s) URLs (validated); accessibility checked by the operator transport in live |
| `subtitles` | SubtitleSpec | `enabled`, `language` (default `vi-VN`), `source` (`transcription`\|`provided`) |
| `output_format` | str | default `mp4` |
| `market` | str | default `VN` |
| `idempotency_key` | str | auto-derived (sha256 of normalized spec) if omitted — resubmit returns the same job |

## Mock artifact dimensions (deterministic)
`9:16→1080×1920`, `16:9→1920×1080`, `1:1→1080×1080`, `4:5→1080×1350`. `bytes` is a synthetic function of
duration; `checksum` is `mock-<hash>`; `is_mock=True` always.

## Subtitles
`build_subtitle_request` returns a normalized directive with `accuracy_status:"UNVERIFIED"`. Vietnamese
transcription/timing quality is **never asserted from configuration** — it is measured only in the Stage D
POC (`subtitles.assess_quality` requires real samples and never fabricates an accuracy number).

## Variable → provider field mapping (live)
The provider's real field names come from `EndpointSpec.field_map` (operator, from official docs). The
committed code never hardcodes a provider's template schema.
