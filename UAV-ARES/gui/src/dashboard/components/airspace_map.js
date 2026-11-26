/**
 * UAV Defense Platform Ground Dashboard
 * Airspace Overview Map Component
 *
 * Implements 100% offline, local-coordinate projection rendering on HTML5 Canvas.
 * No external tile services (OpenStreetMap, Mapbox, Google Maps are forbidden in isolated lab).
 *
 * Layers:
 * - Local dark satellite/radar tactical grid
 * - Geofence boundary polygon (R14)
 * - Planned mission route (waypoints)
 * - Actual flown track
 * - Launch station (GCS Node 3)
 * - Photo trigger waypoint (SC11)
 * - Anomaly markers (position jump, deviation point)
 * - Own UAV reported position with heading vector
 * - Digital twin expected position
 */

import { ICONS } from '../icons.js';
import { formatCoordinates, formatMetric } from '../utils/formatters.js';

export class AirspaceMapComponent {
  /**
   * @param {Object} options
   * @param {HTMLElement} options.container
   * @param {Object} options.mapData
   * @param {import('../state/dashboard_state.js').DashboardState} options.state
   */
  constructor({ container, mapData, state }) {
    this.container = container;
    this.mapData = mapData;
    this.state = state;

    this.zoom = 1.0;
    this.panX = 0;
    this.panY = 0;
    this.isDragging = false;
    this.dragStartX = 0;
    this.dragStartY = 0;

    // Center reference (Alexandria / Heliopolis demo coordinates: lat 31.238, lon 30.046)
    this.centerLat = 31.238;
    this.centerLon = 30.046;
    // Live data: start centred on the aircraft instead of the demo location.
    if (state?.vehicleState?.lat != null && state?.vehicleState?.lon != null) {
      this.centerLat = state.vehicleState.lat;
      this.centerLon = state.vehicleState.lon;
    }
    this.scale = 45000; // pixels per degree

    this.canvas = null;
    this.ctx = null;
    this.animFrameId = null;
    this.radarAngle = 0;
  }

  render() {
    this.container.innerHTML = `
      <div class="map-card" role="region" aria-label="Airspace Overview Map">
        <div class="card-header-bar">
          <div class="card-header-title">
            ${ICONS.mapPin}
            <span>Airspace Overview</span>
            <span class="badge badge-info" style="font-size:10px; margin-left:6px;">Local Tactical Grid</span>
          </div>
          <div class="card-header-actions" style="font-size:11px; color:var(--text-muted);">
            <span id="map-coords-readout">${formatCoordinates(this.state.vehicleState?.lat, this.state.vehicleState?.lon)}</span>
          </div>
        </div>

        <div class="map-viewport" id="map-viewport">
          <canvas id="airspace-canvas" class="map-canvas-layer"></canvas>

          <!-- Controls Overlay -->
          <div class="map-controls-overlay">
            <button class="map-btn" id="map-zoom-in" title="Zoom In" aria-label="Zoom In">
              ${ICONS.zoomIn}
            </button>
            <button class="map-btn" id="map-zoom-out" title="Zoom Out" aria-label="Zoom Out">
              ${ICONS.zoomOut}
            </button>
            <button class="map-btn" id="map-recenter" title="Recenter on UAV" aria-label="Recenter">
              ${ICONS.compass}
            </button>
          </div>

          <!-- Legend Overlay -->
          <div class="map-legend-overlay">
            <div class="legend-item">
              <span class="legend-symbol threat"></span>
              <span>Anomaly Location</span>
            </div>
            <div class="legend-item">
              <span class="legend-symbol friendly"></span>
              <span>Own UAV (UAV-01)</span>
            </div>
            <div class="legend-item">
              <span class="legend-symbol asset"></span>
              <span>Ground Station (GCS)</span>
            </div>
            <div class="legend-item">
              <span class="legend-symbol restricted"></span>
              <span>Geofence Boundary (R14)</span>
            </div>
          </div>
        </div>
      </div>
    `;

    this.canvas = this.container.querySelector('#airspace-canvas');
    this.ctx = this.canvas.getContext('2d');

    this.setupListeners();
    this.resizeCanvas();
    this.startAnimationLoop();
  }

