# For Ahmad: dashboard notes (branch 09-SaifGebril, 16 Dec 2026)

**No GUI code was changed.** The line-by-line review of `gui/` is parked for later (team decision); bug fixes only, no refactor.

What changed in the data the dashboard receives (`GET /api/v1/snapshot`). All changes are additive; nothing was renamed or removed:
- `incident.severity` now means the highest **active** severity while the incident is open (the historical maximum once resolved). Before, a resolved CRITICAL kept an open WARNING incident at CRITICAL. We checked `gui/src`: nothing reads `.severity` with the old meaning.
- New field `incident.peak_severity` = the historical maximum, if you want to show it.
- `plain_explanation` / `recommendation.why` now come from the newest episode, and the trigger evidence is no longer overwritten by the "returned to normal" text.
- `risk_assessment` duration is now correct. Before, it counted from 1970, so P was always 1.0.
- `system_status.warnings` can now also say "Detector call(s) failed ..." and "Ground beacon to the onboard agent is failing ...".

Open items for you (from the SRS check, your call):
- FR-80: there is no agent panel. The SRS will say the agent status is file-based for now; a panel can come later.
- FR-48: the API/WS default is same-origin, with `ws://127.0.0.1:8000/ws` as a hardcoded fallback in `live_data_source.js`.
