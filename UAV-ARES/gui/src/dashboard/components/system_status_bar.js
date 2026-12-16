/**
 * UAV Defense Platform Ground Dashboard
 * System Status Bar Component
 *
 * A full-width bar under the top bar that appears only when the backend reports that a detection
 * module is not running or that input was rejected (snapshot.system_status, contract section 2.1b).
 * Display only: it has no button that does anything to the aircraft.
 */

import { escapeHtml } from '../utils/sanitizers.js';
import { systemStatusBanner } from '../utils/system_status.js';

export class SystemStatusBarComponent {
  /**
   * @param {Object} options
   * @param {HTMLElement} options.container
   * @param {import('../state/dashboard_state.js').DashboardState} options.state
   */
  constructor({ container, state }) {
    this.container = container;
    this.state = state;
  }

  render() {
    const banner = systemStatusBanner(this.state.systemStatus, this.state.connectionState);
    if (!banner) {
      this.container.innerHTML = '';
      this.container.hidden = true;
      return;
    }
    this.container.hidden = false;
    this.container.className = `system-status-bar ${banner.level}`;
    this.container.innerHTML = `
      <span class="system-status-icon" aria-hidden="true">${banner.level === 'critical' ? '&#9888;' : '&#9432;'}</span>
      <div class="system-status-text">
        <strong>${escapeHtml(banner.title)}</strong>
        <ul>${banner.lines.map((line) => `<li>${escapeHtml(line)}</li>`).join('')}</ul>
      </div>
    `;
  }
}
