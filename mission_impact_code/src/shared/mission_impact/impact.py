import copy
from .geo import nearest_waypoint, current_leg, compass, haversine_m

# (type, keywords) checked in order; keywords matched against rule + message (lowercase)
_TYPES = [
    ("ekf_divergence", ("ekf", "diverg")),
    ("link_loss", ("link", "heartbeat")),
    ("gps_lost", ("stale", "gps_loss", "gps lost", "lost gps", "no gps")),
    ("invalid_fix", ("invalid", "fix")),
    ("gps_jump", ("jump", "displacement", "teleport")),
    ("course_deviation", ("course", "cross-track", "off route", "deviation")),
]
_TEMPLATES = {
    "gps_jump": "Possible deviation near {wp}{dir}: position may be spoofed, route to next waypoint unreliable.",
    "ekf_divergence": "Navigation solution disagrees with GPS near {wp}; mission tracking unreliable.",
    "gps_lost": "GPS data lost near {wp}; aircraft position unknown, waypoint progress cannot be confirmed.",
    "invalid_fix": "GPS fix invalid near {wp}; accuracy not trustworthy.",
    "link_loss": "Telemetry link lost after {wp}; remaining mission cannot be monitored.",
    "course_deviation": "Aircraft is {off:.0f} m off the planned route between {a} and {b}.",
    "unknown": "Alert may affect the mission near {wp}; check the aircraft state.",
}
NO_POS = "Alert has no position; mission impact cannot be located. Check the aircraft state."


def classify(alert):
    text = f"{alert.get('rule', '')} {alert.get('message', '')}".lower()
    for t, kws in _TYPES:
        if any(k in text for k in kws):
            return t
    return "unknown"


def _num(v):
    return v if isinstance(v, (int, float)) and not isinstance(v, bool) else None


def assess_mission_impact(alert: dict, waypoints: list, last_known: dict | None = None) -> dict:
    """Return a copy of `alert` with `affected_waypoint` and `impact` added. Never raises."""
    out = copy.deepcopy(alert) if isinstance(alert, dict) else {}
    try:
        lat, lon = _num(out.get("lat")), _num(out.get("lon"))
        if (lat is None or lon is None) and last_known:
            lat, lon = _num(last_known.get("lat")), _num(last_known.get("lon"))
        if not waypoints:
            out["affected_waypoint"] = None
            out["affected_waypoint_reason"] = "no mission loaded"
            out["impact"] = "No mission loaded; impact cannot be assessed."
            return out
        if lat is None or lon is None:
            out["affected_waypoint"] = None
            out["affected_waypoint_reason"] = "alert has no position"
            out["impact"] = NO_POS
            return out
        wp, dist = nearest_waypoint(lat, lon, waypoints)
        a, b, off = current_leg(lat, lon, waypoints)
        out["affected_waypoint"] = {
            "index": wp.index, "name": wp.name, "lat": wp.lat, "lon": wp.lon,
            "distance_m": round(dist, 1),
            "next": {"index": b.index, "name": b.name, "lat": b.lat, "lon": b.lon},
        }
        t = classify(out)
        direction = f" ({compass(wp.lat, wp.lon, lat, lon)})" if dist > 1 else ""
        out["impact"] = _TEMPLATES[t].format(wp=wp.name, dir=direction, off=off, a=a.name, b=b.name)
    except Exception as e:  # last-resort guard: always return a valid alert
        out["affected_waypoint"] = None
        out["affected_waypoint_reason"] = f"internal error: {type(e).__name__}"
        out["impact"] = NO_POS
    return out


def adapt_yassin_alert(a: dict) -> dict:
    """Map alerts_sc01.json style (rule_id/rule_name/description/telemetry_context) to the planned names.
    Field names guessed from the brief; verify against the real file."""
    ctx = a.get("telemetry_context") or {}
    return {
        "alert_id": a.get("alert_id") or a.get("id"),
        "timestamp": a.get("timestamp"),
        "rule": a.get("rule_name") or a.get("rule_id"),
        "severity": a.get("severity"),
        "message": a.get("description", ""),
        "lat": ctx.get("lat", a.get("lat")),
        "lon": ctx.get("lon", a.get("lon")),
        "evidence": a.get("evidence"),
    }
