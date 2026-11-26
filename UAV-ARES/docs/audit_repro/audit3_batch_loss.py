import sys, json, tempfile, logging
from pathlib import Path
ROOT = Path(sys.argv[1]); sys.path.insert(0, str(ROOT / 'src')); sys.path.insert(0, str(ROOT / 'tests' / 'ares_backend'))
logging.disable(logging.CRITICAL)
exec(open(sys.argv[2]).read().split("print('--- E2")[0])   # reuse helpers (mk, ev)
from conftest import telemetry_record, write_jsonl
tmp, cfg, pipe, gui = mk()
write_jsonl(tmp / 'logs' / 'telemetry_feed_20260101_000000.jsonl', [telemetry_record(0.0)])
write_jsonl(tmp / 'logs' / 'alerts_20260101_000000.jsonl', [
    ev('A', 'TRIGGERED', 'M1_COURSE_DEVIATION', 'WARNING', 1.0),
    ev('B', 'TRIGGERED', 'M2_GPS_STALE', 'WARNING', 2.0),
    ev('B', 'ACTIVE', 'M2_GPS_STALE', ['bad'], 3.0),      # second event of an existing alert with an unhashable severity
    ev('C', 'TRIGGERED', 'M4_LINK_LOSS', 'CRITICAL', 4.0)])
try: pipe.step(); print('step ok')
except Exception as e: print('step() raised', type(e).__name__, '-', str(e)[:60])
print('stored after step 1:', [(e['alert_id'], e['state']) for e in pipe.store.events_since(0)])
pipe.step()
print('stored after step 2:', [(e['alert_id'], e['state']) for e in pipe.store.events_since(0)], '| bad_lines', pipe._alerts.bad_lines)
