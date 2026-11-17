from __future__ import annotations

import html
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


def _fmt(value: float | None, digits: int = 1, unit: str = "") -> str:
    if value is None:
        return "&mdash;"
    return f"{value:.{digits}f}{unit}"


def _iso_utc(value) -> str:
    if value is None:
        return "&mdash;"
    return value.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


class MapRenderer:
    def __init__(self, config: AppConfig, course: Course) -> None:
        self.config = config
        self.course = course

    def render(self, view: MonitorView) -> Path:
        route_coords = [(point.lat, point.lon) for point in self.course.waypoints]
        track_coords = [(point.lat, point.lon) for point in view.track]
        track_segments: dict[int, list[tuple[float, float]]] = {}
        for point in view.track:
            track_segments.setdefault(point.segment, []).append((point.lat, point.lon))
        last_known_coords = (
            (view.last_known.lat, view.last_known.lon) if view.last_known is not None else None
        )

        current_coords = None
        if view.status == MonitorStatus.OK and view.lat is not None and view.lon is not None:
            current_coords = (view.lat, view.lon)

        center = current_coords or last_known_coords or route_coords[0]
        course_map = folium.Map(
            location=[center[0], center[1]],
            zoom_start=self.config.map.zoom_start,
            tiles=self.config.map.tiles,
            control_scale=True,
        )

        folium.PolyLine(
            locations=route_coords,
            color="#1f5fa8",
            weight=5,
            opacity=0.85,
            tooltip="Intended route",
        ).add_to(course_map)

        for index, waypoint in enumerate(self.course.waypoints):
            label = waypoint.name or f"Waypoint {index + 1}"
            popup = (
                f"<b>{html.escape(label)}</b><br>"
                f"lat {waypoint.lat:.6f}, lon {waypoint.lon:.6f}"
            )
            folium.CircleMarker(
                location=[waypoint.lat, waypoint.lon],
                radius=4,
                color="#1f5fa8",
                fill=True,
                fill_color="#1f5fa8",
                fill_opacity=0.9,
                tooltip=f"{label} ({index + 1})",
                popup=folium.Popup(popup, max_width=300),
            ).add_to(course_map)

        if view.projection is not None and view.status == MonitorStatus.OK:
            segment = self.course.segments[view.projection.segment_index]
            folium.PolyLine(
                locations=[(segment[0].lat, segment[0].lon), (segment[1].lat, segment[1].lon)],
                color="#ff7f0e",
                weight=7,
                opacity=0.9,
                tooltip=f"Nearest course leg (segment {view.projection.segment_index + 1})",
            ).add_to(course_map)

        for segment_coords in track_segments.values():
            if len(segment_coords) >= 2:
                folium.PolyLine(
                    locations=segment_coords,
                    color="#2ca02c",
                    weight=4,
                    opacity=0.9,
                    tooltip="Traveled track",
                ).add_to(course_map)

        if current_coords is not None and view.projection is not None and view.cross_track_m is not None:
            if view.cross_track_m >= 1.0:
                folium.PolyLine(
                    locations=[current_coords, (view.projection.nearest_lat, view.projection.nearest_lon)],
                    color="#d62728",
                    weight=3,
                    opacity=0.9,
                    dash_array="6,6",
                    tooltip=f"Cross-track error {view.cross_track_m:.1f} m",
                ).add_to(course_map)

        if current_coords is not None:
            current_color = "#d62728" if view.alert_active else "#16803c"
            popup = (
                "<b>Current position (live)</b><br>"
                f"lat {view.lat:.6f}, lon {view.lon:.6f}<br>"
                f"fix {html.escape(view.fix_label)}<br>"
                f"age {_fmt(view.age_s)} s"
            )
            folium.CircleMarker(
                location=[current_coords[0], current_coords[1]],
                radius=9,
                color=current_color,
                weight=3,
                fill=True,
                fill_color=current_color,
                fill_opacity=0.9,
                tooltip="Current position (live)",
                popup=folium.Popup(popup, max_width=300),
            ).add_to(course_map)

        if view.status != MonitorStatus.OK and last_known_coords is not None and view.last_known is not None:
            known_age = max(
                0.0,
                (view.timestamp_utc - view.last_known.timestamp_utc).total_seconds(),
            )
            popup = (
                "<b>LAST KNOWN POSITION &mdash; NOT CURRENT</b><br>"
                f"lat {view.last_known.lat:.6f}, lon {view.last_known.lon:.6f}<br>"
                f"recorded {_iso_utc(view.last_known.timestamp_utc)}<br>"
                f"age {known_age:.1f} s"
            )
            folium.CircleMarker(
                location=[last_known_coords[0], last_known_coords[1]],
                radius=8,
                color="#667085",
                weight=2,
                fill=True,
                fill_color="#98a2b3",
                fill_opacity=0.35,
                tooltip="LAST KNOWN &mdash; NOT CURRENT",
                popup=folium.Popup(popup, max_width=320),
            ).add_to(course_map)

        status_color = STATUS_COLORS[view.status]
        alert_html = ""
        if view.alert_active and view.alert_text:
            alert_html = (
                "<div style='margin-top:8px;padding:6px;background:#fef3f2;"
                "border:1px solid #d62728;color:#b42318;font-weight:bold;'>"
                f"ALERT: {html.escape(view.alert_text)}</div>"
            )
        elif view.status != MonitorStatus.OK:
            alert_html = (
                "<div style='margin-top:8px;padding:6px;background:#fffaeb;"
                "border:1px solid #f79009;color:#b54708;font-weight:bold;'>"
                f"{html.escape(view.status.value)}: {html.escape(view.status_detail)}</div>"
            )

        last_known_html = ""
        if view.status != MonitorStatus.OK and view.last_known is not None:
            known_age = max(
                0.0,
                (view.timestamp_utc - view.last_known.timestamp_utc).total_seconds(),
            )
            last_known_html = (
                "<div style='margin-top:8px;padding:6px;background:#f2f4f7;border:1px solid #98a2b3;'>"
                "<b>LAST KNOWN &mdash; NOT CURRENT</b><br>"
                f"lat {view.last_known.lat:.6f}, lon {view.last_known.lon:.6f}<br>"
                f"recorded {_iso_utc(view.last_known.timestamp_utc)}<br>"
                f"age {known_age:.1f} s"
                "</div>"
            )

        panel = (
            "<div style='position:fixed;top:10px;left:10px;z-index:9999;"
            "max-width:390px;padding:12px 14px;background:rgba(255,255,255,0.96);"
            f"border-left:6px solid {status_color};border-radius:4px;"
            "box-shadow:0 2px 10px rgba(16,24,40,0.25);font-family:monospace;font-size:12px;"
            "color:#101828;line-height:1.55;'>"
            "<div style='font-weight:bold;font-size:13px;margin-bottom:4px;'>"
            f"GPS COURSE MONITOR &mdash; {html.escape(view.status.value)}</div>"
            f"<div>{html.escape(view.status_detail)}</div>"
            "<hr style='border:none;border-top:1px solid #d0d5dd;margin:6px 0;'>"
            f"Course: {html.escape(self.course.name)}<br>"
            f"Latitude: {_fmt(view.lat, 6)}&deg; &nbsp; Longitude: {_fmt(view.lon, 6)}&deg;<br>"
            f"Relative altitude: {_fmt(view.relative_altitude_m)} m<br>"
            f"Ground speed: {_fmt(view.ground_speed_mps)} m/s<br>"
            f"Course over ground: {_fmt(view.course_over_ground_deg)} deg<br>"
            f"GPS fix: {html.escape(view.fix_label)} &nbsp; Satellites: {view.satellites if view.satellites is not None else '&mdash;'}<br>"
            f"EPH: {_fmt(view.eph_m)} m &nbsp; EPV: {_fmt(view.epv_m)} m<br>"
            f"Last position update: {_iso_utc(view.last_update_utc)}<br>"
            f"Age: {_fmt(view.age_s)} s<br>"
            f"Cross-track error: <b>{_fmt(view.cross_track_m)} m</b> / threshold {_fmt(view.threshold_m)} m<br>"
            f"Vehicle mode (last heartbeat): {html.escape(view.mode) if view.mode else '&mdash;'} &nbsp; "
            f"Armed: {('yes' if view.armed else 'no') if view.armed is not None else '&mdash;'}<br>"
            f"Map rendered: {_iso_utc(view.timestamp_utc)}<br>"
            f"Threshold: {_fmt(view.threshold_m)} m &nbsp; Hysteresis: {_fmt(view.hysteresis_m)} m"
            f"{alert_html}{last_known_html}"
            "<div style='margin-top:8px;color:#475467;'>READ-ONLY MONITOR &mdash; no commands are sent to the UAV</div>"
            "</div>"
        )
        course_map.get_root().html.add_child(folium.Element(panel))

        legend = (
            "<div style='position:fixed;bottom:16px;left:10px;z-index:9999;"
            "padding:8px 10px;background:rgba(255,255,255,0.94);border:1px solid #d0d5dd;"
            "border-radius:4px;font-family:monospace;font-size:11px;color:#101828;line-height:1.5;'>"
            "<b>Legend</b><br>"
            "<span style='color:#1f5fa8;'>━━</span> intended route<br>"
            "<span style='color:#ff7f0e;'>━━</span> nearest course leg<br>"
            "<span style='color:#2ca02c;'>━━</span> traveled track<br>"
            "<span style='color:#16803c;'>●</span> current position (live)<br>"
            "<span style='color:#98a2b3;'>●</span> last known (not current)<br>"
            "<span style='color:#d62728;'>┅┅</span> cross-track offset<br>"
            "Units: m (metres), m/s, deg (degrees), s (seconds)"
            "</div>"
        )
        course_map.get_root().html.add_child(folium.Element(legend))

        refresh_ms = max(500, int(round(self.config.map.refresh_s * 1000.0)))
        course_map.get_root().html.add_child(
            folium.Element(
                "<script>"
                f"window.setTimeout(function(){{window.location.reload();}}, {refresh_ms});"
                "</script>"
            )
        )

        all_points = list(route_coords)
        all_points.extend(track_coords)
        if current_coords is not None:
            all_points.append(current_coords)
        if last_known_coords is not None:
            all_points.append(last_known_coords)
        lats = [point[0] for point in all_points]
        lons = [point[1] for point in all_points]
        if max(lats) - min(lats) > 1e-7 or max(lons) - min(lons) > 1e-7:
            course_map.fit_bounds([[min(lats), min(lons)], [max(lats), max(lons)]])

        output = self.config.map.output
        output.parent.mkdir(parents=True, exist_ok=True)
        temp_path = output.with_name(output.name + ".tmp")
        temp_path.write_text(course_map.get_root().render(), encoding="utf-8")
        os.replace(temp_path, output)
        return output
