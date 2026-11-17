from __future__ import annotations

import json

import pytest
import yaml

from course_monitor.config import ConfigError, load_config, load_course


def write_yaml(path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump(data, sort_keys=False), encoding="utf-8")


def base_config(**overrides):
    data = {
        "telemetry": {
            "connection": "udpin:0.0.0.0:14551",
            "system_id": 1,
            "stale_after_s": 5.0,
            "min_fix_type": 3,
        },
        "course": {
            "name": "inline",
            "waypoints": [
                {"name": "A", "lat": 0.0, "lon": 0.0},
                {"name": "B", "lat": 0.0, "lon": 0.01},
            ],
        },
        "thresholds": {
            "cross_track_m": 30.0,
            "hysteresis_m": 2.0,
            "alert_repeat_s": 30.0,
            "alert_on_stale": True,
            "alert_on_invalid_fix": True,
        },
        "track": {"max_points": 2000, "min_spacing_m": 0.5},
        "map": {"output": "results/course_map.html", "refresh_s": 1.0, "auto_open": False},
        "status": {"interval_s": 1.0},
    }
    data.update(overrides)
    return data


def test_load_inline_config(tmp_path) -> None:
    config_path = tmp_path / "monitor.yaml"
    write_yaml(config_path, base_config())
    config = load_config(config_path)
    assert config.course.name == "inline"
    assert len(config.course.waypoints) == 2
    assert config.telemetry.connection == "udpin:0.0.0.0:14551"
    assert config.thresholds.cross_track_m == 30.0
    assert config.map.output == (tmp_path / "results" / "course_map.html").resolve()


def test_course_file_and_map_path_resolution(tmp_path) -> None:
    configs = tmp_path / "configs"
    course_path = tmp_path / "course.yaml"
    write_yaml(
        course_path,
        {
            "name": "from file",
            "waypoints": [
                {"name": "A", "lat": 1.0, "lon": 2.0},
                {"name": "B", "lat": 1.001, "lon": 2.001},
            ],
        },
    )
    data = base_config()
    data["course"] = {"file": "../course.yaml"}
    data["map"] = {"output": "../results/map.html", "auto_open": False}
    config_path = configs / "monitor.yaml"
    write_yaml(config_path, data)
    config = load_config(config_path)
    assert config.course.name == "from file"
    assert config.map.output == (tmp_path / "results" / "map.html").resolve()


def test_json_config_and_course(tmp_path) -> None:
    course_path = tmp_path / "course.json"
    course_path.write_text(
        json.dumps(
            {
                "name": "json course",
                "waypoints": [
                    {"lat": 1.0, "lon": 2.0},
                    {"lat": 1.001, "lon": 2.002},
                ],
            }
        ),
        encoding="utf-8",
    )
    config_path = tmp_path / "monitor.json"
    data = base_config()
    data["course"] = {"file": "course.json"}
    data["map"] = {"output": "results/map.html", "auto_open": False}
    config_path.write_text(json.dumps(data), encoding="utf-8")
    config = load_config(config_path)
    assert config.course.name == "json course"
    assert config.map.output == (tmp_path / "results" / "map.html").resolve()


def test_course_override(tmp_path) -> None:
    config_path = tmp_path / "monitor.yaml"
    write_yaml(config_path, base_config())
    override = tmp_path / "override.yaml"
    write_yaml(
        override,
        [
            {"lat": 5.0, "lon": 6.0},
            {"lat": 5.001, "lon": 6.001},
        ],
    )
    config = load_config(config_path, course_override=override)
    assert config.course.waypoints[0].lat == 5.0
    assert config.course.waypoints[1].lon == 6.001


@pytest.mark.parametrize(
    "mutate",
    [
        lambda data: data["course"].update({"waypoints": [{"lat": 0.0, "lon": 0.0}]}),
        lambda data: data["course"].update({"waypoints": [{"lat": 91.0, "lon": 0.0}, {"lat": 0.0, "lon": 1.0}]}),
        lambda data: data["course"].update({"waypoints": [{"lat": 0.0, "lon": 0.0}, {"lat": 0.0, "lon": 0.0}]}),
        lambda data: data["thresholds"].update({"hysteresis_m": 30.0}),
        lambda data: data["thresholds"].update({"cross_track_m": 0.0}),
        lambda data: data["telemetry"].update({"stale_after_s": 0.0}),
        lambda data: data["telemetry"].update({"min_fix_type": 9}),
        lambda data: data.update({"unknown": 1}),
        lambda data: data["telemetry"].update({"unknown": 1}),
        lambda data: data["course"].pop("waypoints"),
        lambda data: data["course"].update({"waypoints": [{"lat": None, "lon": 0.0}, {"lat": 0.0, "lon": 1.0}]}),
    ],
)
def test_invalid_config(tmp_path, mutate) -> None:
    data = base_config()
    mutate(data)
    config_path = tmp_path / "monitor.yaml"
    write_yaml(config_path, data)
    with pytest.raises(ConfigError):
        load_config(config_path)


def test_missing_config_file(tmp_path) -> None:
    with pytest.raises(ConfigError):
        load_config(tmp_path / "missing.yaml")


def test_unsupported_config_suffix(tmp_path) -> None:
    path = tmp_path / "monitor.toml"
    path.write_text("", encoding="utf-8")
    with pytest.raises(ConfigError):
        load_config(path)


def test_course_bare_list(tmp_path) -> None:
    path = tmp_path / "course.yaml"
    write_yaml(path, [{"lat": 0.0, "lon": 0.0}, {"lat": 0.0, "lon": 0.01}])
    course = load_course(path)
    assert course.name == "course"
    assert len(course.waypoints) == 2
