/**
 * UAV Defense Platform Ground Dashboard
 * Top Bar Component
 *
 * Implements Section 6.B & Section 8:
 * - TWO distinct statuses:
 *   (i) dashboard <-> ground backend connection (DEMO / DISCONNECTED / LIVE / STALE)
 *   (ii) UAV link state from spec §10.3 (HEALTHY / DEGRADED / CRITICAL_OUTAGE / RECOVERING) with seconds since heartbeat
 * - Never show green "System Online" in demo mode.
 * - Operator profile with local session indicator.
 * - Live UTC clock with timezone label.
 */

import { ICONS } from '../icons.js';
import { formatDataAge } from '../utils/formatters.js';

export class TopbarComponent {
  /**
   * @param {Object} options
   * @param {HTMLElement} options.container
   * @param {import('../state/dashboard_state.js').DashboardState} options.state
   */
  constructor({ container, state }) {
    this.container = container;
    this.state = state;
    this.clockInterval = null;
  }

  render() {
    const connState = this.state.connectionState || 'DEMO';
    const linkState = this.state.vehicleState?.link_state || 'HEALTHY';
    const heartbeatSec = this.state.vehicleState?.seconds_since_heartbeat ?? 0.4;

    let connDotClass = 'blue';
    let connLabel = 'DEMO DATA';
    if (connState === 'LIVE') {
      connDotClass = 'green';
      connLabel = 'LIVE TELEMETRY';
    } else if (connState === 'DISCONNECTED') {
      connDotClass = 'red';
      connLabel = 'DISCONNECTED';
    } else if (connState === 'STALE') {
      connDotClass = 'amber';
      connLabel = 'STALE TELEMETRY';
    }

    let linkDotClass = 'green';
    if (linkState === 'DEGRADED' || linkState === 'RECOVERING') linkDotClass = 'amber';
    if (linkState === 'CRITICAL_OUTAGE') linkDotClass = 'red';

    this.container.innerHTML = `
      <div class="topbar-left">
        <button id="mobile-menu-btn" class="map-btn" style="display:none;" aria-label="Toggle Navigation">
          ${ICONS.overview}
        </button>
        <div class="topbar-branding">
          <h2>UAV Defense Platform</h2>
          <span>Ground Control &amp; Monitoring &bull; Ground Station (Node 3)</span>
        </div>
      </div>

      <div class="topbar-statuses" role="status">
        <!-- 1. Dashboard <-> Backend Connection Status -->
        <div class="status-item" title="Dashboard backend connection mode">
          <span class="status-dot ${connDotClass}"></span>
          <span class="mono">${connLabel}</span>
        </div>

        <!-- 2. UAV Link State (§10.3) -->
        <div class="status-item" title="UAV MAVLink Telemetry Link State (Spec §10.3)">
          <span class="status-dot ${linkDotClass}"></span>
          <span>LINK: <strong>${linkState}</strong></span>
          <span class="mono" style="color:var(--text-muted); font-size:10px;">(${formatDataAge(heartbeatSec)})</span>
        </div>
      </div>

      <div class="topbar-right">
        <div class="clock-display">
          <span class="clock-time mono" id="topbar-clock-utc">--:--:-- UTC</span>
          <span id="topbar-clock-date" style="font-size:10px;">--</span>
        </div>

        <div class="user-profile-badge" title="Local ground operator session">
          <div class="user-avatar">AE</div>
          <div class="user-info">
            <span class="user-name">${this.state.operator.name}</span>
            <span class="user-role">${this.state.operator.role} &bull; Local</span>
          </div>
        </div>
      </div>
    `;

    this.startClock();
  }

  startClock() {
    const updateTime = () => {
      const now = new Date();
      const utcEl = this.container.querySelector('#topbar-clock-utc');
      const dateEl = this.container.querySelector('#topbar-clock-date');
      if (utcEl && dateEl) {
        const hours = String(now.getUTCHours()).padStart(2, '0');
        const mins = String(now.getUTCMinutes()).padStart(2, '0');
        const secs = String(now.getUTCSeconds()).padStart(2, '0');
        utcEl.textContent = `${hours}:${mins}:${secs} UTC`;

        const opts = { month: 'short', day: 'numeric', year: 'numeric' };
        dateEl.textContent = `${now.toLocaleDateString('en-US', opts)} (Local: ${now.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })})`;
      }
    };

    updateTime();
    if (this.clockInterval) clearInterval(this.clockInterval);
    this.clockInterval = setInterval(updateTime, 1000);
  }

  destroy() {
    if (this.clockInterval) clearInterval(this.clockInterval);
  }
}
