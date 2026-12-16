from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml


class ConfigError(ValueError):
    pass


@dataclass(frozen=True)
class DetectorConfig:
    enabled: bool = True
    src_path: Path | None = None  # folder that contains detection.py (ares_anomaly_detector/src)
    vehicle_type: str = "plane"


@dataclass(frozen=True)
class ImpactConfig:
    enabled: bool = True
    src_path: Path | None = None  # folder that contains the mission_impact package (src/shared)


@dataclass(frozen=True)
class MLConfig:
    """ML anomaly detector (src/ares_ml). Off unless the config enables it (needs numpy + scikit-learn)."""
    enabled: bool = False
    method: str = "knn"                         # knn (default), lof or iforest (iforest detects nothing here)
    normal_csvs: tuple[Path, ...] = ()          # normal-flight CSVs to train on at start-up (about 1 s)
    model_file: Path | None = None              # or a model saved by `python -m ares_ml.train` (joblib = pickle: own files only)


@dataclass(frozen=True)
class ApiConfig:
    host: str = "127.0.0.1"              # this machine only; use --host 0.0.0.0 on a trusted network
    port: int = 8000
    cors_origins: tuple[str, ...] = ()   # the dashboard is served by this backend and needs no cross-origin access
    ws_interval_s: float = 0.25


@dataclass(frozen=True)
class PipelineConfig:
    poll_interval_s: float = 0.2
    max_alerts: int = 500
    max_track_points: int = 2000
    reset_on_new_run: bool = True


@dataclass(frozen=True)
class BeaconConfig:
    """Liveness heartbeat to the onboard agent (src/ares_backend/beacon.py). Never a command."""
    enabled: bool = False
    target: str = ""                            # e.g. "udpout:192.168.94.136:14555" (the agent's link.beacon_endpoint)
    sysid: int = 254
    interval_s: float = 1.0


@dataclass(frozen=True)
class BackendConfig:
    feed_dir: Path
    mission_file: Path | None = None
    detector: DetectorConfig = field(default_factory=DetectorConfig)
    mission_impact: ImpactConfig = field(default_factory=ImpactConfig)
    ml: MLConfig = field(default_factory=MLConfig)
    api: ApiConfig = field(default_factory=ApiConfig)
    pipeline: PipelineConfig = field(default_factory=PipelineConfig)
    beacon: BeaconConfig = field(default_factory=BeaconConfig)


def _mapping(value: Any, where: str) -> dict[str, Any]:
    if value is None:
        return {}
    if not isinstance(value, dict):
        raise ConfigError(f"{where} must be a mapping")
    return value


def _check_keys(data: dict[str, Any], allowed: set[str], where: str) -> None:
    unknown = sorted(set(data) - allowed)
    if unknown:
        raise ConfigError(f"unknown key(s) in {where}: {', '.join(unknown)}")


def _bool(value: Any, where: str, default: bool) -> bool:
    if value is None:
        return default
    if not isinstance(value, bool):
        raise ConfigError(f"{where} must be true or false")
    return value


def _num(value: Any, where: str, default: float, minimum: float, strict: bool = False) -> float:
    if value is None:
        return default
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ConfigError(f"{where} must be a number")
    if (value <= minimum) if strict else (value < minimum):
        raise ConfigError(f"{where} must be {'greater than' if strict else 'at least'} {minimum}")
    return float(value)


def _int(value: Any, where: str, default: int, minimum: int, maximum: int | None = None) -> int:
    if value is None:
        return default
    if isinstance(value, bool) or not isinstance(value, int):
        raise ConfigError(f"{where} must be an integer")
    if value < minimum or (maximum is not None and value > maximum):
        raise ConfigError(f"{where} must be between {minimum} and {maximum if maximum is not None else 'infinity'}")
    return value


def _path(value: Any, where: str, base: Path) -> Path | None:
    if value is None:
        return None
    if not isinstance(value, str) or not value.strip():
        raise ConfigError(f"{where} must be a non-empty string path")
    path = Path(value).expanduser()
    if not path.is_absolute():
        path = base / path
    return path.resolve()