  setupListeners() {
    const zoomInBtn = this.container.querySelector('#map-zoom-in');
    const zoomOutBtn = this.container.querySelector('#map-zoom-out');
    const recenterBtn = this.container.querySelector('#map-recenter');
    const viewport = this.container.querySelector('#map-viewport');

    zoomInBtn.addEventListener('click', () => {
      this.zoom = Math.min(3.0, this.zoom * 1.25);
    });

    zoomOutBtn.addEventListener('click', () => {
      this.zoom = Math.max(0.4, this.zoom * 0.8);
    });

    recenterBtn.addEventListener('click', () => {
      this.recenter();
    });

    // Drag to pan
    viewport.addEventListener('mousedown', (e) => {
      this.isDragging = true;
      this.dragStartX = e.clientX - this.panX;
      this.dragStartY = e.clientY - this.panY;
    });

    window.addEventListener('mousemove', (e) => {
      if (!this.isDragging) return;
      this.panX = e.clientX - this.dragStartX;
      this.panY = e.clientY - this.dragStartY;
    });

    window.addEventListener('mouseup', () => {
      this.isDragging = false;
    });

    // Wheel zoom
    viewport.addEventListener('wheel', (e) => {
      e.preventDefault();
      const delta = e.deltaY > 0 ? 0.9 : 1.1;
      this.zoom = Math.min(3.5, Math.max(0.4, this.zoom * delta));
    }, { passive: false });

    // Handle map click to select anomaly incident
    this.canvas.addEventListener('click', (e) => {
      this.handleCanvasClick(e);
    });

    window.addEventListener('resize', () => {
      this.resizeCanvas();
    });
  }

  recenter() {
    this.zoom = 1.0;
    this.panX = 0;
    this.panY = 0;
    if (this.state.vehicleState?.lat) {
      this.centerLat = this.state.vehicleState.lat;
      this.centerLon = this.state.vehicleState.lon;
    }
  }

  resizeCanvas() {
    if (!this.canvas) return;
    const rect = this.canvas.parentElement.getBoundingClientRect();
    this.canvas.width = rect.width * (window.devicePixelRatio || 1);
    this.canvas.height = rect.height * (window.devicePixelRatio || 1);
    this.ctx.scale(window.devicePixelRatio || 1, window.devicePixelRatio || 1);
  }

  // Converts geographic (lat, lon) to canvas (x, y)
  latLonToCanvas(lat, lon, width, height) {
    const cx = width / 2 + this.panX;
    const cy = height / 2 + this.panY;
    // lon increases eastward (x+), lat increases northward (y-)
    const x = cx + (lon - this.centerLon) * this.scale * this.zoom;
    const y = cy - (lat - this.centerLat) * this.scale * this.zoom;
    return { x, y };
  }

  handleCanvasClick(e) {
    if (!this.canvas) return;
    const rect = this.canvas.getBoundingClientRect();
    const clickX = e.clientX - rect.left;
    const clickY = e.clientY - rect.top;

    // Check if clicked near anomaly point
    if (this.mapData?.anomaly_location) {
      const pos = this.latLonToCanvas(
        this.mapData.anomaly_location.lat,
        this.mapData.anomaly_location.lon,
        rect.width,
        rect.height
      );
      const dist = Math.hypot(clickX - pos.x, clickY - pos.y);
      if (dist < 25) {
        // Find corresponding critical incident
        const crit = this.state.incidents.find((i) => i.rule_id === 'R10' || i.severity === 'CRITICAL');
        if (crit) {
          this.state.setSelectedIncident(crit.incident_id);
        }
      }
    }
  }

  startAnimationLoop() {
    const renderFrame = () => {
      this.draw();
      this.radarAngle = (this.radarAngle + 0.02) % (Math.PI * 2);
      this.animFrameId = requestAnimationFrame(renderFrame);
    };
    this.animFrameId = requestAnimationFrame(renderFrame);
  }

  destroy() {
    if (this.animFrameId) {
      cancelAnimationFrame(this.animFrameId);
    }
  }

