from __future__ import annotations

import json
import math
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Mapping

import yaml

from .geo import haversine_m, is_valid_coordinate
from .models import Course, Waypoint


class ConfigError(ValueError):
    pass


@dataclass(frozen=True)
class TelemetryConfig:
    connection: str = "udpin:0.0.0.0:14551"
    system_id: int | None = 1
    stale_after_s: float = 5.0
    min_fix_type: int = 3
    log_dir: Path | None = None


@dataclass(frozen=True)
class ThresholdConfig:
    cross_track_m: float = 30.0
    hysteresis_m: float = 2.0
    alert_repeat_s: float = 30.0
    alert_on_stale: bool = True
    alert_on_invalid_fix: bool = True


@dataclass(frozen=True)
class TrackConfig:
    max_points: int = 2000
    min_spacing_m: float = 0.5


@dataclass(frozen=True)
class MapConfig:
    output: Path = Path("results/course_map.html")
    refresh_s: float = 1.0
    auto_open: bool = True
    tiles: str | None = "OpenStreetMap"
    zoom_start: int = 16


@dataclass(frozen=True)
class StatusConfig:
    interval_s: float = 1.0


@dataclass(frozen=True)
class AppConfig:
    telemetry: TelemetryConfig
    thresholds: ThresholdConfig
    track: TrackConfig
    map: MapConfig
    status: StatusConfig
    course: Course
    config_path: Path


def _read_data(path: Path) -> Any:
    if not path.exists():
        raise ConfigError(f"file not found: {path}")
    suffix = path.suffix.lower()
    text = path.read_text(encoding="utf-8")
    if suffix in {".yaml", ".yml"}:
        try:
            return yaml.safe_load(text)
        except yaml.YAMLError as exc:
            raise ConfigError(f"invalid YAML in {path}: {exc}") from exc
    if suffix == ".json":
        try:
            return json.loads(text)
        except json.JSONDecodeError as exc:
            raise ConfigError(f"invalid JSON in {path}: {exc}") from exc
    raise ConfigError(f"unsupported file type {path.suffix!r}; use YAML or JSON")


def _mapping(value: Any, where: str) -> dict[str, Any]:
    if value is None:
        return {}
    if not isinstance(value, dict):
        raise ConfigError(f"{where} must be a mapping")
    return value


def _check_keys(data: Mapping[str, Any], allowed: set[str], where: str) -> None:
    unknown = sorted(set(data) - allowed)
    if unknown:
        raise ConfigError(f"unknown key(s) in {where}: {', '.join(unknown)}")


def _number(value: Any, where: str, *, default: float, minimum: float | None = None,
            strict_minimum: bool = False, maximum: float | None = None) -> float:
    if value is None:
        value = default
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ConfigError(f"{where} must be a number")
    result = float(value)
    if not math.isfinite(result):
        raise ConfigError(f"{where} must be finite")
    if minimum is not None:
        if strict_minimum and result <= minimum:
            raise ConfigError(f"{where} must be greater than {minimum}")
        if not strict_minimum and result < minimum:
            raise ConfigError(f"{where} must be at least {minimum}")
    if maximum is not None and result > maximum:
        raise ConfigError(f"{where} must be at most {maximum}")
    return result


def _integer(value: Any, where: str, *, default: int, minimum: int | None = None,
             maximum: int | None = None) -> int:
    if value is None:
        value = default
    if isinstance(value, bool) or not isinstance(value, int):
        raise ConfigError(f"{where} must be an integer")
    if minimum is not None and value < minimum:
        raise ConfigError(f"{where} must be at least {minimum}")
    if maximum is not None and value > maximum:
        raise ConfigError(f"{where} must be at most {maximum}")
    return value


def _boolean(value: Any, where: str, *, default: bool) -> bool:
    if value is None:
        return default
    if not isinstance(value, bool):
        raise ConfigError(f"{where} must be true or false")
    return value


def _string(value: Any, where: str, *, default: str | None) -> str | None:
    if value is None:
        return default
    if not isinstance(value, str) or not value.strip():
        raise ConfigError(f"{where} must be a non-empty string")
    return value.strip()