def build_config(data: dict[str, Any], base: Path) -> BackendConfig:
    data = _mapping(data, "config")
    _check_keys(data, {"feed_dir", "mission_file", "detector", "mission_impact", "ml", "api", "pipeline", "beacon"}, "config")
    feed_dir = _path(data.get("feed_dir"), "feed_dir", base)
    if feed_dir is None:
        raise ConfigError("feed_dir is required (the folder the course monitor writes to)")

    det = _mapping(data.get("detector"), "detector")
    _check_keys(det, {"enabled", "src_path", "vehicle_type"}, "detector")
    vehicle = det.get("vehicle_type", "plane")
    if not isinstance(vehicle, str) or not vehicle.strip():
        raise ConfigError("detector.vehicle_type must be a non-empty string")

    imp = _mapping(data.get("mission_impact"), "mission_impact")
    _check_keys(imp, {"enabled", "src_path"}, "mission_impact")

    ml = _mapping(data.get("ml"), "ml")
    _check_keys(ml, {"enabled", "method", "normal_csvs", "model_file"}, "ml")
    method = ml.get("method", "knn")
    if method not in ("knn", "lof", "iforest"):
        raise ConfigError("ml.method must be knn, lof or iforest")
    csvs = ml.get("normal_csvs") or []
    if not isinstance(csvs, list):
        raise ConfigError("ml.normal_csvs must be a list of paths")
    ml_cfg = MLConfig(
        enabled=_bool(ml.get("enabled"), "ml.enabled", False),
        method=method,
        normal_csvs=tuple(_path(c, "ml.normal_csvs[]", base) for c in csvs),
        model_file=_path(ml.get("model_file"), "ml.model_file", base),
    )
    if ml_cfg.enabled and not ml_cfg.normal_csvs and ml_cfg.model_file is None:
        raise ConfigError("ml is enabled but neither ml.normal_csvs nor ml.model_file is set")

    api = _mapping(data.get("api"), "api")
    _check_keys(api, {"host", "port", "cors_origins", "ws_interval_s"}, "api")
    origins = api.get("cors_origins", [])
    if not isinstance(origins, list) or not all(isinstance(o, str) for o in origins):
        raise ConfigError("api.cors_origins must be a list of strings")
    host = api.get("host", "127.0.0.1")
    if not isinstance(host, str) or not host.strip():
        raise ConfigError("api.host must be a non-empty string")

    pipe = _mapping(data.get("pipeline"), "pipeline")
    _check_keys(pipe, {"poll_interval_s", "max_alerts", "max_track_points", "reset_on_new_run"}, "pipeline")

    bea = _mapping(data.get("beacon"), "beacon")
    _check_keys(bea, {"enabled", "target", "sysid", "interval_s"}, "beacon")
    target = bea.get("target", "")
    if not isinstance(target, str):
        raise ConfigError("beacon.target must be a string like udpout:HOST:PORT")
    beacon_cfg = BeaconConfig(
        enabled=_bool(bea.get("enabled"), "beacon.enabled", False),
        target=target.strip(),
        sysid=_int(bea.get("sysid"), "beacon.sysid", 254, 1, 255),
        interval_s=_num(bea.get("interval_s"), "beacon.interval_s", 1.0, 0.0, strict=True),
    )
    if beacon_cfg.enabled and not beacon_cfg.target.startswith("udpout:"):
        raise ConfigError("beacon is enabled but beacon.target is not set to udpout:HOST:PORT")

    return BackendConfig(
        feed_dir=feed_dir,
        mission_file=_path(data.get("mission_file"), "mission_file", base),
        detector=DetectorConfig(
            enabled=_bool(det.get("enabled"), "detector.enabled", True),
            src_path=_path(det.get("src_path"), "detector.src_path", base),
            vehicle_type=vehicle.strip(),
        ),
        mission_impact=ImpactConfig(
            enabled=_bool(imp.get("enabled"), "mission_impact.enabled", True),
            src_path=_path(imp.get("src_path"), "mission_impact.src_path", base),
        ),
        ml=ml_cfg,
        api=ApiConfig(
            host=host.strip(),
            port=_int(api.get("port"), "api.port", 8000, 1, 65535),
            cors_origins=tuple(origins),
            ws_interval_s=_num(api.get("ws_interval_s"), "api.ws_interval_s", 0.25, 0.0, strict=True),
        ),
        pipeline=PipelineConfig(
            poll_interval_s=_num(pipe.get("poll_interval_s"), "pipeline.poll_interval_s", 0.2, 0.0, strict=True),
            max_alerts=_int(pipe.get("max_alerts"), "pipeline.max_alerts", 500, 1),
            max_track_points=_int(pipe.get("max_track_points"), "pipeline.max_track_points", 2000, 2),
            reset_on_new_run=_bool(pipe.get("reset_on_new_run"), "pipeline.reset_on_new_run", True),
        ),
        beacon=beacon_cfg,
    )


def load_config(path: str | Path) -> BackendConfig:
    config_path = Path(path).expanduser().resolve()
    if not config_path.exists():
        raise ConfigError(f"file not found: {config_path}")
    try:
        data = yaml.safe_load(config_path.read_text(encoding="utf-8"))
    except yaml.YAMLError as exc:
        raise ConfigError(f"invalid YAML in {config_path}: {exc}") from exc
    return build_config(data or {}, config_path.parent)
