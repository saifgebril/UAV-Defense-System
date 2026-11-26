import sys
from pathlib import Path
ROOT = Path(sys.argv[1]); sys.path.insert(0, str(ROOT / 'src'))
import logging; logging.disable(logging.CRITICAL)
from ares_backend.adapters import DetectorAdapter
d = DetectorAdapter(ROOT / 'vendor' / 'ares_anomaly_detector' / 'src', 'plane')
trig = []
for i in range(120):
    t = i * 0.25; lat = -35.363262 + t * 22.0 / 111320.0
    frozen = t >= 12                                   # raw GPS stops updating at t=12 s; fused position keeps moving
    rawlat = -35.363262 + 12 * 22.0 / 111320.0 if frozen else lat
    rec = dict(relative_time_sec=t, timestamp=1.8e9 + t, raw_lat=rawlat, raw_lon=149.165237, lat=lat, lon=149.165237, alt_relative=60.0,
               airspeed=22.0, groundspeed_fused=22.0, flight_mode='AUTO', is_armed=1, gps_fix_type=3, satellites_visible=10, eph=1.0,
               raw_alt=100.0, alt_msl=100.0, raw_gps_age_s=(t - 12) if frozen else 0.05)
    trig += [(round(t, 1), a['rule_id'], a['severity'], a['description'][:60]) for a in d.process(rec) if a['state'] == 'TRIGGERED']
print('   alerts when raw GPS goes stale:', trig or 'none')
