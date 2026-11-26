from __future__ import annotations

from pathlib import Path

import pytest

from course_monitor.config import ConfigError, load_config, load_course, load_qgc_waypoints

WPL = "\t".join

HEADER = "QGC WPL 110"


def wpl_line(seq, cmd, lat, lon, alt=60.0, current=0, frame=3):
    return "\t".join(str(x) for x in (seq, current, frame, cmd, 0, 0, 0, 0, lat, lon, alt, 1))


def write_mission(path: Path, lines: list[str], header: str = HEADER) -> Path:
    path.write_text("\n".join([header, *lines]) + "\n", encoding="utf-8")
    return path


def test_qgc_waypoints_become_a_course(tmp_path) -> None:
    path = write_mission(tmp_path / "m.waypoints", [
        wpl_line(0, 16, -35.363262, 149.165237, 584, current=1, frame=0),   # HOME
        wpl_line(1, 22, -35.363262, 149.165237, 60),                         # TAKEOFF at home: merged
        wpl_line(2, 16, -35.362000, 149.164500),
        wpl_line(3, 16, -35.362000, 149.168000),
        wpl_line(4, 183, 0, 0, 0),                                           # DO_SET_SERVO: not navigation
        wpl_line(5, 20, 0, 0, 0),                                            # RTL has no position
    ])
    course = load_course(path)
    assert [w.name for w in course.waypoints] == ["HOME", "WP2", "WP3"]
    assert course.waypoints[1].lat == pytest.approx(-35.362)
    assert course.name == "m"


def test_qgc_loader_accepts_spaces_and_blank_lines(tmp_path) -> None:
    path = write_mission(tmp_path / "m.wp", [
        wpl_line(0, 16, 1.0, 2.0).replace("\t", " "), "", wpl_line(1, 16, 1.001, 2.0).replace("\t", " ")])
    assert len(load_qgc_waypoints(path).waypoints) == 2


@pytest.mark.parametrize("lines, header, message", [
    ([], "not a mission", "not a QGC WPL file"),
    ([wpl_line(0, 16, 1.0, 2.0)], HEADER, "at least two"),
    (["1\t0\t3\t16"], HEADER, "expected 12 fields"),
    ([wpl_line(0, 16, 1.0, 2.0), wpl_line(1, 16, 95.0, 2.0)], HEADER, "invalid coordinate"),
    ([wpl_line(0, 16, "x", 2.0), wpl_line(1, 16, 1.0, 2.0)], HEADER, "could not convert"),
])
def test_qgc_loader_errors_are_clear(tmp_path, lines, header, message) -> None:
    path = write_mission(tmp_path / "bad.waypoints", lines, header)
    with pytest.raises(ConfigError, match=message):
        load_course(path)


def test_course_file_in_config_may_be_a_waypoints_file(tmp_path) -> None:
    write_mission(tmp_path / "mission.waypoints", [
        wpl_line(0, 16, -35.363262, 149.165237), wpl_line(1, 16, -35.362, 149.1645)])
    (tmp_path / "monitor.yaml").write_text(
        "course:\n  file: mission.waypoints\nmap:\n  auto_open: false\n", encoding="utf-8")
    config = load_config(tmp_path / "monitor.yaml")
    assert [w.name for w in config.course.waypoints] == ["HOME", "WP1"]


def test_new_threshold_and_feed_settings(tmp_path) -> None:
    write_mission(tmp_path / "m.waypoints", [wpl_line(0, 16, 1.0, 2.0), wpl_line(1, 16, 1.001, 2.0)])
    (tmp_path / "monitor.yaml").write_text(
        "course:\n  file: m.waypoints\n"
        "thresholds:\n  corner_radius_m: 120\n  corner_allowance_m: 35\n  link_loss_after_s: 4\n  alert_only_when_armed: true\n"
        "feed:\n  enabled: false\n  alert_history: 10\n",
        encoding="utf-8")
    config = load_config(tmp_path / "monitor.yaml")
    assert config.thresholds.corner_radius_m == 120.0
    assert config.thresholds.corner_allowance_m == 35.0
    assert config.thresholds.link_loss_after_s == 4.0
    assert config.thresholds.alert_only_when_armed is True
    assert config.feed.enabled is False and config.feed.alert_history == 10


@pytest.mark.parametrize("snippet, message", [
    ("thresholds:\n  corner_allowance_m: -1\n", "corner_allowance_m must be at least"),
    ("thresholds:\n  link_loss_after_s: 0\n", "greater than"),
    ("feed:\n  enabled: maybe\n", "true or false"),
    ("feed:\n  speed: 3\n", "unknown key"),
])
def test_new_settings_are_validated(tmp_path, snippet, message) -> None:
    write_mission(tmp_path / "m.waypoints", [wpl_line(0, 16, 1.0, 2.0), wpl_line(1, 16, 1.001, 2.0)])
    (tmp_path / "monitor.yaml").write_text("course:\n  file: m.waypoints\n" + snippet, encoding="utf-8")
    with pytest.raises(ConfigError, match=message):
        load_config(tmp_path / "monitor.yaml")


def test_shipped_example_configs_load() -> None:
    root = Path(__file__).resolve().parents[1] / "examples"
    for name in ("monitor.yaml", "monitor.dev.yaml", "monitor.sitl.yaml", "monitor.vm.yaml"):
        config = load_config(root / name)
        assert len(config.course.waypoints) >= 2, name
