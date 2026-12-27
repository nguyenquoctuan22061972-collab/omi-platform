"""AFFOS Revenue Sprint (ADDITIVE — BUILD AUTHORIZED Dev/Staging only).

New additive package. Reuses existing AFFOS modules (data_access, revenue_store, attribution,
affiliate registry, prompt registry, youtube metadata) and ADDS the missing real media-render
capability (local, free, offline: Windows SAPI5 voice + ffmpeg video) plus a thin Shopee sample
commerce path and a simulated tracking/attribution driver.

Hard rules honored by every module here:
  * NO network, NO LIVE API, NO credentials, NO paid service — local tools only (SAPI5 + ffmpeg).
  * Simulated commerce/tracking data is labelled DRY_RUN/SEEDED and NEVER reported as real revenue.
  * Touches no existing module (NO-FORK). Everything new lives under this package.
"""
PHASE = "revenue-sprint-p0"
