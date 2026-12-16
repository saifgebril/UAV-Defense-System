# For Tamer: what changed in your modules (branch 09-SaifGebril, 16 Dec 2026)

Branch 09 is built on your 08 (7e7011b). Everything listed here has a regression test, and `run_tests.py` = ALL SUITES PASSED on both VMs. All the new tests are in files ending in `_09.py`. Please review it as a PR before anything goes to main.

## Onboard agent (`src/ares_agent`)
| ID | What was wrong | What we did |
|---|---|---|
| GPT-01 | The agent judged the ground link from MAVProxy's own heartbeat, which is local on VM1, so it could never notice losing VM2. | **Ground liveness beacon.** `src/ares_backend/beacon.py` sends only a GCS HEARTBEAT (1 Hz) to the agent's port 14555; `src/ares_agent/beacon.py` receives it. With a beacon configured, the link is judged only from it. Start the backend with `--beacon`. CLAUDE.md rule 2 is reworded: the ground still sends no commands. |
| GPT-02 | `fresh` checked only the heartbeat age; the altitude could be 60 s old. | It also needs a recent position record. |
| GPT-03 | A detector that kept crashing looked like "GPS clean", leading to RTL on a possibly spoofed GPS. | Per-detector health; after 3 consecutive errors GPS trust = unknown = treated as suspect (CIRCLE). Logged as `detection_degraded`. |
| GPT-05/06 | LOITER was treated as equal to CIRCLE; the text said CIRCLE "holds position". | Equivalence removed (LOITER navigates on GPS). Text corrected. |
| GPT-07 | A log/disk error could kill the agent loop. | Write errors are counted (`log_write_errors`), never raised. |
| GPT-08 | A late mode confirmation counted as on time. | Late = `mode_change_unconfirmed, late=true`. |
| GPT-20 | MAVLink "unknown" values (255 sats, eph 65535) were used as numbers; the ground feed makes them null. | Same null mapping as the ground side. |
| GEM-12 | The 300 s attack latch survived disarm; the status didn't show it. | Cleared on disarm; `attack_latched_until` in the status. |
| SRS | `dry_run` defaulted to false; the SRS says true. | **Default is now dry-run.** Use `--live` to send. `--live` and `--dry-run` together is an error. |
| FR-67 | Ground and agent could use different ML models. | Both load the same `models/ares_ml.joblib`. Both statuses show `source`, `n_train` and the `sha256`. If ML is enabled and the file is missing, the agent refuses to start (exit 2); set `ml.enabled: false` to run on rules only. |
| NEW-04 | `policy.act_on_attack_with_link` existed but nothing read it. | Removed. |
| NEW-08 (found in the live test) | `link.py` let pymavlink take the FIRST heartbeat as the target. MAVProxy's own GCS heartbeat (sysid 255) arrives on the agent port too, so every live CIRCLE request failed with "no mode called CIRCLE" (it would have gone to sysid 255). The unit tests use a fake link, so they never saw it. | The target comes from the first AIRCRAFT heartbeat (GCS/gimbal/camera ignored), and modes are looked up by the aircraft's MAV_TYPE. Test: `tests/ares_agent/test_link_09.py`. |
| GEM-13 (first rejected, then confirmed live) | A send that failed still used up one of the 3 actions, so the 3 failures above blocked the agent for good (`max_actions_reached`). | A failed send no longer counts; the 15 s cooldown still applies, so there's no retry flood. |
| new input | The agent now also builds `baro_alt` from SCALED_PRESSURE, the same way the ground feed does. | |

## ML (`src/ares_ml`)
| ID | Problem | Fix |
|---|---|---|
| GPT-23 | The cold start ran from process start, so the take-off climb was scored. We saw 2 ML false alarms in every flight. | The cold start runs from becoming airborne (armed and above min alt) and resets on landing. |
| GPT-21/22 | A repeated or backward timestamp counted again and could grow the window forever. | Such records are ignored. |
| GPT-24 | A degenerate training set gave warn = 0, which leads to a division by zero. | `train_model` raises a ValueError. |
| GPT-25 | An open ML alert never closed after landing. | Emits RESOLVED ("no longer airborne") and resets. |

**No training was done or added** (team decision). One note for you, not fixed: the feature `|airspeed - groundspeed|` measures wind (see Yassin's V-1). In a 12 m/s wind the ML scored CRITICAL. The model is still trained on one 3.5 min calm flight (854 frames).

## Backend (`src/ares_backend`)
GPT-28: incident duration was counted from 1970, which inflated the risk score (seen live). GPT-27: severity now means the active severity, plus a new `peak_severity` field. GPT-26: an acknowledgement no longer carries over to a new episode. NEW-01: a RESOLVED event no longer overwrites the trigger evidence. NEW-02: the incident text comes from the newest episode. GPT-10: one detector failing no longer skips the other; failures are shown as dashboard warnings (NEW-05). GPT-11: a reset is locked against the pipeline cycle. GPT-12: events and episodes are read under one lock. GPT-13: the WebSocket can no longer lose an alert during the first snapshot. GPT-16: an invalid UTF-8 line is skipped, not the whole batch. GPT-29/30: string timestamps are normalised and NaN becomes null. GPT-32: the WebSocket rejects foreign origins. NEW-07: the code defaults are now 127.0.0.1 and no CORS (the YAML already said so).

The details, with file:line, are in `docs/handouts/2026-12-16/` and in the review files Saif keeps (TRIAGE / REVIEW_STATUS / SRS_CHECK).

## Update 17 Dec 2026 (after-tests)
Numbers: `docs/test-evidence/2026-12-16/BEFORE_AFTER.md`.
- **Live test 4 passed (FR-81).** GPS jump + VM2's network card really unplugged, agent `--live` with the beacon on. The agent logged `link_lost` 5.0 s after the cut and sent CIRCLE, and `mode_change_confirmed` came 0.02 s later. A second CIRCLE request in the same tick was `blocked_by: cooldown`, so only one command went out. The aircraft was in RTL (the mission had ended), so this is the RTL-on-spoofed-GPS case the agent exists for. NEW-08 is confirmed fixed live.
- GPT-23 measured: ML take-off false alarms went from 2 to 1 per flight (not 0; the remaining one is still in the climb).
- The ML wind note above still holds: score 10.9 against a limit of 0.633 in the 12 m/s wind, with no attack.
- VM1 python CPU peak went from about 61 % to 82-100 % of one core, and the average from 5.0 % to about 6 %. The measurement counts the agent and the test driver together, so the cause is not verified. Worth a look on your side.
