import copy
import math
from .geo import nearest_waypoint, current_leg, compass, haversine_m

# Primary mapping: rule_id (Yassin's detector) -> alert type. R6_DRIFT is renamed R7_DRIFT
# upstream, so both are listed. Future R4 (vertical) and the attitude rule fall to "unknown".
RULE_TYPES = {
    "R1_KINEMATIC": "gps_jump",
    "R2_SPEED_DELTA": "airspeed_mismatch",
    "R3_GPS_HEALTH": "gps_health",
    "R5_GPS_EKF_DIV": "ekf_divergence",
    "R6_DRIFT": "drift",
    "R7_DRIFT": "drift",
    # course_monitor rules (src/course_monitor/alerts.py)
    "M1_COURSE_DEVIATION": "course_deviation",
    "M2_GPS_STALE": "gps_lost",
    "M3_GPS_INVALID_FIX": "invalid_fix",
    "M4_LINK_LOSS": "link_loss",
}

# The detector repeats every open alert (state ACTIVE) with the description "(Heartbeat) <text>".
# That marker says "still open", not "link lost", so it is removed before the keyword fallback.
_REPEAT_MARKER = "(heartbeat)"

# Last fallback: (type, keywords) checked in order against rule + message (lowercase)
_TYPES = [
    ("drift", ("drift",)),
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
    "drift": "Slow position drift near {wp}{dir}: navigation may be spoofed, route tracking unreliable.",
    "gps_health": "GPS degraded or fix invalid near {wp}{dir}; position accuracy not trustworthy.",
    "airspeed_mismatch": "Airspeed and groundspeed disagree near {wp}{dir}; speed data or navigation may be unreliable.",
    "unknown": "Alert may affect the mission near {wp}; check the aircraft state.",
}
NO_POS = "Alert has no position; mission impact cannot be located. Check the aircraft state."


def classify(alert):
    explicit = alert.get("alert_type")  # if the frozen format adds it, it wins
    if explicit in _TEMPLATES:
        return explicit
    rid = str(alert.get("rule_id") or "").upper()
    if rid in RULE_TYPES:
        return RULE_TYPES[rid]
    text = f"{alert.get('rule', '')} {alert.get('rule_id', '')} {alert.get('message', '')}".lower()
    text = text.replace(_REPEAT_MARKER, " ")
    for t, kws in _TYPES:
        if any(k in text for k in kws):
            return t
    return "unknown"


def _num(v):
    return v if isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) else None


def _position(d):
    """(lat, lon) from a dict, or (None, None). 0,0 is the detector's 'no position' value."""
    if not isinstance(d, dict):
        return None, None
    lat, lon = _num(d.get("lat")), _num(d.get("lon"))
    if lat is None or lon is None or (lat == 0 and lon == 0) or abs(lat) > 90 or abs(lon) > 180:
        return None, None
    return lat, lon


def assess_mission_impact(alert: dict, waypoints: list, last_known: dict | None = None) -> dict:
    """Return a copy of `alert` with `affected_waypoint` and `impact` added. Never raises."""
    out = copy.deepcopy(alert) if isinstance(alert, dict) else {}
    try:
        lat, lon = _position(out)
        if lat is None:
            lat, lon = _position(out.get("telemetry_context"))
        if lat is None:
            lat, lon = _position(last_known)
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
    Field names verified against alert_generator.py (willix_7). One place to change if the format is frozen differently."""
    ctx = a.get("telemetry_context") or {}
    return {
        "alert_id": a.get("alert_id") or a.get("id"),
        "timestamp": a.get("timestamp"),
        "rule_id": a.get("rule_id"),
        "rule": a.get("rule_name") or a.get("rule_id"),
        "state": a.get("state"),
        "severity": a.get("severity"),
        "message": a.get("description", ""),
        "lat": ctx.get("lat", a.get("lat")),
        "lon": ctx.get("lon", a.get("lon")),
        "evidence": a.get("evidence"),
    }
