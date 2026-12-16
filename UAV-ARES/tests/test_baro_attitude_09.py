"""Ground feed: attitude and a once-calibrated barometer, so rules R7 and R4 get real inputs."""
from __future__ import annotations

import math

import pytest

from conftest import FakeMessage, global_position, gps_raw, heartbeat, vfr_hud
from course_monitor.feed import TelemetryFeed, pressure_altitude_m
from course_monitor.sources import DEFAULT_MESSAGE_TYPES


def plane_hb():
    msg = heartbeat()
    msg.type = 1
    return msg


def attitude(roll=0.1, pitch=-0.05, yaw=-0.5):
    return FakeMessage("ATTITUDE", roll=roll, pitch=pitch, yaw=yaw)


def pressure(hpa):
    return FakeMessage("SCALED_PRESSURE", press_abs=hpa)


def started_feed():
    f = TelemetryFeed(None)
    for m in (plane_hb(), gps_raw(-35.36, 149.16, alt_mm=100000), vfr_hud(20.0)):
        f.update(m)
    return f


def record(f, alt_mm):
    assert f.update(global_position(-35.36, 149.16, alt_mm=alt_mm)) is True
    return f.build_record()


def test_new_messages_are_subscribed():
    assert "ATTITUDE" in DEFAULT_MESSAGE_TYPES and "SCALED_PRESSURE" in DEFAULT_MESSAGE_TYPES


def test_attitude_fields_and_unknown_defaults():
    f = started_feed()
    rec = record(f, 100000)
    assert rec["roll_deg"] is None and rec["pitch_deg"] is None and rec["yaw_deg"] is None and rec["baro_alt"] is None
    f.update(attitude())
    rec = record(f, 100000)
    assert rec["roll_deg"] == round(math.degrees(0.1), 2) and rec["pitch_deg"] == round(math.degrees(-0.05), 2)
    assert rec["yaw_deg"] == round((math.degrees(-0.5) + 360.0) % 360.0, 2)


def test_baro_is_calibrated_once_and_never_rezeroed():
    f = started_feed()
    f.update(pressure(1000.0))                                   # no alt_msl known yet: cannot calibrate
    assert record(f, 100000)["baro_alt"] is None
    f.update(pressure(1000.0))
    assert record(f, 100000)["baro_alt"] == 100.0                # calibrated to alt_msl 100 m
    f.update(pressure(995.0))
    expected = round(100.0 + pressure_altitude_m(995.0) - pressure_altitude_m(1000.0), 2)
    assert record(f, 100000)["baro_alt"] == expected
    record(f, 5_000_000)                                         # a spoofed GPS altitude must not leak into the baro
    f.update(pressure(995.0))
    assert record(f, 5_000_000)["baro_alt"] == expected


def test_baro_waits_for_a_3d_fix_and_a_real_position():
    # Live SITL bug: before the GPS fix the autopilot reports alt_msl 0 at lat/lon 0; calibrating then
    # made the baro read ~0 m against a GPS altitude of 584 m, and R4 fired for the whole flight.
    f = TelemetryFeed(None)
    for m in (plane_hb(), gps_raw(0.0, 0.0, fix_type=1), vfr_hud(0.0)):
        f.update(m)
    f.update(global_position(0.0, 0.0, alt_mm=0))
    f.update(pressure(1000.0))
    assert f.build_record()["baro_alt"] is None                  # no fix yet: not calibrated
    f.update(gps_raw(-35.36, 149.16, fix_type=3, alt_mm=584000))
    f.update(global_position(-35.36, 149.16, alt_mm=140))         # SITL: fix + position, EKF altitude not set yet
    f.update(pressure(1000.0))
    assert f.build_record()["baro_alt"] is None                  # EKF 0.14 m vs GPS 584 m: not calibrated
    f.update(global_position(-35.36, 149.16, alt_mm=584130))
    f.update(pressure(1000.0))
    assert f.build_record()["baro_alt"] == 584.13                # calibrated on the real field elevation


@pytest.mark.parametrize("bad", [0.0, -5.0, float("nan"), float("inf")])
def test_bad_pressure_is_ignored(bad):
    f = started_feed()
    record(f, 100000)
    f.update(pressure(1000.0))
    good = record(f, 100000)["baro_alt"]
    f.update(pressure(bad))
    assert record(f, 100000)["baro_alt"] == good