/**
 * UAV Defense Platform Ground Dashboard
 * Views Manager Component
 *
 * Implements Section 6.A & Multi-page navigation:
 * - Overview (composed view per screenshot)
 * - Alerts (expanded incident management & forensic audit log)
 * - UAVs (single vehicle telemetry & battery return energy R13)
 * - Defense (read-only R01-R16 rule set & arbiter status)
 * - Analytics (risk score formula, components & rate metrics)
 * - Settings (display preferences only; safety rules non-configurable)
 */

import { ICONS } from '../icons.js';
import { SummaryCardsComponent } from './summary_cards.js';
import { AirspaceMapComponent } from './airspace_map.js';
import { RecentActivityComponent } from './recent_activity.js';
import { IncidentsQueueComponent } from './incidents_queue.js';
import { IncidentDetailsComponent } from './incident_details.js';
import { formatMetric, formatCoordinates, formatDataAge, formatUtcTime } from '../utils/formatters.js';
import { escapeHtml } from '../utils/sanitizers.js';

export class ViewsManager {
  /**
   * @param {Object} options
   * @param {HTMLElement} options.container
   * @param {import('../state/dashboard_state.js').DashboardState} options.state
   * @param {import('../data/data_source.js').DataSource} options.dataSource
   */
  constructor({ container, state, dataSource }) {
    this.container = container;
    this.state = state;
    this.dataSource = dataSource;

    this.activeMapComponent = null;
  }

  render() {
    const page = this.state.activePage || 'overview';

    if (this.activeMapComponent) {
      this.activeMapComponent.destroy();
      this.activeMapComponent = null;
    }

    if (page === 'overview') {
      this.renderOverview();
    } else if (page === 'alerts') {
      this.renderAlerts();
    } else if (page === 'uavs') {
      this.renderUAVs();
    } else if (page === 'defense') {
      this.renderDefense();
    } else if (page === 'analytics') {
      this.renderAnalytics();
    } else if (page === 'settings') {
      this.renderSettings();
    } else {
      this.renderOverview();
    }
  }

  renderOverview() {
    // Demo injection controls create simulated incidents, so they are hidden with live data.
    const demoBarStyle = this.state.connectionState === 'LIVE' ? 'display:none' : '';
    this.container.innerHTML = `
      <div class="overview-layout-container">
        <div class="overview-main-col">
          <!-- Demo Simulation Control Bar -->
          <div class="demo-tools-bar" role="toolbar" aria-label="Simulation Controls" style="${demoBarStyle}">
            <div class="demo-tools-label">
              ${ICONS.warning}
              <span>DEMO SCENARIO CONTROLS (Simulated Fixtures — Not Live Telemetry)</span>
            </div>
            <div class="demo-tools-actions">
              <button class="btn-demo-inject" id="btn-inject-crit" title="Inject simulated R02 Heartbeat Loss Critical Alert">
                + Simulate Critical (R02)
              </button>
              <button class="btn-demo-inject" id="btn-escalate-warn" title="Simulate Warning escalating to Critical (Rule 4.4)">
                &uarr; Simulate Escalation (R16 &rarr; Crit)
              </button>
              <button class="btn-secondary" id="btn-refresh-view" style="font-size:11px; padding:4px 8px;" title="Re-fetch snapshot from data source">
                ${ICONS.refresh} Refresh
              </button>
            </div>
          </div>

          <!-- Top Summary Cards -->
          <div id="summary-cards-container"></div>

          <!-- Middle Row: Airspace Map (Left) + Recent Activity (Right) -->
          <div class="overview-middle-row">
            <div id="airspace-map-container"></div>
            <div id="recent-activity-container"></div>
          </div>

          <!-- Bottom Row: Incidents Queue -->
          <div id="incidents-queue-container"></div>
        </div>

        <!-- Right Column: Incident Details Panel (matches screenshot composition) -->
        <div class="overview-details-col">
          <aside id="incident-details-container" class="incident-details-panel"></aside>
        </div>
      </div>
    `;

    // Instantiate subcomponents
    const summaryCardsEl = this.container.querySelector('#summary-cards-container');
    const summaryCards = new SummaryCardsComponent({ container: summaryCardsEl, state: this.state });
    summaryCards.render();

    const mapEl = this.container.querySelector('#airspace-map-container');
    this.activeMapComponent = new AirspaceMapComponent({
      container: mapEl,
      mapData: this.state.mapData,
      state: this.state
    });
    this.activeMapComponent.render();

    const activityEl = this.container.querySelector('#recent-activity-container');
    const recentActivity = new RecentActivityComponent({ container: activityEl, state: this.state });
    recentActivity.render();

    const queueEl = this.container.querySelector('#incidents-queue-container');
    const incidentsQueue = new IncidentsQueueComponent({ container: queueEl, state: this.state });
    incidentsQueue.render();

    const detailsEl = this.container.querySelector('#incident-details-container');
    const incidentDetails = new IncidentDetailsComponent({ container: detailsEl, state: this.state });
    incidentDetails.render();

    this.setupDemoTools();
  }

