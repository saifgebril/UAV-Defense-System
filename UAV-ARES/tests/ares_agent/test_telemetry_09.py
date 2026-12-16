"""Onboard record builder: same attitude and baro_alt as the ground feed for the same messages."""
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
pytest.importorskip("pymavlink")
from pymavlink.dialects.v20 import ardupilotmega as m  # noqa: E402

from ares_agent.telemetry import RecordBuilder, pressure_altitude_m  # noqa: E402
from course_monitor.feed import TelemetryFeed  # noqa: E402
from course_monitor.feed import pressure_altitude_m as ground_altitude  # noqa: E402


def _sequence():
    gps = m.MAVLink_gps_raw_int_message(0, 3, 300000000, 300000000, 100000, 100, 100, 1500, 0, 10)
    yield m.MAVLink_heartbeat_message(1, 3, 129, 10, 4, 3)
    yield gps
    yield m.MAVLink_vfr_hud_message(20.0, 21.0, 90, 60, 100.0, 0.0)
    yield m.MAVLink_attitude_message(0, 0.1, -0.05, 4.0, 0, 0, 0)
    yield m.MAVLink_global_position_int_message(0, 300000000, 300000000, 100000, 50000, 1500, 0, 0, 9000)
    yield m.MAVLink_scaled_pressure_message(0, 1000.0, 0.0, 0)
    yield m.MAVLink_global_position_int_message(0, 300000000, 300000000, 100000, 50000, 1500, 0, 0, 9000)
    yield m.MAVLink_scaled_pressure_message(0, 990.0, 0.0, 0)
    yield m.MAVLink_global_position_int_message(0, 300000000, 300000000, 9000000, 50000, 1500, 0, 0, 9000)
    yield m.MAVLink_scaled_pressure_message(0, 0.0, 0.0, 0)
    yield m.MAVLink_global_position_int_message(0, 300000000, 300000000, 9000000, 50000, 1500, 0, 0, 9000)


def test_ground_and_onboard_records_agree_on_attitude_and_baro():
    ground, onboard = TelemetryFeed(None), RecordBuilder()
    pairs = []
    for msg in _sequence():
        rec_air = onboard.update(msg, 1.0)
        if ground.update(msg):
            pairs.append((ground.build_record(), rec_air))
    assert len(pairs) == 4 and all(a is not None for _, a in pairs)
    for g, a in pairs:
        for key in ("roll_deg", "pitch_deg", "yaw_deg", "baro_alt", "alt_msl"):
            assert g[key] == a[key], key
    assert pairs[0][1]["baro_alt"] is None
    assert pairs[1][1]["baro_alt"] == 100.0                        # calibrated once, against alt_msl 100 m
    assert pairs[2][1]["baro_alt"] == round(100.0 + pressure_altitude_m(990.0) - pressure_altitude_m(1000.0), 2)
    assert pairs[3][1]["baro_alt"] == pairs[2][1]["baro_alt"]      # spoofed altitude does not re-zero it, bad pressure ignored


def test_agent_baro_waits_for_a_3d_fix_and_a_real_position():
    from pymavlink.dialects.v20 import ardupilotmega as m
    from ares_agent.telemetry import RecordBuilder
    b = RecordBuilder()
    b.update(m.MAVLink_gps_raw_int_message(0, 1, 0, 0, 0, 100, 100, 0, 0, 0), 1.0)
    b.update(m.MAVLink_global_position_int_message(0, 0, 0, 0, 0, 0, 0, 0, 0), 1.0)
    b.update(m.MAVLink_scaled_pressure_message(0, 1000.0, 0.0, 0), 1.1)
    assert b.baro_offset is None
    b.update(m.MAVLink_gps_raw_int_message(0, 3, -353600000, 1491600000, 584000, 100, 100, 0, 0, 10), 2.0)
    b.update(m.MAVLink_global_position_int_message(0, -353600000, 1491600000, 584000, 0, 0, 0, 0, 0), 2.0)
    b.update(m.MAVLink_scaled_pressure_message(0, 1000.0, 0.0, 0), 2.1)
    assert b.state["baro_alt"] == 584.0


def test_both_pressure_formulas_are_identical():
    for hpa in (800.0, 1000.0, 1013.25, 1030.0):
        assert pressure_altitude_m(hpa) == ground_altitude(hpa)
    assert pressure_altitude_m(1013.25) == pytest.approx(0.0)