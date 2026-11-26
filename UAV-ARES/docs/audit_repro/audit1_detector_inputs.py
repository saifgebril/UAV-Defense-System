import sys, math, json, tempfile
from pathlib import Path
ROOT = Path(sys.argv[1]); sys.path.insert(0, str(ROOT / 'src')); sys.path.insert(0, str(ROOT / 'tests' / 'ares_backend'))
from ares_backend.adapters import DetectorAdapter
DET = ROOT / 'vendor' / 'ares_anomaly_detector' / 'src'

def row(t, **over):
    lat = -35.363262 + t * 22.0 / 111320.0
    r = dict(relative_time_sec=t, timestamp=1.8e9 + t, raw_lat=lat, raw_lon=149.165237, lat=lat, lon=149.165237,
             alt_relative=60.0, airspeed=22.0, groundspeed_fused=22.0, flight_mode='AUTO', is_armed=1,
             gps_fix_type=3, satellites_visible=10, eph=1.0, raw_alt=100.0, alt_msl=100.0)
    r.update(over); return r

def run(label, **over):
    d = DetectorAdapter(DET, 'plane')
    rules = []
    for i in range(96):                        # 12 s clean (covers the 10 s cold start), then 12 s of the case
        t = i * 0.25
        rec = row(t) if t < 12 else row(t, **over)
        rules += [(a['rule_id'], a['severity'], a['state']) for a in d.process(rec) if a['state'] == 'TRIGGERED']
    st = d.status()
    print(f"{label:58s} triggered={sorted(set(r[0]+':'+r[1] for r in rules)) or 'none'}  frame_errors={st['frame_errors']} {('('+st['last_frame_error'][:60]+')') if st['last_frame_error'] else ''}")

print('--- E1 detector with degraded / missing GPS inputs')
run('control: healthy')
run('fix=1, sats=3 (numbers present)', gps_fix_type=1, satellites_visible=3)
run('fix=None, sats=None (unknown, as the monitor writes)', gps_fix_type=None, satellites_visible=None)
run('lat/lon/raw_lat/raw_lon = None (position unknown)', lat=None, lon=None, raw_lat=None, raw_lon=None, gps_fix_type=1, satellites_visible=3)
run('raw GPS = (0,0) with fix=1,sats=0 (if the autopilot sends 0/0)', raw_lat=0.0, raw_lon=0.0, gps_fix_type=1, satellites_visible=0)
run('timestamp NaN in relative_time_sec', relative_time_sec=float('nan'))