  setupDemoTools() {
    const injectCritBtn = this.container.querySelector('#btn-inject-crit');
    if (injectCritBtn) {
      injectCritBtn.addEventListener('click', () => {
        this.state.simulateNewCritical();
      });
    }

    const escalateBtn = this.container.querySelector('#btn-escalate-warn');
    if (escalateBtn) {
      escalateBtn.addEventListener('click', () => {
        const warn = this.state.incidents.find((i) => i.severity === 'WARNING');
        if (warn) {
          this.state.simulateEscalation(warn.incident_id);
        } else {
          alert('No warning incident available to escalate.');
        }
      });
    }

    const refreshBtn = this.container.querySelector('#btn-refresh-view');
    if (refreshBtn) {
      refreshBtn.addEventListener('click', async () => {
        const snapshot = await this.dataSource.getSnapshot();
        if (snapshot) {
          this.state.incidents = snapshot.incidents;
          this.state.vehicleState = snapshot.vehicleState;
          this.state.mapData = snapshot.mapData;
          this.state.setConnectionState(snapshot.connectionState);
          this.state.notify();
        }
      });
    }
  }

  renderAlerts() {
    const auditEntries = this.state.auditLogger.getEntries();
    const openCount = this.state.getOpenAlertsCount();
    const rates = this.state.getRollingRates();

    this.container.innerHTML = `
      <div style="display:flex; justify-content:space-between; align-items:center; margin-bottom:8px;">
        <div>
          <h2 style="font-size:18px; font-weight:700;">Alerts &amp; Incident Management</h2>
          <p style="font-size:12px; color:var(--text-secondary);">
            Active Monitoring, Operator Acknowledgements, and SC8 Forensic Audit Logs
          </p>
        </div>
        <div style="display:flex; gap:8px;">
          <span class="badge badge-critical" style="font-size:12px; padding:4px 10px;">${openCount} Open Alerts</span>
          <span class="badge badge-info" style="font-size:12px; padding:4px 10px;">${rates.incidentsPerHour} Incidents/Hour</span>
        </div>
      </div>

      <!-- Queue view inside alerts page -->
      <div id="incidents-queue-container"></div>

      <!-- Forensic Audit Trail (Spec SC8) -->
      <div class="queue-card" style="margin-top:16px;">
        <div class="card-header-bar">
          <div class="card-header-title">
            ${ICONS.defense}
            <span>Forensic Audit Trail (Spec SC8: Decisions, Acknowledgements &amp; Actions)</span>
          </div>
          <span class="mono" style="font-size:11px; color:var(--text-muted);">${auditEntries.length} Records</span>
        </div>
        <div class="table-responsive">
          <table class="queue-table">
            <thead>
              <tr>
                <th>Audit ID</th>
                <th>Timestamp (UTC)</th>
                <th>Operator</th>
                <th>Incident ID</th>
                <th>Action Type</th>
                <th>Details</th>
              </tr>
            </thead>
            <tbody>
              ${auditEntries.map((a) => `
                <tr>
                  <td class="mono" style="color:var(--color-cyan);">${escapeHtml(a.audit_id)}</td>
                  <td class="mono">${formatUtcTime(a.timestamp_utc, true)}</td>
                  <td><strong>${escapeHtml(a.operator_id)}</strong></td>
                  <td class="mono">${escapeHtml(a.incident_id || '—')}</td>
                  <td><span class="badge badge-info">${escapeHtml(a.action_type)}</span></td>
                  <td>${escapeHtml(a.details)}</td>
                </tr>
              `).join('') || `
                <tr><td colspan="6" style="text-align:center; padding:20px; color:var(--text-muted);">No audit events recorded yet.</td></tr>
              `}
            </tbody>
          </table>
        </div>
      </div>

      <!-- Floating Details Panel -->
      <aside id="incident-details-container" class="incident-details-panel"></aside>
    `;

    const queueEl = this.container.querySelector('#incidents-queue-container');
    const incidentsQueue = new IncidentsQueueComponent({ container: queueEl, state: this.state });
    incidentsQueue.render();

    const detailsEl = this.container.querySelector('#incident-details-container');
    const incidentDetails = new IncidentDetailsComponent({ container: detailsEl, state: this.state });
    incidentDetails.render();
  }

