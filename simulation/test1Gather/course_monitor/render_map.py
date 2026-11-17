from __future__ import annotations

import html
import json
import math
import os
from datetime import timezone
from pathlib import Path

import folium

from .config import AppConfig
from .models import Course, MonitorStatus, MonitorView


STATUS_COLORS = {
    MonitorStatus.OK: "#1a7f37",
    MonitorStatus.STALE: "#b54708",
    MonitorStatus.INVALID_FIX: "#b42318",
    MonitorStatus.NO_DATA: "#475467",
}

DEFAULT_CENTER = (0.0, 0.0)
DEFAULT_CENTER_ZOOM = 10


def _fmt(value: float | None, digits: int = 1, unit: str = "") -> str:
    if value is None:
        return "&mdash;"
    return f"{value:.{digits}f}{unit}"


def _iso_utc(value) -> str:
    if value is None:
        return "&mdash;"
    return value.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _json_iso(value) -> str | None:
    if value is None:
        return None
    return value.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _json_float(value) -> float | None:
    """Return a finite float for strict JSON, or None when unavailable/invalid.

    Zero is a valid value and is preserved.
    """
    if value is None:
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(number):
        return None
    return number


def _json_int(value) -> int | None:
    """Return an int for strict JSON, or None when unavailable/invalid."""
    if value is None:
        return None
    try:
        number = int(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return number


def _is_valid_coord(lat, lon) -> bool:
    """Validate a latitude/longitude pair: numeric, finite and in range."""
    try:
        lat_f = float(lat)
        lon_f = float(lon)
    except (TypeError, ValueError):
        return False
    if not math.isfinite(lat_f) or not math.isfinite(lon_f):
        return False
    if not (-90.0 <= lat_f <= 90.0):
        return False
    if not (-180.0 <= lon_f <= 180.0):
        return False
    return True


def _valid_point(lat, lon) -> tuple[float, float] | None:
    if _is_valid_coord(lat, lon):
        return (float(lat), float(lon))
    return None


# JavaScript polling/update client. Placeholders are substituted at render time.
_JS_TEMPLATE = r"""
(function () {
  "use strict";

  var STATE_URL = __STATE_URL__;
  var REFRESH_MS = __REFRESH_MS__;
  var COURSE_SEGMENTS = __COURSE_SEGMENTS__;
  var STATUS_COLORS = {
    OK: "#1a7f37",
    STALE: "#b54708",
    INVALID_FIX: "#b42318",
    NO_DATA: "#475467"
  };

  var map = null;
  var liveMarker = null;
  var lastKnownMarker = null;
  var trackLayers = {};
  var projectionLine = null;
  var crossTrackLine = null;
  var initialStateApplied = false;
  var requestInProgress = false;

  function findMap() {
    if (window.__courseMonitorMap instanceof L.Map) {
      return window.__courseMonitorMap;
    }
    var names;
    try {
      names = Object.getOwnPropertyNames(window);
    } catch (err) {
      names = [];
    }
    for (var i = 0; i < names.length; i += 1) {
      try {
        var candidate = window[names[i]];
        if (candidate instanceof L.Map) {
          window.__courseMonitorMap = candidate;
          return candidate;
        }
      } catch (err) {
        /* ignore cross-origin or throwing properties */
      }
    }
    return null;
  }

  function isValidCoord(lat, lon) {
    if (typeof lat !== "number" || typeof lon !== "number") return false;
    if (!isFinite(lat) || !isFinite(lon)) return false;
    if (lat < -90 || lat > 90) return false;
    if (lon < -180 || lon > 180) return false;
    return true;
  }

  function formatNumber(value, digits) {
    if (value === null || value === undefined) return "--";
    var num = Number(value);
    if (!isFinite(num)) return "--";
    return num.toFixed(digits);
  }

  function setText(id, value) {
    var el = document.getElementById(id);
    if (!el) return;
    if (value === null || value === undefined || value === "") {
      el.textContent = "--";
    } else {
      el.textContent = String(value);
    }
  }

  function setRawText(id, value) {
    var el = document.getElementById(id);
    if (!el) return;
    el.textContent = (value === null || value === undefined) ? "" : String(value);
  }

  function buildPopup(title, lines) {
    var container = document.createElement("div");
    var heading = document.createElement("b");
    heading.textContent = title;
    container.appendChild(heading);
    for (var i = 0; i < lines.length; i += 1) {
      var row = document.createElement("div");
      row.textContent = lines[i];
      container.appendChild(row);
    }
    return container;
  }

  function removeLiveMarker() {
    if (liveMarker !== null) {
      liveMarker.remove();
      liveMarker = null;
    }
  }

  function removeLastKnownMarker() {
    if (lastKnownMarker !== null) {
      lastKnownMarker.remove();
      lastKnownMarker = null;
    }
  }

  function removeProjection() {
    if (projectionLine !== null) {
      projectionLine.remove();
      projectionLine = null;
    }
  }

  function removeCrossTrack() {
    if (crossTrackLine !== null) {
      crossTrackLine.remove();
      crossTrackLine = null;
    }
  }

  function updateLiveMarker(state) {
    var valid = state.status === "OK" && isValidCoord(state.lat, state.lon);
    if (!valid) {
      removeLiveMarker();
      return;
    }
    var color = state.alert_active ? "#d62728" : "#16803c";
    var latlng = [state.lat, state.lon];
    var popup = buildPopup("Current position (live)", [
      "lat " + formatNumber(state.lat, 6) + ", lon " + formatNumber(state.lon, 6),
      "fix " + (state.fix_label || "--"),
      "age " + formatNumber(state.age_s, 1) + " s"
    ]);
    if (liveMarker === null) {
      liveMarker = L.circleMarker(latlng, {
        radius: 9,
        color: color,
        weight: 3,
        fill: true,
        fillColor: color,
        fillOpacity: 0.9
      }).addTo(map);
      liveMarker.bindTooltip("Current position (live)");
      liveMarker.bindPopup(popup, { maxWidth: 300 });
    } else {
      liveMarker.setLatLng(latlng);
      liveMarker.setStyle({ color: color, fillColor: color });
      liveMarker.setPopupContent(popup);
    }
  }

  function updateLastKnownMarker(state) {
    var show = state.status !== "OK" && state.last_known &&
      isValidCoord(state.last_known.lat, state.last_known.lon);
    if (!show) {
      removeLastKnownMarker();
      return;
    }
    var latlng = [state.last_known.lat, state.last_known.lon];
    var ageText = "--";
    if (state.last_known.timestamp_utc && state.timestamp_utc) {
      var recorded = Date.parse(state.last_known.timestamp_utc);
      var current = Date.parse(state.timestamp_utc);
      if (!isNaN(recorded) && !isNaN(current)) {
        ageText = Math.max(0, (current - recorded) / 1000).toFixed(1);
      }
    }
    var popup = buildPopup("LAST KNOWN POSITION \u2014 NOT CURRENT", [
      "lat " + formatNumber(state.last_known.lat, 6) + ", lon " + formatNumber(state.last_known.lon, 6),
      "recorded " + (state.last_known.timestamp_utc || "--"),
      "age " + ageText + " s"
    ]);
    if (lastKnownMarker === null) {
      lastKnownMarker = L.circleMarker(latlng, {
        radius: 8,
        color: "#667085",
        weight: 2,
        fill: true,
        fillColor: "#98a2b3",
        fillOpacity: 0.35
      }).addTo(map);
      lastKnownMarker.bindTooltip("LAST KNOWN \u2014 NOT CURRENT");
      lastKnownMarker.bindPopup(popup, { maxWidth: 320 });
    } else {
      lastKnownMarker.setLatLng(latlng);
      lastKnownMarker.setPopupContent(popup);
    }
  }

  function updateTrackSegments(state) {
    var segments = state.track_segments || {};
    var seen = {};
    var keys = Object.keys(segments);
    for (var i = 0; i < keys.length; i += 1) {
      var key = keys[i];
      seen[key] = true;
      var group = segments[key] || {};
      var points = group.points || [];
      var latlngs = [];
      for (var p = 0; p < points.length; p += 1) {
        var pt = points[p];
        if (isValidCoord(pt.lat, pt.lon)) {
          latlngs.push([pt.lat, pt.lon]);
        }
      }
      if (latlngs.length < 2) {
        if (trackLayers[key]) {
          trackLayers[key].remove();
          delete trackLayers[key];
        }
        continue;
      }
      if (trackLayers[key]) {
        trackLayers[key].setLatLngs(latlngs);
      } else {
        trackLayers[key] = L.polyline(latlngs, {
          color: "#2ca02c",
          weight: 4,
          opacity: 0.9
        }).addTo(map);
        trackLayers[key].bindTooltip("Traveled track");
      }
    }
    Object.keys(trackLayers).forEach(function (key) {
      if (!seen[key]) {
        trackLayers[key].remove();
        delete trackLayers[key];
      }
    });
  }

  function updateProjection(state) {
    if (state.status !== "OK" || !state.projection) {
      removeProjection();
      return;
    }
    var idx = state.projection.segment_index;
    if (typeof idx !== "number" || idx < 0 || idx >= COURSE_SEGMENTS.length) {
      removeProjection();
      return;
    }
    var latlngs = COURSE_SEGMENTS[idx];
    if (!Array.isArray(latlngs) || latlngs.length < 2) {
      removeProjection();
      return;
    }
    var start = latlngs[0];
    var end = latlngs[1];
    if (!Array.isArray(start) || !Array.isArray(end) ||
        !isValidCoord(start[0], start[1]) ||
        !isValidCoord(end[0], end[1])) {
      removeProjection();
      return;
    }
    var label = "Nearest course leg (segment " + (idx + 1) + ")";
    if (projectionLine === null) {
      projectionLine = L.polyline(latlngs, {
        color: "#ff7f0e",
        weight: 7,
        opacity: 0.9
      }).addTo(map);
      projectionLine.bindTooltip(label);
    } else {
      projectionLine.setLatLngs(latlngs);
      projectionLine.setTooltipContent(label);
    }
  }

  function updateCrossTrack(state) {
    var applicable = state.status === "OK" &&
      isValidCoord(state.lat, state.lon) &&
      state.projection &&
      typeof state.cross_track_m === "number" &&
      state.cross_track_m >= 1.0 &&
      isValidCoord(state.projection.nearest_lat, state.projection.nearest_lon);
    if (!applicable) {
      removeCrossTrack();
      return;
    }
    var latlngs = [
      [state.lat, state.lon],
      [state.projection.nearest_lat, state.projection.nearest_lon]
    ];
    var label = "Cross-track error " + Number(state.cross_track_m).toFixed(1) + " m";
    if (crossTrackLine === null) {
      crossTrackLine = L.polyline(latlngs, {
        color: "#d62728",
        weight: 3,
        opacity: 0.9,
        dashArray: "6,6"
      }).addTo(map);
      crossTrackLine.bindTooltip(label);
    } else {
      crossTrackLine.setLatLngs(latlngs);
      crossTrackLine.setTooltipContent(label);
    }
  }

  function updatePanel(state) {
    var panel = document.getElementById("course-monitor-panel");
    if (panel) {
      panel.style.borderLeftColor = STATUS_COLORS[state.status] || STATUS_COLORS.NO_DATA;
    }
    setText("status-value", state.status);
    setText("status-detail", state.status_detail);
    setText("lat-value", formatNumber(state.lat, 6));
    setText("lon-value", formatNumber(state.lon, 6));
    setText("alt-value", formatNumber(state.relative_altitude_m, 1));
    setText("speed-value", formatNumber(state.ground_speed_mps, 1));
    setText("cog-value", formatNumber(state.course_over_ground_deg, 1));
    setText("fix-value", state.fix_label);
    setText("fix-type", state.fix_type);
    setText("sats-value", state.satellites);
    setText("eph-value", formatNumber(state.eph_m, 1));
    setText("epv-value", formatNumber(state.epv_m, 1));
    setText("last-update", state.last_update_utc);
    setText("age-value", formatNumber(state.age_s, 1));
    setText("xt-value", formatNumber(state.cross_track_m, 1));
    setText("xt-threshold", formatNumber(state.threshold_m, 1));
    setText("mode-value", state.mode);
    if (state.armed === null || state.armed === undefined) {
      setText("armed-value", "--");
    } else {
      setText("armed-value", state.armed ? "yes" : "no");
    }
    setText("map-timestamp", state.timestamp_utc);
    setText("threshold-value", formatNumber(state.threshold_m, 1));
    setText("hysteresis-value", formatNumber(state.hysteresis_m, 1));

    var alertBox = document.getElementById("alert-box");
    if (alertBox) {
      if (state.alert_active && state.alert_text) {
        alertBox.style.display = "block";
        alertBox.style.background = "#fef3f2";
        alertBox.style.border = "1px solid #d62728";
        alertBox.style.color = "#b42318";
        setRawText("alert-text", "ALERT: " + state.alert_text);
      } else if (state.status !== "OK") {
        alertBox.style.display = "block";
        alertBox.style.background = "#fffaeb";
        alertBox.style.border = "1px solid #f79009";
        alertBox.style.color = "#b54708";
        setRawText("alert-text", state.status + ": " + (state.status_detail || ""));
      } else {
        alertBox.style.display = "none";
        setRawText("alert-text", "");
      }
    }

    var lastKnownBox = document.getElementById("last-known-box");
    if (lastKnownBox) {
      if (state.status !== "OK" && state.last_known) {
        lastKnownBox.style.display = "block";
        setText("lk-lat", formatNumber(state.last_known.lat, 6));
        setText("lk-lon", formatNumber(state.last_known.lon, 6));
        setText("lk-recorded", state.last_known.timestamp_utc);
        var knownAge = "--";
        if (state.last_known.timestamp_utc && state.timestamp_utc) {
          var recordedAt = Date.parse(state.last_known.timestamp_utc);
          var nowAt = Date.parse(state.timestamp_utc);
          if (!isNaN(recordedAt) && !isNaN(nowAt)) {
            knownAge = Math.max(0, (nowAt - recordedAt) / 1000).toFixed(1);
          }
        }
        setText("lk-age", knownAge);
      } else {
        lastKnownBox.style.display = "none";
      }
    }
  }

  function applyState(state) {
    if (!state || typeof state !== "object") return false;
    if (!STATUS_COLORS[state.status]) return false;

    updatePanel(state);

    // Retry discovery on every poll; a missing map must not be permanent.
    if (map === null) {
      map = findMap();
    }
    if (map === null) {
      return false;
    }

    updateLiveMarker(state);
    updateLastKnownMarker(state);
    updateTrackSegments(state);
    updateProjection(state);
    updateCrossTrack(state);
    return true;
  }

  function pollState() {
    if (requestInProgress) return;
    requestInProgress = true;
    fetch(STATE_URL, { cache: "no-cache" })
      .then(function (response) {
        if (!response.ok) {
          throw new Error("HTTP " + response.status);
        }
        return response.json();
      })
      .then(function (state) {
        var applied = applyState(state);
        if (!initialStateApplied && applied) {
          initialStateApplied = true;
        }
      })
      .catch(function (err) {
        if (window.console && window.console.warn) {
          window.console.warn("Course monitor state fetch failed:", err);
        }
      })
      .finally(function () {
        requestInProgress = false;
      });
  }

  function start() {
    map = findMap();
    pollState();
    window.setInterval(pollState, REFRESH_MS);
  }

  if (document.readyState === "complete") {
    start();
  } else {
    window.addEventListener("load", start);
  }
})();
"""


class MapRenderer:
    def __init__(self, config: AppConfig, course: Course) -> None:
        self.config = config
        self.course = course
        self._html_path = Path(config.map.output)
        self._state_path = self._html_path.parent / (self._html_path.stem + "_state.json")
        self._html_generated = False

    # ------------------------------------------------------------------ public
    def render(self, view: MonitorView) -> Path:
        output = self._html_path
        if not self._html_generated or not output.exists():
            self._generate_html(view)
            self._html_generated = True
        self._update_json_state(view)
        return output

    # ----------------------------------------------------------------- helpers
    def _atomic_write(self, path: Path, text: str) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        temp_path = path.with_name(path.name + ".tmp")
        try:
            temp_path.write_text(text, encoding="utf-8")
            os.replace(temp_path, path)
        except Exception:
            try:
                if temp_path.exists():
                    temp_path.unlink()
            except OSError:
                pass
            raise

    def _initial_center_and_bounds(
        self, view: MonitorView
    ) -> tuple[tuple[float, float], list[list[float]] | None]:
        route_points = [
            point
            for point in (_valid_point(wp.lat, wp.lon) for wp in self.course.waypoints)
            if point is not None
        ]
        track_points = [
            point
            for point in (_valid_point(tp.lat, tp.lon) for tp in view.track)
            if point is not None
        ]

        current = None
        if view.status == MonitorStatus.OK:
            current = _valid_point(view.lat, view.lon)

        last_known = None
        if view.status != MonitorStatus.OK and view.last_known is not None:
            last_known = _valid_point(view.last_known.lat, view.last_known.lon)

        if current is not None:
            center = current
        elif last_known is not None:
            center = last_known
        elif route_points:
            lats = [p[0] for p in route_points]
            lons = [p[1] for p in route_points]
            center = (sum(lats) / len(lats), sum(lons) / len(lons))
        else:
            center = DEFAULT_CENTER

        candidates = list(route_points)
        candidates.extend(track_points)
        if current is not None:
            candidates.append(current)
        if last_known is not None:
            candidates.append(last_known)

        bounds = None
        if len(candidates) >= 2:
            lats = [p[0] for p in candidates]
            lons = [p[1] for p in candidates]
            if len(set(lats)) > 1 or len(set(lons)) > 1:
                bounds = [[min(lats), min(lons)], [max(lats), max(lons)]]
        return center, bounds

    def _build_initial_panel(self, view: MonitorView) -> str:
        status_color = STATUS_COLORS.get(view.status, STATUS_COLORS[MonitorStatus.NO_DATA])
        status_text = html.escape(view.status.value)
        detail_text = html.escape(view.status_detail)
        fix_text = html.escape(view.fix_label)
        mode_text = html.escape(view.mode) if view.mode else "&mdash;"
        if view.armed is None:
            armed_text = "&mdash;"
        else:
            armed_text = "yes" if view.armed else "no"
        sats_text = str(view.satellites) if view.satellites is not None else "&mdash;"
        fix_type_text = str(view.fix_type) if view.fix_type is not None else "&mdash;"

        if view.alert_active and view.alert_text:
            alert_display = "block"
            alert_background = "#fef3f2"
            alert_border = "#d62728"
            alert_color = "#b42318"
            alert_text = "ALERT: " + html.escape(view.alert_text)
        elif view.status != MonitorStatus.OK:
            alert_display = "block"
            alert_background = "#fffaeb"
            alert_border = "#f79009"
            alert_color = "#b54708"
            alert_text = html.escape(view.status.value) + ": " + detail_text
        else:
            alert_display = "none"
            alert_background = "#fffaeb"
            alert_border = "#f79009"
            alert_color = "#b54708"
            alert_text = ""

        if view.status != MonitorStatus.OK and view.last_known is not None:
            lk_display = "block"
            known_age = max(
                0.0,
                (view.timestamp_utc - view.last_known.timestamp_utc).total_seconds(),
            )
            lk_lat = f"{view.last_known.lat:.6f}"
            lk_lon = f"{view.last_known.lon:.6f}"
            lk_recorded = _iso_utc(view.last_known.timestamp_utc)
            lk_age = f"{known_age:.1f}"
        else:
            lk_display = "none"
            lk_lat = "&mdash;"
            lk_lon = "&mdash;"
            lk_recorded = "&mdash;"
            lk_age = "&mdash;"

        return (
            "<div id='course-monitor-panel' style='position:fixed;top:10px;left:10px;"
            "z-index:9999;max-width:390px;padding:12px 14px;"
            "background:rgba(255,255,255,0.96);"
            f"border-left:6px solid {status_color};border-radius:4px;"
            "box-shadow:0 2px 10px rgba(16,24,40,0.25);font-family:monospace;"
            "font-size:12px;color:#101828;line-height:1.55;'>"
            "<div style='font-weight:bold;font-size:13px;margin-bottom:4px;'>"
            "GPS COURSE MONITOR &mdash; <span id='status-value'>"
            f"{status_text}</span></div>"
            f"<div id='status-detail'>{detail_text}</div>"
            "<hr style='border:none;border-top:1px solid #d0d5dd;margin:6px 0;'>"
            f"<div>Course: <span id='course-name'>{html.escape(self.course.name)}</span></div>"
            f"<div>Latitude: <span id='lat-value'>{_fmt(view.lat, 6)}</span>&deg; &nbsp; "
            f"Longitude: <span id='lon-value'>{_fmt(view.lon, 6)}</span>&deg;</div>"
            f"<div>Relative altitude: <span id='alt-value'>{_fmt(view.relative_altitude_m)}</span> m</div>"
            f"<div>Ground speed: <span id='speed-value'>{_fmt(view.ground_speed_mps)}</span> m/s</div>"
            f"<div>Course over ground: <span id='cog-value'>{_fmt(view.course_over_ground_deg)}</span> deg</div>"
            f"<div>GPS fix: <span id='fix-value'>{fix_text}</span> "
            f"(type <span id='fix-type'>{fix_type_text}</span>) &nbsp; "
            f"Satellites: <span id='sats-value'>{sats_text}</span></div>"
            f"<div>EPH: <span id='eph-value'>{_fmt(view.eph_m)}</span> m &nbsp; "
            f"EPV: <span id='epv-value'>{_fmt(view.epv_m)}</span> m</div>"
            f"<div>Last position update: <span id='last-update'>{_iso_utc(view.last_update_utc)}</span></div>"
            f"<div>Age: <span id='age-value'>{_fmt(view.age_s)}</span> s</div>"
            "<div>Cross-track error: <b><span id='xt-value'>"
            f"{_fmt(view.cross_track_m)}</span> m</b> / threshold "
            f"<span id='xt-threshold'>{_fmt(view.threshold_m)}</span> m</div>"
            "<div>Vehicle mode (last heartbeat): <span id='mode-value'>"
            f"{mode_text}</span> &nbsp; Armed: <span id='armed-value'>{armed_text}</span></div>"
            f"<div>Map rendered: <span id='map-timestamp'>{_iso_utc(view.timestamp_utc)}</span></div>"
            f"<div>Threshold: <span id='threshold-value'>{_fmt(view.threshold_m)}</span> m &nbsp; "
            f"Hysteresis: <span id='hysteresis-value'>{_fmt(view.hysteresis_m)}</span> m</div>"
            f"<div id='alert-box' style='margin-top:8px;padding:6px;display:{alert_display};"
            f"background:{alert_background};border:1px solid {alert_border};"
            f"color:{alert_color};font-weight:bold;'>"
            f"<span id='alert-text'>{alert_text}</span></div>"
            f"<div id='last-known-box' style='margin-top:8px;padding:6px;"
            f"background:#f2f4f7;border:1px solid #98a2b3;display:{lk_display};'>"
            "<b>LAST KNOWN &mdash; NOT CURRENT</b><br>"
            f"lat <span id='lk-lat'>{lk_lat}</span>, lon <span id='lk-lon'>{lk_lon}</span><br>"
            f"recorded <span id='lk-recorded'>{lk_recorded}</span><br>"
            f"age <span id='lk-age'>{lk_age}</span> s</div>"
            "<div style='margin-top:8px;color:#475467;'>READ-ONLY MONITOR &mdash; "
            "no commands are sent to the UAV</div>"
            "</div>"
        )

    def _build_legend(self) -> str:
        return (
            "<div style='position:fixed;bottom:16px;left:10px;z-index:9999;"
            "padding:8px 10px;background:rgba(255,255,255,0.94);"
            "border:1px solid #d0d5dd;border-radius:4px;font-family:monospace;"
            "font-size:11px;color:#101828;line-height:1.5;'>"
            "<b>Legend</b><br>"
            "<span style='color:#1f5fa8;'>&#9473;&#9473;</span> intended route<br>"
            "<span style='color:#ff7f0e;'>&#9473;&#9473;</span> nearest course leg<br>"
            "<span style='color:#2ca02c;'>&#9473;&#9473;</span> traveled track<br>"
            "<span style='color:#16803c;'>&#9679;</span> current position (live)<br>"
            "<span style='color:#98a2b3;'>&#9679;</span> last known (not current)<br>"
            "<span style='color:#d62728;'>&#9477;&#9477;</span> cross-track offset<br>"
            "Units: m (metres), m/s, deg (degrees), s (seconds)"
            "</div>"
        )

    def _generate_html(self, view: MonitorView) -> None:
        route_coords: list[list[float]] = []
        for waypoint in self.course.waypoints:
            point = _valid_point(waypoint.lat, waypoint.lon)
            if point is not None:
                route_coords.append([point[0], point[1]])

        center, bounds = self._initial_center_and_bounds(view)
        zoom_start = self.config.map.zoom_start if (route_coords or bounds) else DEFAULT_CENTER_ZOOM

        course_map = folium.Map(
            location=[center[0], center[1]],
            zoom_start=zoom_start,
            tiles=self.config.map.tiles,
            control_scale=True,
        )

        if len(route_coords) >= 2:
            folium.PolyLine(
                locations=route_coords,
                color="#1f5fa8",
                weight=5,
                opacity=0.85,
                tooltip="Intended route",
            ).add_to(course_map)

        for index, waypoint in enumerate(self.course.waypoints):
            point = _valid_point(waypoint.lat, waypoint.lon)
            if point is None:
                continue
            label = waypoint.name or f"Waypoint {index + 1}"
            popup = (
                f"<b>{html.escape(label)}</b><br>"
                f"lat {point[0]:.6f}, lon {point[1]:.6f}"
            )
            folium.CircleMarker(
                location=[point[0], point[1]],
                radius=4,
                color="#1f5fa8",
                fill=True,
                fill_color="#1f5fa8",
                fill_opacity=0.9,
                tooltip=f"{label} ({index + 1})",
                popup=folium.Popup(popup, max_width=300),
            ).add_to(course_map)

        course_map.get_root().html.add_child(folium.Element(self._build_initial_panel(view)))
        course_map.get_root().html.add_child(folium.Element(self._build_legend()))

        course_segments: list[list[list[float]] | None] = []
        for segment in self.course.segments:
            segment_start = _valid_point(segment[0].lat, segment[0].lon)
            segment_end = _valid_point(segment[1].lat, segment[1].lon)
            if segment_start is None or segment_end is None:
                # Keep index alignment with course.segments; JS skips nulls.
                course_segments.append(None)
            else:
                course_segments.append(
                    [
                        [segment_start[0], segment_start[1]],
                        [segment_end[0], segment_end[1]],
                    ]
                )

        refresh_ms = max(500, int(round(self.config.map.refresh_s * 1000.0)))
        script = _JS_TEMPLATE
        script = script.replace("__STATE_URL__", json.dumps(self._state_path.name))
        script = script.replace("__REFRESH_MS__", str(refresh_ms))
        script = script.replace("__COURSE_SEGMENTS__", json.dumps(course_segments))
        course_map.get_root().html.add_child(
            folium.Element("<script>" + script + "</script>")
        )

        if bounds is not None:
            course_map.fit_bounds(bounds)

        self._atomic_write(self._html_path, course_map.get_root().render())

    def _serialize_view(self, view: MonitorView) -> dict:
        track_segments: dict[str, dict] = {}
        for point in view.track:
            key = str(int(point.segment))
            group = track_segments.setdefault(key, {"points": []})
            group["points"].append(
                {
                    "lat": _json_float(point.lat),
                    "lon": _json_float(point.lon),
                    "timestamp_utc": _json_iso(point.timestamp_utc),
                    "segment": _json_int(point.segment),
                }
            )

        projection = None
        if view.projection is not None:
            projection = {
                "distance_m": _json_float(view.projection.distance_m),
                "segment_index": _json_int(view.projection.segment_index),
                "nearest_lat": _json_float(view.projection.nearest_lat),
                "nearest_lon": _json_float(view.projection.nearest_lon),
            }

        last_known = None
        if view.last_known is not None:
            last_known = {
                "lat": _json_float(view.last_known.lat),
                "lon": _json_float(view.last_known.lon),
                "timestamp_utc": _json_iso(view.last_known.timestamp_utc),
                "segment": _json_int(view.last_known.segment),
            }

        return {
            "status": view.status.value,
            "status_detail": view.status_detail,
            "lat": _json_float(view.lat),
            "lon": _json_float(view.lon),
            "relative_altitude_m": _json_float(view.relative_altitude_m),
            "ground_speed_mps": _json_float(view.ground_speed_mps),
            "course_over_ground_deg": _json_float(view.course_over_ground_deg),
            "fix_type": _json_int(view.fix_type),
            "fix_label": view.fix_label,
            "satellites": _json_int(view.satellites),
            "eph_m": _json_float(view.eph_m),
            "epv_m": _json_float(view.epv_m),
            "last_update_utc": _json_iso(view.last_update_utc),
            "age_s": _json_float(view.age_s),
            "cross_track_m": _json_float(view.cross_track_m),
            "threshold_m": _json_float(view.threshold_m),
            "hysteresis_m": _json_float(view.hysteresis_m),
            "projection": projection,
            "alert_active": view.alert_active,
            "alert_text": view.alert_text,
            "track_segments": track_segments,
            "last_known": last_known,
            "mode": view.mode,
            "armed": view.armed,
            "timestamp_utc": _json_iso(view.timestamp_utc),
        }

    def _update_json_state(self, view: MonitorView) -> None:
        state = self._serialize_view(view)
        payload = json.dumps(state, indent=2, allow_nan=False)
        self._atomic_write(self._state_path, payload)
