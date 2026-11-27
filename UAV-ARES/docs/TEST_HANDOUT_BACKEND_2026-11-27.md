# Backend and monitor test handout (2026-11-27)

Scope: `src/ares_backend`, `src/course_monitor`, detector and impact adapters. Stress, fuzz and a fresh end-to-end run on the 4 real flights.
No project file was changed; tests ran on scratch copies. Items already in `FULL_CODE_AUDIT.md` are not repeated unless worse.
Baseline: `python run_tests.py` -> ALL 6 SUITES PASSED (16 + 15 + 75 + 145 + 22 + checksums).

## 1. Full chain, 4 real flights (fresh run)

| Flight | Result |
|---|---|
| normal | 0 incidents (no false alarm), 0 frame errors |
| sc01 step jump | R1, R5, R6 CRITICAL, later RESOLVED; acknowledging a CRITICAL rejected (HTTP 409) |
| sc01b slow drift | R6 WARNING |
| sc02 GPS degradation | R3 CRITICAL; acknowledge rejected (409) |

Detector and mission impact loaded in every run; `input_gaps` shows only the known R4 proxy note.

## 2. NEW defects

| ID | Sev | Problem | Repro | Fix |
|---|---|---|---|---|
| N-02 | **High** | One old alert plus ~520 later episodes: `gui_api.py:217` does `episodes[-1]` on an empty list (episodes capped at 500, events at 2,000) -> IndexError -> **`/api/v1/snapshot` returns 500 for every client, permanently**, while `/api/status` still looks healthy. Source-confirmed. | `_stress/evict.py` | `ref = active[-1] if active else (episodes[-1] if episodes else events[-1])`; make the two caps consistent |
| N-05 | Med-High | Same permanent 500 from many malformed fields (10 of 19 modes: severity as int, rule_id as list, metrics as string, huge/inf timestamp, alert_id dict, ...). Wider than B-02. Some also drop the event while `last_error` returns to None. | `_stress/hostile.py` | validate and coerce in `pipeline._handle_alert`; try/except per incident in `gui_api.incidents`; keep `last_error` sticky |
| N-01 | High (Windows only) | Monitor exits (rc=1) if another process holds `latest_telemetry.json` open: `os.replace` PermissionError at `feed.py:59`, uncaught. Same risk for disk full and `latest_alerts.json`. Monday's VM is Linux, so lower risk there. | `_stress/lock.py` | catch OSError in `_write_atomic` and `alerts._write_latest`; guard `run_source` |
| N-06 | Med | Two `telemetry_feed_*` files with alternating mtimes: store and detector reset on every flip (20 resets in 10 s), alert history wiped. A stale second monitor or a backup tool can cause it. | `_stress/feed6` | stay on the current file until a newer filename appears; debounce |
| N-07 | Med | File replaced by a larger one with the same name is not detected (only `size < offset` is checked): first ~294 records skipped, nothing flagged. Worse than B-10. | `_stress/rotate.py` | detect inode, mtime or first-line change |
| N-03 | Med | Backend will not start if `operator_actions.jsonl` ends in a torn multi-byte character (strict UTF-8 read; only JSON errors caught) | append a cut Arabic byte pair, start `main.py` | `errors="replace"` in `OperatorLog._load`; count the line as skipped |
| N-04 | Med | After a damaged audit line, a new incident gets a duplicate id (`len(registry)+1`), so acks and decisions attach to the wrong incident. `skipped_lines` never shown. | corrupt one registration line, restart | use `max(existing)+1`; expose `skipped_lines` in `/api/status` |
| N-08 | Med | Replay with a time gap in the tlog runs in 0.5 s virtual steps: an 86,400 s gap wrote 31 MB jsonl and ran >110 s, unbounded | `_stress/mkt.py` | jump over gaps in `ReplaySource.recv`; reject implausible timestamps |
| N-09 | Low | No size limits: a 150 MB line without newline raised RSS 51 -> 197 MB; a 100 MB POST is fully read before the 422 | `_stress/hugeline.py` | cap `_partial`; ASGI body limit; require minimum fields in `set_telemetry` |
| N-10 | Low | 2,000-event snapshot = 801 KB; with 40 pollers p50 339 ms (~32 MB/s). `GET` writes incident registrations to disk | `_stress/conc.py` | cap `member_events` per incident; cache snapshot ~250 ms |

## 3. Passed (with numbers)
- 40k-record feed: all ingested in <6 s; snapshot 14-30 ms, 20 KB flat; RSS 55 MB, no creep.
- Alert flood of 60k: capped at 2,000 events and 500 episodes; snapshot 801 KB, flat.
- Tail lag: 400 records/s for 20 s with 40 pollers: max lag 40 records (0.1 s).
- 40 clients polling at 1 s plus 10 churning WebSocket clients: 800 polls, 0 errors, p50 339 ms (large snapshot) or 27 ms (small); RSS plateaus.
- 300 aborted WebSockets and 1 MB garbage frames: server stays up, no leak found.
- Hostile feed lines (bad UTF-8, NaN, 5000-digit ints, 100,000-deep nesting, NULs, CRLF): no crash, bad lines counted.
- API: bad ids, wrong types, missing body, text/plain, CRITICAL ack and decision all rejected correctly; no log injection.
- Restart: acknowledgement and APPROVED decision restored from the audit log.

## 4. Priority before Monday
1. N-02 one-line guard and N-05 per-incident try/except (a single bad event must never blind the dashboard).
2. B-02 and B-03 from the earlier audit (same area, same fix).
3. N-06 and N-07 if time (feed-file handling).
4. N-03 and N-04 (audit-log robustness).
Everything else can wait until after the demo.

## 5. Not verified
- Real UDP/MAVLink live path, live clock jumps (NTP step, DST: `relative_time_sec` could go negative; code reading only), corrupt tlog bytes.
- Multi-day soak (extrapolated from the caps), CPU percentage (only latency and RSS measured), Linux behaviour.
- The SITL flight itself and whether ArduPilot sends 0/0 raw GPS without a fix (D-03): both need the VMs.
- The test scripts live in the scratchpad (`copyA\_stress\`); they are not in the repo.