  renderUAVs() {
    const v = this.state.vehicleState || {};
    this.container.innerHTML = `
      <div>
        <h2 style="font-size:18px; font-weight:700;">Vehicle Status &amp; Telemetry (Single-Vehicle Scope)</h2>
        <p style="font-size:12px; color:var(--text-secondary);">
          Direct SITL / Ground Node Telemetry Oversight &bull; Vehicles reporting: <strong>1/1</strong>
        </p>
      </div>

      <div class="summary-cards-grid" style="grid-template-columns: repeat(3, 1fr); margin-top:8px;">
        <div class="metric-card card-uav">
          <div class="card-label">Flight Authority Mode</div>
          <div class="card-main-value" style="margin-top:8px;">${escapeHtml(v.mode || 'AUTO')}</div>
          <div class="card-subtext mono">Armed: ${v.armed ? 'TRUE' : 'FALSE'} &bull; Airframe: ArduPlane SITL</div>
        </div>
        <div class="metric-card card-warning">
          <div class="card-label">Battery vs Return Energy (R13 Check)</div>
          <div class="card-main-value" style="margin-top:8px;">${formatMetric(v.battery_pct, '%', 1)}</div>
          <div class="card-subtext mono">Required for RTL: ${formatMetric(v.return_energy_needed_pct, '%', 1)} &bull; Margin: ${formatMetric(v.energy_margin_pct, '%', 1)}</div>
        </div>
        <div class="metric-card card-events">
          <div class="card-label">Communication Health (§10.3)</div>
          <div class="card-main-value" style="margin-top:8px;">${escapeHtml(v.link_state || 'HEALTHY')}</div>
          <div class="card-subtext mono">Heartbeat gap: ${formatDataAge(v.seconds_since_heartbeat)} &bull; Port: UDP 14550</div>
        </div>
      </div>

      <div class="queue-card" style="margin-top:16px;">
        <div class="card-header-bar">
          <div class="card-header-title">${ICONS.uav} <span>Flight Instruments &amp; Kinematics</span></div>
        </div>
        <div style="padding:20px; display:grid; grid-template-columns:repeat(4, 1fr); gap:16px;">
          <div style="background:var(--bg-input); padding:12px; border-radius:4px;">
            <div style="color:var(--text-muted); font-size:11px;">REL ALTITUDE (AGL)</div>
            <div class="mono" style="font-size:20px; font-weight:700; color:#ffffff;">${formatMetric(v.alt_rel_m, 'm')}</div>
          </div>
          <div style="background:var(--bg-input); padding:12px; border-radius:4px;">
            <div style="color:var(--text-muted); font-size:11px;">GROUNDSPEED</div>
            <div class="mono" style="font-size:20px; font-weight:700; color:#ffffff;">${formatMetric(v.groundspeed_mps, 'm/s')}</div>
          </div>
          <div style="background:var(--bg-input); padding:12px; border-radius:4px;">
            <div style="color:var(--text-muted); font-size:11px;">HEADING</div>
            <div class="mono" style="font-size:20px; font-weight:700; color:#ffffff;">${formatMetric(v.heading_deg, '°')}</div>
          </div>
          <div style="background:var(--bg-input); padding:12px; border-radius:4px;">
            <div style="color:var(--text-muted); font-size:11px;">POSITION</div>
            <div class="mono" style="font-size:13px; font-weight:700; color:#ffffff; margin-top:4px;">${formatCoordinates(v.lat, v.lon)}</div>
          </div>
        </div>
      </div>
    `;
  }