def _waypoint(item: Any, where: str) -> Waypoint:
    if not isinstance(item, dict):
        raise ConfigError(f"{where} must be a mapping with lat and lon")
    _check_keys(item, {"lat", "lon", "name"}, where)
    if "lat" not in item or "lon" not in item:
        raise ConfigError(f"{where} must contain lat and lon")
    if item["lat"] is None or item["lon"] is None:
        raise ConfigError(f"{where} lat and lon must be numbers")
    lat = _number(item["lat"], f"{where}.lat", default=0.0)
    lon = _number(item["lon"], f"{where}.lon", default=0.0)
    if not is_valid_coordinate(lat, lon):
        raise ConfigError(f"{where} is not a valid coordinate")
    name = item.get("name", "")
    if not isinstance(name, str):
        raise ConfigError(f"{where}.name must be a string")
    return Waypoint(lat=lat, lon=lon, name=name.strip())


def load_course(path: str | Path) -> Course:
    course_path = Path(path).expanduser().resolve()
    data = _read_data(course_path)
    if isinstance(data, list):
        name = course_path.stem
        raw_waypoints = data
    elif isinstance(data, dict):
        _check_keys(data, {"name", "waypoints"}, "course file")
        name_value = data.get("name", course_path.stem)
        if not isinstance(name_value, str):
            raise ConfigError("course.name must be a string")
        name = name_value.strip() or course_path.stem
        raw_waypoints = data.get("waypoints")
    else:
        raise ConfigError("course file must be a mapping or a list of waypoints")
    if not isinstance(raw_waypoints, list) or len(raw_waypoints) < 2:
        raise ConfigError("course must contain at least two waypoints")
    waypoints = tuple(_waypoint(item, f"waypoints[{index}]") for index, item in enumerate(raw_waypoints))
    for index in range(1, len(waypoints)):
        previous = waypoints[index - 1]
        current = waypoints[index]
        if haversine_m(previous.lat, previous.lon, current.lat, current.lon) < 0.01:
            raise ConfigError(f"consecutive waypoints {index - 1} and {index} are identical")
    return Course(waypoints=waypoints, name=name)


def _course_from_config(course_data: dict[str, Any], config_path: Path,
                        course_override: str | Path | None) -> Course:
    _check_keys(course_data, {"file", "waypoints", "name"}, "course")
    if course_override is not None:
        return load_course(course_override)
    file_value = course_data.get("file")
    inline_waypoints = course_data.get("waypoints")
    if file_value is not None and inline_waypoints is not None:
        raise ConfigError("course.file and course.waypoints cannot both be set")
    if file_value is not None:
        if not isinstance(file_value, str) or not file_value.strip():
            raise ConfigError("course.file must be a non-empty string")
        course_path = Path(file_value).expanduser()
        if not course_path.is_absolute():
            course_path = config_path.parent / course_path
        return load_course(course_path)
    if inline_waypoints is not None:
        if not isinstance(inline_waypoints, list) or len(inline_waypoints) < 2:
            raise ConfigError("course.waypoints must contain at least two entries")
        waypoints = tuple(
            _waypoint(item, f"course.waypoints[{index}]")
            for index, item in enumerate(inline_waypoints)
        )
        for index in range(1, len(waypoints)):
            previous = waypoints[index - 1]
            current = waypoints[index]
            if haversine_m(previous.lat, previous.lon, current.lat, current.lon) < 0.01:
                raise ConfigError(f"consecutive waypoints {index - 1} and {index} are identical")
        name_value = course_data.get("name", "inline course")
        if not isinstance(name_value, str):
            raise ConfigError("course.name must be a string")
        return Course(waypoints=waypoints, name=name_value.strip() or "inline course")
    raise ConfigError("course must define either file or waypoints")


