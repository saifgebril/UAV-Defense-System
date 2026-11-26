import sys, json, tempfile, os, logging
from pathlib import Path
ROOT = Path(sys.argv[1]); sys.path.insert(0, str(ROOT / 'src')); sys.path.insert(0, str(ROOT / 'tests' / 'ares_backend')); sys.path.insert(0, str(ROOT))
logging.disable(logging.CRITICAL)
from fastapi.testclient import TestClient
from ares_backend.app import create_app
from ares_backend.config import BackendConfig, PipelineConfig
from ares_backend.gui_api import GuiAdapter, OperatorLog
from ares_backend.store import StateStore
from conftest import make_pipeline, telemetry_record, write_jsonl
MISSION = ROOT / 'examples' / 'demo_course.waypoints'
def mk():
    tmp = Path(tempfile.mkdtemp()); (tmp / 'logs').mkdir()
    cfg = BackendConfig(feed_dir=tmp / 'logs', mission_file=MISSION, pipeline=PipelineConfig())
    pipe = make_pipeline(cfg); ops = OperatorLog(tmp / 'ops.jsonl')
    return tmp, cfg, pipe, GuiAdapter(pipe, ops)
def ev(aid, state, rule, sev, t, **kw):
    e = {"alert_id": aid, "timestamp": t, "flight_time_s": t, "state": state, "rule_id": rule, "rule_name": rule, "severity": sev,
         "confidence": .9, "description": "d", "telemetry_context": {"flight_mode": "AUTO", "is_armed": 1, "lat": -35.3, "lon": 149.1, "alt_rel_m": 60.0, "groundspeed_mps": 22.0},
         "metrics": {"observed_value": 1.0, "baseline_threshold": 0.5, "unit": "m", "consecutive_violations": 1}, "mitigation_hint": "", "source": "course_monitor"}
    e.update(kw); return e

print('--- E2 one malformed alert in a batch: are the later alerts lost?')
tmp, cfg, pipe, gui = mk()
write_jsonl(tmp / 'logs' / 'telemetry_feed_20260101_000000.jsonl', [telemetry_record(0.0)])
write_jsonl(tmp / 'logs' / 'alerts_20260101_000000.jsonl', [ev('A', 'TRIGGERED', 'M1_COURSE_DEVIATION', 'WARNING', 1.0), ev('B', 'TRIGGERED', 'M2_GPS_STALE', ['bad'], 2.0), ev('C', 'TRIGGERED', 'M4_LINK_LOSS', 'CRITICAL', 3.0)])
try: pipe.step(); print('   step() ok')
except Exception as e: print('   step() raised', type(e).__name__)
pipe.step()
print('   events in store after two steps:', [e['alert_id'] for e in pipe.store.events_since(0)], '(sent: A, B, C)')

print('--- E3 one NaN timestamp in an alert: does the dashboard API still answer?')
tmp, cfg, pipe, gui = mk()
client = TestClient(create_app(cfg, pipe, start_pipeline=False, gui_adapter=gui), raise_server_exceptions=False)
pipe.store.add_event(ev('A', 'TRIGGERED', 'M1_COURSE_DEVIATION', 'WARNING', 1.0))
print('   snapshot before:', client.get('/api/v1/snapshot').status_code)
pipe.store.add_event(ev('B', 'TRIGGERED', 'M2_GPS_STALE', 'WARNING', float('nan')))
print('   snapshot after a NaN timestamp:', client.get('/api/v1/snapshot').status_code, '| old /api/alerts:', client.get('/api/alerts').status_code)

print('--- E4 can another web page trigger actions? (server side only; the browser enforces CORS for reading, not for sending)')
tmp, cfg, pipe, gui = mk()
client = TestClient(create_app(cfg, pipe, start_pipeline=False, gui_adapter=gui))
pipe.store.add_event(ev('A', 'TRIGGERED', 'M1_COURSE_DEVIATION', 'WARNING', 1.0))
inc = client.get('/api/v1/snapshot').json()['incidents'][0]['incident_id']
evil = {'Origin': 'https://evil.example'}
r = client.post('/api/reset', headers=evil); print('   POST /api/reset from a foreign Origin ->', r.status_code, r.json())
pipe.store.add_event(ev('A', 'TRIGGERED', 'M1_COURSE_DEVIATION', 'WARNING', 1.0))
r = client.post(f'/api/v1/incidents/{inc}/acknowledge', content=json.dumps({'operator_id': 'attacker'}), headers={**evil, 'Content-Type': 'text/plain'})
print('   POST acknowledge as text/plain (a no-preflight "simple request") ->', r.status_code, (r.json().get('detail') if r.status_code != 200 else 'accepted: ' + r.json()['status']))

print('--- E5 event buffer: what happens to a long-running incident?')
tmp, cfg, pipe, gui = mk()
pipe.store.add_event(ev('L', 'TRIGGERED', 'R1_KINEMATIC', 'CRITICAL', 1000.0))
for i in range(2500): pipe.store.add_event(ev('L', 'ACTIVE', 'R1_KINEMATIC', 'CRITICAL', 1003.0 + 3 * i))
i0 = gui.incidents()[0]
print('   events sent: 2501 | member_events kept:', len(i0['member_events']), '| first member event state:', i0['member_events'][0]['state'], '| first_detected_utc:', i0['first_detected_utc'], '(true start 1000.0 =', '1970-01-01T00:16:40Z)')
import time; t0 = time.time(); snap = json.dumps(gui.snapshot()); print('   snapshot size for that incident: %d KB, built in %.0f ms (polled every second)' % (len(snap) // 1024, (time.time() - t0) * 1000))

print('--- E6 risk link term only reflects the M4 incident itself')
tmp, cfg, pipe, gui = mk()
pipe.store.set_telemetry(telemetry_record(0.0))
pipe.store.add_event(ev('M', 'TRIGGERED', 'M4_LINK_LOSS', 'CRITICAL', 100.0)); pipe.store.add_event(ev('W', 'TRIGGERED', 'M1_COURSE_DEVIATION', 'WARNING', 100.0))
for i in gui.incidents(): print('   ', i['rule_id'], 'C =', i['risk_assessment']['components']['C'])

print('--- E7 static files: can the dashboard route read project files outside gui/?')
import main as M
app, _ = M.build(M.parse_args([])); c = TestClient(app)
for p in ('/ui/%2e%2e/configs/backend.yaml', '/ui/..%2fmain.py', '/ui/../main.py', '/ui/src/dashboard/app.js'):
    print('   GET', p, '->', c.get(p).status_code)