  renderDefense() {
    this.container.innerHTML = `
      <div>
        <h2 style="font-size:18px; font-weight:700;">Defense Architecture &amp; Deterministic Rules R01–R16</h2>
        <p style="font-size:12px; color:var(--text-secondary);">
          Read-only status of onboard arbiter (§9), ArduPilot failsafe coexistence (§9.3), and rule set thresholds (§8).
        </p>
      </div>

      <div class="summary-cards-grid" style="grid-template-columns: repeat(3, 1fr); margin-top:8px;">
        <div class="metric-card card-events">
          <div class="card-label">Onboard Arbiter Authority (§9)</div>
          <div style="font-size:15px; font-weight:700; color:#ffffff; margin-top:8px;">Autonomous RTL Single Gate</div>
          <div class="card-subtext">No control buttons in dashboard &bull; Safety Constraint 3.1</div>
        </div>
        <div class="metric-card card-uav">
          <div class="card-label">ArduPilot Failsafe Coexistence (§9.3)</div>
          <div style="font-size:15px; font-weight:700; color:#ffffff; margin-top:8px;">Precedence Preserved</div>
          <div class="card-subtext">Platform adds 2nd layer &bull; ArduPilot failsafes never disabled</div>
        </div>
        <div class="metric-card card-warning">
          <div class="card-label">Ground Override (§9.2)</div>
          <div style="font-size:15px; font-weight:700; color:#fca5a5; margin-top:8px;">Not Connected</div>
          <div class="card-subtext">Safety Rule 3.3 &bull; Requires backend integration</div>
        </div>
      </div>

      <div class="queue-card" style="margin-top:16px;">
        <div class="card-header-bar">
          <div class="card-header-title">${ICONS.defense} <span>Deterministic Rule Set (Spec §8)</span></div>
        </div>
        <div class="table-responsive">
          <table class="queue-table">
            <thead>
              <tr>
                <th>Rule ID</th>
                <th>Name / Function</th>
                <th>Starting Threshold</th>
                <th>Severity</th>
                <th>Status</th>
              </tr>
            </thead>
            <tbody>
              <tr><td class="mono">R01</td><td>Heartbeat delayed</td><td>Gap above 2.0 s</td><td><span class="badge badge-warning">Warning</span></td><td>Active</td></tr>
              <tr><td class="mono">R02</td><td>Heartbeat lost</td><td>Gap above 5.0 s</td><td><span class="badge badge-critical">Critical</span></td><td>Active</td></tr>
              <tr><td class="mono">R03</td><td>Channel stale</td><td>No update for &gt; 3x nominal</td><td><span class="badge badge-warning">Warning</span></td><td>Active</td></tr>
              <tr><td class="mono">R04</td><td>Timing irregular</td><td>Inter-arrival &gt; 4 stdev</td><td><span class="badge badge-warning">Warning</span></td><td>Active</td></tr>
              <tr><td class="mono">R05</td><td>Sequence gap</td><td>&gt; 5 missing seq in 10 s</td><td><span class="badge badge-warning">Warning</span></td><td>Active</td></tr>
              <tr><td class="mono">R06</td><td>Replay or duplicate</td><td>Duplicate sequence &amp; payload</td><td><span class="badge badge-critical">Critical</span></td><td>Active</td></tr>
              <tr><td class="mono">R07</td><td>Source/Altitude inconsistency</td><td>Alt diff &gt; 3.5 m for 3 samples</td><td><span class="badge badge-warning">Warning / Crit</span></td><td>Active</td></tr>
              <tr><td class="mono">R08</td><td>Heading disagreement</td><td>IMU &amp; mag diff &gt; 15 deg</td><td><span class="badge badge-warning">Warning</span></td><td>Active</td></tr>
              <tr><td class="mono">R09</td><td>Unexpected mode</td><td>Mode not allowed in phase</td><td><span class="badge badge-warning">Warning / Crit</span></td><td>Active</td></tr>
              <tr><td class="mono">R10</td><td>Position jump</td><td>Implied speed &gt; airframe max</td><td><span class="badge badge-critical">Critical</span></td><td>Active</td></tr>
              <tr><td class="mono">R11</td><td>Vibration high</td><td>Above sustained limit</td><td><span class="badge badge-warning">Warning</span></td><td>Active</td></tr>
              <tr><td class="mono">R12</td><td>Parameter changed</td><td>Differs from start snapshot</td><td><span class="badge badge-critical">Critical</span></td><td>Active</td></tr>
              <tr><td class="mono">R13</td><td>Insufficient return energy</td><td>Battery &lt; energy to return + margin</td><td><span class="badge badge-critical">Critical</span></td><td>Active</td></tr>
              <tr><td class="mono">R14</td><td>Geofence breach</td><td>Position outside allowed area</td><td><span class="badge badge-critical">Critical / Warn</span></td><td>Active</td></tr>
              <tr><td class="mono">R15</td><td>Photo position error</td><td>Photo pos error &gt; allowed tol</td><td><span class="badge badge-warning">Warning</span></td><td>Active</td></tr>
              <tr><td class="mono">R16</td><td>Route deviation</td><td>Cross-track error &gt; 2.0 m</td><td><span class="badge badge-warning">Warning / Crit</span></td><td>Active</td></tr>
            </tbody>
          </table>
        </div>
      </div>
    `;
  }

