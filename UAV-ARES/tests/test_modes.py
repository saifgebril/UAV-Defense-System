from __future__ import annotations

import importlib.util
import logging
import sys
from pathlib import Path

import yaml

from conftest import FakeClock, make_config, PACKAGE_ROOT, feed, gps_raw, global_position, north_offset_lat, vfr_hud
from course_monitor.config import load_config
from course_monitor.monitor import CourseMonitor
from course_monitor.models import MonitorStatus


def make_monitor(tmp_path, clock: FakeClock, **kwargs) -> CourseMonitor:
    return CourseMonitor(
        make_config(tmp_path, **kwargs),
        clock=clock.monotonic,
        wall_clock=clock.wall,
    )

EXAMPLES = PACKAGE_ROOT / "examples"
SIMULATE_PATH = PACKAGE_ROOT / "tools" / "simulate_udp.py"

DEV_CONFIG = EXAMPLES / "monitor.dev.yaml"
SITL_CONFIG = EXAMPLES / "monitor.sitl.yaml"
LEGACY_CONFIG = EXAMPLES / "monitor.yaml"


def parse_endpoint(connection: str) -> tuple[str, str, int]:
    scheme, rest = connection.split(":", 1)
    host, port = rest.rsplit(":", 1)
    return scheme, host, int(port)


def map_state_path(output: Path) -> Path:
    return output.with_name(output.stem + "_state.json")