def load_config(path: str | Path, course_override: str | Path | None = None) -> AppConfig:
    config_path = Path(path).expanduser().resolve()
    data = _mapping(_read_data(config_path), "config")
    _check_keys(data, {"telemetry", "course", "thresholds", "track", "map", "status"}, "config")

    telemetry_data = _mapping(data.get("telemetry"), "telemetry")
    _check_keys(
        telemetry_data,
        {"connection", "system_id", "stale_after_s", "min_fix_type", "log_dir"},
        "telemetry",
    )
    system_id_value = telemetry_data.get("system_id", 1)
    if system_id_value is not None:
        system_id_value = _integer(system_id_value, "telemetry.system_id", default=1, minimum=0, maximum=255)
    log_value = telemetry_data.get("log_dir")
    log_dir_value: Path | None = None
    if log_value is not None:
        if not isinstance(log_value, str) or not log_value.strip():
            raise ConfigError("telemetry.log_dir must be a non-empty string")
        log_path = Path(log_value).expanduser()
        if not log_path.is_absolute():
            log_path = config_path.parent / log_path
        log_dir_value = log_path.resolve()
    telemetry = TelemetryConfig(
        connection=_string(
            telemetry_data.get("connection"),
            "telemetry.connection",
            default="udpin:0.0.0.0:14551",
        ) or "udpin:0.0.0.0:14551",
        system_id=system_id_value,
        stale_after_s=_number(
            telemetry_data.get("stale_after_s"),
            "telemetry.stale_after_s",
            default=5.0,
            minimum=0.0,
            strict_minimum=True,
        ),
        min_fix_type=_integer(
            telemetry_data.get("min_fix_type"),
            "telemetry.min_fix_type",
            default=3,
            minimum=0,
            maximum=8,
        ),
        log_dir=log_dir_value,
    )

    threshold_data = _mapping(data.get("thresholds"), "thresholds")
    _check_keys(
        threshold_data,
        {"cross_track_m", "hysteresis_m", "alert_repeat_s", "alert_on_stale", "alert_on_invalid_fix"},
        "thresholds",
    )
    thresholds = ThresholdConfig(
        cross_track_m=_number(
            threshold_data.get("cross_track_m"),
            "thresholds.cross_track_m",
            default=30.0,
            minimum=0.0,
            strict_minimum=True,
        ),
        hysteresis_m=_number(
            threshold_data.get("hysteresis_m"),
            "thresholds.hysteresis_m",
            default=2.0,
            minimum=0.0,
        ),
        alert_repeat_s=_number(
            threshold_data.get("alert_repeat_s"),
            "thresholds.alert_repeat_s",
            default=30.0,
            minimum=0.0,
            strict_minimum=True,
        ),
        alert_on_stale=_boolean(
            threshold_data.get("alert_on_stale"),
            "thresholds.alert_on_stale",
            default=True,
        ),
        alert_on_invalid_fix=_boolean(
            threshold_data.get("alert_on_invalid_fix"),
            "thresholds.alert_on_invalid_fix",
            default=True,
        ),
    )
    if thresholds.hysteresis_m >= thresholds.cross_track_m:
        raise ConfigError("thresholds.hysteresis_m must be smaller than thresholds.cross_track_m")

    track_data = _mapping(data.get("track"), "track")
    _check_keys(track_data, {"max_points", "min_spacing_m"}, "track")
    track = TrackConfig(
        max_points=_integer(track_data.get("max_points"), "track.max_points", default=2000, minimum=2),
        min_spacing_m=_number(
            track_data.get("min_spacing_m"),
            "track.min_spacing_m",
            default=0.5,
            minimum=0.0,
        ),
    )

    map_data = _mapping(data.get("map"), "map")
    _check_keys(map_data, {"output", "refresh_s", "auto_open", "tiles", "zoom_start"}, "map")
    output_value = map_data.get("output", "results/course_map.html")
    if not isinstance(output_value, str) or not output_value.strip():
        raise ConfigError("map.output must be a non-empty string")
    output_path = Path(output_value).expanduser()
    if not output_path.is_absolute():
        output_path = config_path.parent / output_path
    tiles_value = map_data.get("tiles", "OpenStreetMap")
    if tiles_value is not None:
        if not isinstance(tiles_value, str) or not tiles_value.strip():
            raise ConfigError("map.tiles must be a tile name or null")
        tiles_value = tiles_value.strip()
    map_config = MapConfig(
        output=output_path.resolve(),
        refresh_s=_number(
            map_data.get("refresh_s"),
            "map.refresh_s",
            default=1.0,
            minimum=0.0,
            strict_minimum=True,
        ),
        auto_open=_boolean(map_data.get("auto_open"), "map.auto_open", default=True),
        tiles=tiles_value,
        zoom_start=_integer(map_data.get("zoom_start"), "map.zoom_start", default=16, minimum=1, maximum=20),
    )

    status_data = _mapping(data.get("status"), "status")
    _check_keys(status_data, {"interval_s"}, "status")
    status = StatusConfig(
        interval_s=_number(
            status_data.get("interval_s"),
            "status.interval_s",
            default=1.0,
            minimum=0.0,
            strict_minimum=True,
        )
    )

    course_data = _mapping(data.get("course"), "course")
    course = _course_from_config(course_data, config_path, course_override)

    return AppConfig(
        telemetry=telemetry,
        thresholds=thresholds,
        track=track,
        map=map_config,
        status=status,
        course=course,
        config_path=config_path,
    )