  renderAnalytics() {
    const inc = this.state.getSelectedIncident();
    const risk = inc?.risk_assessment || {
      score: 0.445,
      level: 'MEDIUM',
      formula: 'R = 0.30 A + 0.30 C + 0.25 S + 0.15 P',
      components: { A: 0.5, C: 0.0, S: 0.35, P: 0.72 }
    };

    this.container.innerHTML = `
      <div>
        <h2 style="font-size:18px; font-weight:700;">Operational Concern &amp; Risk Analytics</h2>
        <p style="font-size:12px; color:var(--text-secondary);">
          Mathematical model evaluation, sensitivity metrics, and rate diagnostics.
        </p>
      </div>

      <div class="queue-card" style="margin-top:12px; padding:20px;">
        <h3 style="font-size:15px; color:#ffffff; margin-bottom:8px;">Explainable Risk Score Model (Spec §11.1)</h3>
        <div class="mono" style="font-size:14px; color:var(--color-cyan); margin-bottom:12px;">
          ${escapeHtml(risk.formula)}
        </div>
        <div style="font-size:12px; line-height:1.6; color:var(--text-secondary); margin-bottom:16px;">
          Where:<br/>
          &bull; <strong>A</strong>: Highest severity of active events (Info 0.1, Warning 0.5, Critical 1.0) &rarr; <span class="mono">${risk.components.A}</span><br/>
          &bull; <strong>C</strong>: Communication link factor (Healthy 0, Degraded 0.5, Critical Outage 1.0) &rarr; <span class="mono">${risk.components.C}</span><br/>
          &bull; <strong>S</strong>: Fraction of failing consistency checks in the sampling window &rarr; <span class="mono">${risk.components.S}</span><br/>
          &bull; <strong>P</strong>: Duration of the worst active condition over 30 s (capped at 1.0) &rarr; <span class="mono">${risk.components.P}</span>
        </div>

        <div class="risk-limitation-warning">
          <strong>Mandatory Safety Notice:</strong> Operational concern measure inside the simulation — not a probability of attack.
        </div>
      </div>
    `;
  }

  renderSettings() {
    this.container.innerHTML = `
      <div>
        <h2 style="font-size:18px; font-weight:700;">Ground Station Dashboard Settings</h2>
        <p style="font-size:12px; color:var(--text-secondary);">
          Display preferences for Ground Monitoring Station (Node 3).
        </p>
      </div>

      <div class="queue-card" style="margin-top:12px; padding:20px; display:flex; flex-direction:column; gap:16px;">
        <div style="border-bottom:1px solid var(--border-color); padding-bottom:12px;">
          <h4 style="color:#ffffff; font-size:13px; margin-bottom:4px;">Display &amp; Coordinates</h4>
          <p style="color:var(--text-muted); font-size:11px;">Coordinates are explicitly labeled as "lat, lon" per Section 5.</p>
        </div>

        <div style="border-bottom:1px solid var(--border-color); padding-bottom:12px;">
          <h4 style="color:#ffffff; font-size:13px; margin-bottom:4px;">Isolated Lab Network Mode</h4>
          <p style="color:var(--text-muted); font-size:11px;">External CDNs and remote fonts are permanently disabled to ensure zero-leak air-gapped lab compliance.</p>
        </div>

        <div style="background:rgba(239,68,68,0.08); border-left:3px solid var(--color-critical); padding:10px 12px; font-size:11px; color:#fca5a5;">
          <strong>Non-Configurable Safety Architecture:</strong><br/>
          Per Section 6.A and Spec §14.2, Critical alert behavior, persistent alert banners, and onboard arbiter safety gates cannot be silenced, muted, hidden, or configured by operators.
        </div>
      </div>
    `;
  }
}
