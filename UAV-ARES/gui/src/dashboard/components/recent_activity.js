/**
 * UAV Defense Platform Ground Dashboard
 * Recent Activity Timeline Component
 */

import { ICONS } from '../icons.js';
import { formatUtcTime, formatRelativeTime } from '../utils/formatters.js';
import { escapeHtml } from '../utils/sanitizers.js';

export class RecentActivityComponent {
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
    const events = this.state.getRecentActivityEvents();

    const itemsHtml = events.map((ev) => {
      const sev = (ev.severity || 'INFO').toUpperCase();
      let sevClass = 'info';
      let icon = ICONS.info;
      if (sev === 'CRITICAL') {
        sevClass = 'crit';
        icon = ICONS.critical;
      } else if (sev === 'WARNING') {
        sevClass = 'warn';
        icon = ICONS.warning;
      }

      const utcTime = formatUtcTime(ev.timestamp_utc);
      const relTime = formatRelativeTime(ev.timestamp_utc);

      return `
        <div class="activity-item ${sevClass}" data-incident-id="${escapeHtml(ev.incident_id)}" role="button" tabindex="0" title="Click to view incident details">
          <div class="activity-icon-node">
            ${icon}
          </div>
          <div class="activity-body">
            <div class="activity-meta">
              <span class="activity-sev">${escapeHtml(sev)}</span>
              <span class="activity-time mono">${utcTime} (${relTime})</span>
            </div>
            <div class="activity-text">${escapeHtml(ev.description)}</div>
          </div>
        </div>
      `;
    }).join('');

    this.container.innerHTML = `
      <div class="activity-card" role="region" aria-label="Recent Operational Activity">
        <div class="card-header-bar">
          <div class="card-header-title">
            ${ICONS.activity}
            <span>Recent Activity</span>
          </div>
          <button class="btn-secondary" id="activity-view-all-btn" style="font-size:11px; padding:3px 8px;">
            <span>View All</span>
            <span>&rarr;</span>
          </button>
        </div>

        <div class="activity-list" role="feed">
          ${itemsHtml || '<div style="padding:20px; color:var(--text-muted); text-align:center;">No recent events recorded.</div>'}
        </div>
      </div>
    `;

    this.setupListeners();
  }

  setupListeners() {
    const viewAllBtn = this.container.querySelector('#activity-view-all-btn');
    if (viewAllBtn) {
      viewAllBtn.addEventListener('click', () => {
        this.state.setActivePage('alerts');
      });
    }

    const items = this.container.querySelectorAll('.activity-item');
    items.forEach((item) => {
      item.addEventListener('click', () => {
        const incId = item.getAttribute('data-incident-id');
        if (incId) {
          this.state.setSelectedIncident(incId);
        }
      });
      item.addEventListener('keydown', (e) => {
        if (e.key === 'Enter' || e.key === ' ') {
          e.preventDefault();
          const incId = item.getAttribute('data-incident-id');
          if (incId) this.state.setSelectedIncident(incId);
        }
      });
    });
  }
}