  draw() {
    if (!this.ctx || !this.canvas) return;
    const width = this.canvas.width / (window.devicePixelRatio || 1);
    const height = this.canvas.height / (window.devicePixelRatio || 1);
    const ctx = this.ctx;

    // 1. Dark tactical satellite background
    ctx.fillStyle = '#060a14';
    ctx.fillRect(0, 0, width, height);

    // Subtle tactical grid
    ctx.strokeStyle = 'rgba(28, 43, 77, 0.4)';
    ctx.lineWidth = 1;
    const gridSize = 40 * this.zoom;
    const startX = (width / 2 + this.panX) % gridSize;
    const startY = (height / 2 + this.panY) % gridSize;

    for (let x = startX; x < width; x += gridSize) {
      ctx.beginPath();
      ctx.moveTo(x, 0);
      ctx.lineTo(x, height);
      ctx.stroke();
    }
    for (let y = startY; y < height; y += gridSize) {
      ctx.beginPath();
      ctx.moveTo(0, y);
      ctx.lineTo(width, y);
      ctx.stroke();
    }

    // 2. Geofence Boundary Polygon (R14)
    if (this.mapData?.geofence_boundary) {
      ctx.save();
      ctx.setLineDash([6, 6]);
      ctx.strokeStyle = 'rgba(56, 189, 248, 0.55)';
      ctx.fillStyle = 'rgba(56, 189, 248, 0.04)';
      ctx.lineWidth = 2;
      ctx.beginPath();
      this.mapData.geofence_boundary.forEach((pt, idx) => {
        const { x, y } = this.latLonToCanvas(pt.lat, pt.lon, width, height);
        if (idx === 0) ctx.moveTo(x, y);
        else ctx.lineTo(x, y);
      });
      ctx.closePath();
      ctx.fill();
      ctx.stroke();
      ctx.restore();
    }

    // 3. Planned Mission Route
    if (this.mapData?.planned_route) {
      ctx.save();
      ctx.setLineDash([4, 4]);
      ctx.strokeStyle = 'rgba(148, 163, 184, 0.5)';
      ctx.lineWidth = 1.5;
      ctx.beginPath();
      this.mapData.planned_route.forEach((wp, idx) => {
        const { x, y } = this.latLonToCanvas(wp.lat, wp.lon, width, height);
        if (idx === 0) ctx.moveTo(x, y);
        else ctx.lineTo(x, y);
      });
      ctx.stroke();

      // Waypoint circles
      ctx.setLineDash([]);
      this.mapData.planned_route.forEach((wp) => {
        const { x, y } = this.latLonToCanvas(wp.lat, wp.lon, width, height);
        ctx.fillStyle = 'rgba(148, 163, 184, 0.8)';
        ctx.beginPath();
        ctx.arc(x, y, 3, 0, Math.PI * 2);
        ctx.fill();
      });
      ctx.restore();
    }

    // 4. Actual Flown Track
    if (this.mapData?.actual_track) {
      ctx.save();
      ctx.strokeStyle = '#00d2ff';
      ctx.lineWidth = 2.5;
      ctx.beginPath();
      this.mapData.actual_track.forEach((pt, idx) => {
        const { x, y } = this.latLonToCanvas(pt.lat, pt.lon, width, height);
        if (idx === 0) ctx.moveTo(x, y);
        else ctx.lineTo(x, y);
      });
      ctx.stroke();
      ctx.restore();
    }

    // 5. Launch Station (GCS)
    if (this.mapData?.home_launch) {
      const { x, y } = this.latLonToCanvas(this.mapData.home_launch.lat, this.mapData.home_launch.lon, width, height);
      ctx.fillStyle = '#3b82f6';
      ctx.beginPath();
      ctx.arc(x, y, 6, 0, Math.PI * 2);
      ctx.fill();
      ctx.fillStyle = '#93c5fd';
      ctx.font = '10px var(--font-sans)';
      ctx.fillText('GCS Node 3', x + 8, y + 4);
    }

    // 6. Photo Target Waypoint
    if (this.mapData?.photo_target) {
      const { x, y } = this.latLonToCanvas(this.mapData.photo_target.lat, this.mapData.photo_target.lon, width, height);
      ctx.strokeStyle = '#10b981';
      ctx.lineWidth = 2;
      ctx.strokeRect(x - 6, y - 6, 12, 12);
      ctx.fillStyle = '#34d399';
      ctx.font = '10px var(--font-sans)';
      ctx.fillText('Target (WP03)', x + 8, y + 4);
    }

    // 7. Anomaly Location Marker (e.g. R10 Position Jump)
    if (this.mapData?.anomaly_location) {
      const { x, y } = this.latLonToCanvas(this.mapData.anomaly_location.lat, this.mapData.anomaly_location.lon, width, height);

      // Pulsing radar rings
      const pulseRadius = 15 + Math.sin(this.radarAngle * 2) * 5;
      ctx.strokeStyle = 'rgba(239, 68, 68, 0.35)';
      ctx.lineWidth = 1.5;
      ctx.beginPath();
      ctx.arc(x, y, pulseRadius * 1.6, 0, Math.PI * 2);
      ctx.stroke();

      ctx.strokeStyle = 'rgba(239, 68, 68, 0.7)';
      ctx.beginPath();
      ctx.arc(x, y, pulseRadius, 0, Math.PI * 2);
      ctx.stroke();

      ctx.fillStyle = '#ef4444';
      ctx.beginPath();
      ctx.arc(x, y, 6, 0, Math.PI * 2);
      ctx.fill();

      ctx.fillStyle = '#fca5a5';
      ctx.font = 'bold 11px var(--font-sans)';
      // Label comes from the data (live: the rule id). It used to say "R10 Jump" for every anomaly.
      const anomalyLabel = this.mapData.anomaly_location.label;
      ctx.fillText(anomalyLabel ? `Anomaly Location (${anomalyLabel})` : 'Anomaly Location', x + 10, y + 4);
    }

    // 8. Digital Twin Expected Position
    if (this.mapData?.twin_expected) {
      const { x, y } = this.latLonToCanvas(this.mapData.twin_expected.lat, this.mapData.twin_expected.lon, width, height);
      ctx.strokeStyle = 'rgba(0, 210, 255, 0.4)';
      ctx.setLineDash([2, 2]);
      ctx.strokeRect(x - 7, y - 7, 14, 14);
      ctx.setLineDash([]);
    }

    // 9. Own UAV Reported Position with Radar Cone & Heading
    const uavLat = this.state.vehicleState?.lat || this.mapData?.current_uav?.lat || 31.2382;
    const uavLon = this.state.vehicleState?.lon || this.mapData?.current_uav?.lon || 30.0468;
    const headingDeg = this.state.vehicleState?.heading_deg || 46.5;

    const uavPos = this.latLonToCanvas(uavLat, uavLon, width, height);

    // Radar sensor sweep sector
    ctx.save();
    ctx.translate(uavPos.x, uavPos.y);
    const headingRad = (headingDeg - 90) * (Math.PI / 180);
    ctx.rotate(headingRad);

    const sweepGradient = ctx.createRadialGradient(0, 0, 5, 0, 0, 60);
    sweepGradient.addColorStop(0, 'rgba(0, 210, 255, 0.3)');
    sweepGradient.addColorStop(1, 'rgba(0, 210, 255, 0.0)');
    ctx.fillStyle = sweepGradient;
    ctx.beginPath();
    ctx.moveTo(0, 0);
    ctx.arc(0, 0, 55, -Math.PI / 4, Math.PI / 4);
    ctx.closePath();
    ctx.fill();

    // Drone symbol
    ctx.fillStyle = '#00d2ff';
    ctx.beginPath();
    ctx.arc(0, 0, 7, 0, Math.PI * 2);
    ctx.fill();

    // Quad/Fixed-wing crossarms
    ctx.strokeStyle = '#ffffff';
    ctx.lineWidth = 2;
    ctx.beginPath();
    ctx.moveTo(-10, 0);
    ctx.lineTo(12, 0);
    ctx.stroke();

    ctx.restore();

    // UAV text label
    ctx.fillStyle = '#00d2ff';
    ctx.font = 'bold 11px var(--font-sans)';
    ctx.fillText('UAV-01 (Active)', uavPos.x + 12, uavPos.y - 6);
  }
}
