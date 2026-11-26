from __future__ import annotations

import pytest

from conftest import FakeMessage, gps_raw, global_position, heartbeat, vfr_hud
from course_monitor.telemetry import parse_update


def test_gps_raw_scaling_and_fields() -> None:
    update = parse_update(
        gps_raw(
            -35.363262,
            149.165237,
            fix_type=4,
            satellites=11,
            eph_cm=120,
            epv_cm=180,
            vel_cms=812,
            cog_cdeg=8745,
        )
    )
    assert update is not None
    assert update.msg_type == "GPS_RAW_INT"
    assert update.lat == pytest.approx(-35.363262)
    assert update.lon == pytest.approx(149.165237)
    assert update.altitude_m == pytest.approx(50.0)
    assert update.eph_m == pytest.approx(1.2)
    assert update.epv_m == pytest.approx(1.8)
    assert update.ground_speed_mps == pytest.approx(8.12)
    assert update.course_over_ground_deg == pytest.approx(87.45)
    assert update.fix_type == 4
    assert update.satellites == 11


def test_gps_raw_unknown_sentinels() -> None:
    message = FakeMessage(
        "GPS_RAW_INT",
        lat=0,
        lon=0,
        alt=0,
        eph=65535,
        epv=65535,
        vel=65535,
        cog=65535,
        fix_type=1,
        satellites_visible=255,
    )
    update = parse_update(message)
    assert update is not None
    assert update.eph_m is None
    assert update.epv_m is None
    assert update.ground_speed_mps is None
    assert update.course_over_ground_deg is None
    assert update.satellites is None
    assert update.fix_type == 1


def test_global_position_scaling() -> None:
    update = parse_update(global_position(-35.0, 149.0, vx_cms=300, vy_cms=400))
    assert update is not None
    assert update.msg_type == "GLOBAL_POSITION_INT"
    assert update.lat == pytest.approx(-35.0)
    assert update.lon == pytest.approx(149.0)
    assert update.altitude_m == pytest.approx(50.0)
    assert update.relative_altitude_m == pytest.approx(30.0)
    assert update.ground_speed_mps == pytest.approx(5.0)


def test_global_position_negative_velocity_preserved() -> None:
    update = parse_update(global_position(-35.0, 149.0, vx_cms=-300, vy_cms=-400))
    assert update is not None
    assert update.ground_speed_mps == pytest.approx(5.0)


def test_global_position_unknown_velocity_both_axes() -> None:
    update = parse_update(global_position(-35.0, 149.0, vx_cms=32767, vy_cms=32767))
    assert update is not None
    assert update.lat == pytest.approx(-35.0)
    assert update.lon == pytest.approx(149.0)
    assert update.altitude_m == pytest.approx(50.0)
    assert update.relative_altitude_m == pytest.approx(30.0)
    assert update.ground_speed_mps is None


@pytest.mark.parametrize(
    ("vx_cms", "vy_cms"),
    [(300, 32767), (32767, 400)],
    ids=["vy-unknown", "vx-unknown"],
)
def test_global_position_mixed_unknown_velocity_axis(vx_cms: int, vy_cms: int) -> None:
    update = parse_update(
        global_position(-35.0, 149.0, vx_cms=vx_cms, vy_cms=vy_cms)
    )
    assert update is not None
    assert update.ground_speed_mps is None


def test_vfr_hud_ground_speed() -> None:
    update = parse_update(vfr_hud(12.5))
    assert update is not None
    assert update.msg_type == "VFR_HUD"
    assert update.ground_speed_mps == pytest.approx(12.5)
    assert update.altitude_m == pytest.approx(50.0)


def test_heartbeat_armed() -> None:
    update = parse_update(heartbeat(base_mode=128))
    assert update is not None
    assert update.msg_type == "HEARTBEAT"
    assert update.armed is True
    update = parse_update(heartbeat(base_mode=0))
    assert update is not None
    assert update.armed is False


def test_unknown_message_type_is_ignored() -> None:
    assert parse_update(FakeMessage("ATTITUDE", roll=0.0)) is None