def load_simulate_udp():
    spec = importlib.util.spec_from_file_location("simulate_udp_under_test", SIMULATE_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    try:
        spec.loader.exec_module(module)
    finally:
        sys.modules.pop(spec.name, None)
    return module


def write_yaml(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump(data, sort_keys=False), encoding="utf-8")


def minimal_config(**telemetry) -> dict:
    return {
        "telemetry": dict(telemetry),
        "course": {
            "name": "inline",
            "waypoints": [
                {"name": "A", "lat": 0.0, "lon": 0.0},
                {"name": "B", "lat": 0.0, "lon": 0.01},
            ],
        },
        "map": {"output": "map/course_map.html", "auto_open": False},
    }


def test_development_config_endpoint_and_identity() -> None:
    config = load_config(DEV_CONFIG)
    scheme, host, port = parse_endpoint(config.telemetry.connection)
    assert scheme == "udpin"
    assert host == "127.0.0.1"
    assert port == 14561
    assert config.telemetry.system_id == 2


def test_sitl_config_endpoint_and_identity() -> None:
    config = load_config(SITL_CONFIG)
    scheme, host, port = parse_endpoint(config.telemetry.connection)
    assert scheme == "udpin"
    assert host == "127.0.0.1"
    assert port == 14551
    assert config.telemetry.system_id == 1


def test_mode_ports_differ_and_bind_loopback() -> None:
    dev = load_config(DEV_CONFIG)
    sitl = load_config(SITL_CONFIG)
    _, dev_host, dev_port = parse_endpoint(dev.telemetry.connection)
    _, sitl_host, sitl_port = parse_endpoint(sitl.telemetry.connection)
    assert dev_port != sitl_port
    assert dev_host == sitl_host == "127.0.0.1"
    assert dev_host != "0.0.0.0"
    assert dev.telemetry.system_id != sitl.telemetry.system_id


def test_mode_log_and_map_outputs_do_not_collide() -> None:
    dev = load_config(DEV_CONFIG)
    sitl = load_config(SITL_CONFIG)

    assert dev.telemetry.log_dir is not None
    assert sitl.telemetry.log_dir is not None
    assert dev.telemetry.log_dir != sitl.telemetry.log_dir
    assert dev.map.output != sitl.map.output
    assert map_state_path(dev.map.output) != map_state_path(sitl.map.output)

    assert dev.telemetry.log_dir.name == "logs"
    assert sitl.telemetry.log_dir.name == "logs"
    assert dev.telemetry.log_dir.parent.name == "development"
    assert sitl.telemetry.log_dir.parent.name == "sitl"
    assert dev.map.output.parent.name == "map"
    assert sitl.map.output.parent.name == "map"
    assert dev.map.output.parent.parent.name == "development"
    assert sitl.map.output.parent.parent.name == "sitl"


def test_relative_log_dir_resolves_against_config_directory(tmp_path) -> None:
    config_path = tmp_path / "configs" / "monitor.yaml"
    write_yaml(
        config_path,
        minimal_config(connection="udpin:127.0.0.1:14561", log_dir="../logs/dev"),
    )
    config = load_config(config_path)
    assert config.telemetry.log_dir == (tmp_path / "logs" / "dev").resolve()


def test_absolute_log_dir_is_kept(tmp_path) -> None:
    absolute = (tmp_path / "absolute" / "logs").resolve()
    config_path = tmp_path / "monitor.yaml"
    write_yaml(config_path, minimal_config(log_dir=str(absolute)))
    config = load_config(config_path)
    assert config.telemetry.log_dir == absolute


def test_absent_log_dir_keeps_legacy_behavior(tmp_path, monkeypatch) -> None:
    config_path = tmp_path / "monitor.yaml"
    write_yaml(config_path, minimal_config())
    config = load_config(config_path)
    assert config.telemetry.log_dir is None

    monkeypatch.chdir(tmp_path)
    clock = lambda: 0.0
    monitor = CourseMonitor(config, clock=clock)
    try:
        legacy_dir = tmp_path / "results" / "logs"
        assert legacy_dir.is_dir()
        assert list(legacy_dir.glob("telemetry_*.csv"))
        assert not (tmp_path / "map").exists()
    finally:
        monitor._storage.close()


def test_configured_log_dir_is_used_by_monitor(tmp_path, monkeypatch) -> None:
    target = tmp_path / "logs" / "development"
    config_path = tmp_path / "monitor.yaml"
    write_yaml(config_path, minimal_config(log_dir=str(target)))
    config = load_config(config_path)

    monkeypatch.chdir(tmp_path)
    monitor = CourseMonitor(config, clock=lambda: 0.0)
    try:
        assert target.is_dir()
        assert list(target.glob("telemetry_*.csv"))
        assert not (tmp_path / "results").exists()
    finally:
        monitor._storage.close()


def test_legacy_config_remains_unchanged() -> None:
    config = load_config(LEGACY_CONFIG)
    assert config.telemetry.connection == "udpin:0.0.0.0:14551"
    assert config.telemetry.system_id == 1
    assert config.telemetry.log_dir is None
    assert config.map.output == (EXAMPLES / ".." / "results" / "course_map.html").resolve()


def test_sender_defaults_are_development() -> None:
    module = load_simulate_udp()
    args = module.build_parser().parse_args([])
    assert args.target == "udpout:127.0.0.1:14561"
    assert args.system_id == 2
    assert args.component_id == 1
    assert module.target_host(args.target) == "127.0.0.1"


def test_sender_cli_overrides_are_preserved() -> None:
    module = load_simulate_udp()
    args = module.build_parser().parse_args(
        [
            "--target",
            "udpout:127.0.0.1:14571",
            "--system-id",
            "9",
            "--component-id",
            "7",
        ]
    )
    assert args.target == "udpout:127.0.0.1:14571"
    assert args.system_id == 9
    assert args.component_id == 7
    assert module.target_host(args.target) == "127.0.0.1"


def test_sender_target_host_accepts_pymavlink_forms() -> None:
    module = load_simulate_udp()
    assert module.target_host("udpout:10.0.0.5:14561") == "10.0.0.5"
    assert module.target_host("udp:10.0.0.5:14561") == "10.0.0.5"
    assert module.target_host("10.0.0.5:14561") == "10.0.0.5"
    assert module.target_host("garbage") is None


def test_matching_system_id_accepted(tmp_path, caplog) -> None:
    """Messages with a matching system ID are accepted."""
    caplog.set_level(logging.INFO, logger="course_monitor")
    clock = FakeClock()
    monitor = make_monitor(tmp_path, clock, system_id=1)
    feed(monitor, 0.0, 0.001, sysid=1, compid=1)
    monitor.ingest(global_position(0.0, 0.001, sysid=1, compid=1))
    view = monitor.snapshot()
    # Verify the GLOBAL_POSITION_INT message's lat/lon were processed and stored
    assert view.lat == 0.0 and view.lon == 0.001


def test_different_system_id_rejected(tmp_path, caplog) -> None:
    """Messages with a non-matching system ID are silently rejected."""
    caplog.set_level(logging.INFO, logger="course_monitor")
    clock = FakeClock()
    monitor = make_monitor(tmp_path, clock, system_id=1)
    feed(monitor, 0.0, 0.001, sysid=2, compid=1)
    monitor.ingest(global_position(0.0, 0.001, sysid=2, compid=1))
    view = monitor.snapshot()
    # Message was rejected at the system-ID filter
    assert view.status == MonitorStatus.NO_DATA
    # Verify the rejected message did not update the monitor's position
    assert view.lat is None and view.lon is None


def test_different_component_id_accepted_same_system(tmp_path, caplog) -> None:
    """Messages from a different component ID but the same system ID are accepted.

    This verifies the approved policy: system ID is the separation boundary;
    all component IDs belonging to the accepted system are allowed.
    """
    caplog.set_level(logging.INFO, logger="course_monitor")
    clock = FakeClock()
    monitor = make_monitor(tmp_path, clock, system_id=1)
    # GPS with component ID 5 (common for GPS peripherals) on system ID 1
    monitor.ingest(gps_raw(0.0, 0.001, fix_type=3, sysid=1, compid=5))
    monitor.ingest(global_position(0.0, 0.001, sysid=1, compid=5))
    view = monitor.snapshot()
    # Verify the valid position was actually processed and stored.
    # Component ID is not a filtering boundary; the message was not silently dropped.
    assert view.lat == 0.0 and view.lon == 0.001


def test_system_id_none_is_fail_open(tmp_path, caplog) -> None:
    """When system_id is None, all messages are accepted regardless of source system ID."""
    caplog.set_level(logging.INFO, logger="course_monitor")
    clock = FakeClock()
    monitor = make_monitor(tmp_path, clock, system_id=None)
    # Ingest a valid GPS_RAW_INT message to establish fix quality.
    monitor.ingest(gps_raw(35.0, 149.0, sysid=1, compid=1))
    # Ingest a valid GLOBAL_POSITION_INT message with a different system ID.
    monitor.ingest(global_position(-35.0, 149.0, sysid=99, compid=1))
    # Fail-open: message accepted even with very different system ID,
    # and the position is stored because GPS fix quality has been established.
    view = monitor.snapshot()
    # Verify the position stored is from the last accepted message: -35.0, 149.0
    assert view.lat == -35.0 and view.lon == 149.0


def test_message_without_get_src_system_follows_fail_open(tmp_path, caplog) -> None:
    """A message object without a get_srcSystem() method follows fail-open behavior."""
    caplog.set_level(logging.INFO, logger="course_monitor")
    clock = FakeClock()
    monitor = make_monitor(tmp_path, clock, system_id=1)
    # First ingest a normal valid GPS_RAW_INT message to establish fix quality.
    monitor.ingest(gps_raw(35.0, 149.0, sysid=1, compid=1))
    # Then ingest a custom GLOBAL_POSITION_INT message that lacks get_srcSystem()
    # but otherwise has all fields that parse_update() expects.
    msg = type("Msg", (), {
        "get_type": lambda self: "GLOBAL_POSITION_INT",
        "lat": 350000000,       # int representing lat*1e7 (35.0)
        "lon": 1490000000,      # int representing lon*1e7 (149.0)
        "vx": 800,              # cm/s ground speed (not INT16_MAX sentinel)
        "vy": 0,                # cm/s cross speed
        "alt": 50000,           # mm altitude
        "relative_alt": 30000,  # mm relative altitude
    })()
    # Should accept (fail-open) since get_srcSystem is not available
    monitor.ingest(msg)
    view = monitor.snapshot()
    # Verify the custom message's expected latitude and longitude are stored
    assert view.lat == 35.0 and view.lon == 149.0


def test_get_src_system_raises_follows_fail_open(tmp_path, caplog) -> None:
    """A message whose get_srcSystem() raises an exception follows fail-open behavior."""
    caplog.set_level(logging.INFO, logger="course_monitor")
    clock = FakeClock()
    monitor = make_monitor(tmp_path, clock, system_id=1)
    # First ingest a normal valid GPS_RAW_INT message to establish fix quality.
    monitor.ingest(gps_raw(35.0, 149.0, sysid=1, compid=1))
    # Then ingest a custom GLOBAL_POSITION_INT message that has a
    # get_srcSystem() method that raises RuntimeError, but otherwise has
    # all valid fields that parse_update() expects.
    msg = type("Msg", (), {
        "get_type": lambda self: "GLOBAL_POSITION_INT",
        "lat": 350000000,       # int representing lat*1e7 (35.0)
        "lon": 1490000000,      # int representing lon*1e7 (149.0)
        "vx": 800,              # cm/s ground speed (not INT16_MAX sentinel)
        "vy": 0,                # cm/s cross speed
        "alt": 50000,           # mm altitude
        "relative_alt": 30000,  # mm relative altitude
        "get_srcSystem": lambda self: (_ for _ in ()).throw(RuntimeError("simulated error"))
    })()
    # Should accept (fail-open) since the exception is caught
    monitor.ingest(msg)
    view = monitor.snapshot()
    # Verify the custom message's expected latitude and longitude are stored
    assert view.lat == 35.0 and view.lon == 149.0