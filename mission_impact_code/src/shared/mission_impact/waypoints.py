"""Mission loaders. File access lives here, not in assess_mission_impact."""
from dataclasses import dataclass
from pathlib import Path

NAV_CMDS = {16, 17, 18, 19, 20, 21, 22, 31, 82}  # waypoint, loiters, RTL, land, takeoff
NO_POS_CMDS = {20}  # RTL: kept only if it carries a non-zero position


@dataclass(frozen=True)
class Waypoint:
    index: int
    name: str
    lat: float
    lon: float
    alt_m: float = 0.0


def _check(lat, lon, where):
    if not (-90 <= lat <= 90 and -180 <= lon <= 180):
        raise ValueError(f"{where}: bad coordinates lat={lat}, lon={lon}")


def load_waypoints_file(path) -> list[Waypoint]:
    lines = Path(path).read_text().splitlines()
    if not lines or not lines[0].startswith("QGC WPL"):
        raise ValueError(f"{path}: not a QGC WPL file (first line must be 'QGC WPL 110')")
    out = []
    for n, line in enumerate(lines[1:], start=2):
        if not line.strip():
            continue
        f = line.split("\t") if "\t" in line else line.split()
        if len(f) < 12:
            raise ValueError(f"{path} line {n}: expected 12 fields, got {len(f)}")
        try:
            seq, cmd = int(f[0]), int(f[3])
            lat, lon, alt = float(f[8]), float(f[9]), float(f[10])
        except ValueError as e:
            raise ValueError(f"{path} line {n}: {e}") from None
        if cmd not in NAV_CMDS or (lat == 0 and lon == 0):
            continue
        _check(lat, lon, f"{path} line {n}")
        out.append(Waypoint(len(out), "HOME" if seq == 0 else f"WP{seq}", lat, lon, alt))
    if not out:
        raise ValueError(f"{path}: no navigation waypoints found")
    return out


def load_course_yaml(path) -> list[Waypoint]:
    import yaml
    data = yaml.safe_load(Path(path).read_text())
    items = data.get("waypoints") if isinstance(data, dict) else None
    if not items:
        raise ValueError(f"{path}: no 'waypoints' list")
    out = []
    for i, w in enumerate(items):
        try:
            lat, lon = float(w["lat"]), float(w["lon"])
        except (KeyError, TypeError, ValueError):
            raise ValueError(f"{path} waypoint {i}: needs numeric lat and lon") from None
        _check(lat, lon, f"{path} waypoint {i}")
        alt = float(w.get("alt_m", w.get("alt", 0.0)) or 0.0)  # altitude is optional
        out.append(Waypoint(i, str(w.get("name") or f"WP{i}"), lat, lon, alt))
    return out


def load_mission_waypoints(path) -> list[Waypoint]:
    p = Path(path)
    if p.suffix.lower() in (".yaml", ".yml"):
        return load_course_yaml(p)
    if p.suffix.lower() == ".waypoints":
        return load_waypoints_file(p)
    raise ValueError(f"{path}: unsupported mission file (use .yaml or .waypoints)")
