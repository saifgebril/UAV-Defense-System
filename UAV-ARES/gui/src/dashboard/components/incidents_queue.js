/**
 * UAV Defense Platform Ground Dashboard
 * Incidents Queue Component
 *
 * Implements Section 6.F & Rule 4.3:
 * - Persistent, non-dismissible Critical banner independent of filters/search.
 * - Sortable columns, severity filter, text search.
 * - Pre-grouped incidents display with member-event counts.
 * - Open alerts count and rolling rates in the queue header.
 */

import { ICONS } from '../icons.js';
import { formatUtcTime } from '../utils/formatters.js';
import { escapeHtml } from '../utils/sanitizers.js';

export class IncidentsQueueComponent {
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
    const criticalIncidents = this.state.getCriticalIncidents();
    const filteredIncidents = this.state.getFilteredIncidents();
    const selectedId = this.state.selectedIncidentId;
    const openCount = this.state.getOpenAlertsCount();
    const rates = this.state.getRollingRates();

    // 1. Persistent Critical Banner (Rule 4.3)
    let criticalBannerHtml = '';
    if (criticalIncidents.length > 0) {
      const topCrit = criticalIncidents[0];
      criticalBannerHtml = `
        <div class="persistent-critical-banner" role="alert" aria-live="assertive">
          <div class="banner-left">
            <span style="color:#ef4444;">${ICONS.critical}</span>
            <div>
              <span class="banner-title">CRITICAL ALERT ACTIVE: ${escapeHtml(topCrit.rule_id)} — ${escapeHtml(topCrit.title)}</span>
              <div class="banner-desc">${escapeHtml(topCrit.plain_explanation)}</div>
            </div>
          </div>
          <div style="display:flex; align-items:center; gap:8px;">
            <span class="banner-tag mono">NON-DISMISSIBLE &bull; UNSILENCED</span>
            <button class="btn-secondary" style="font-size:11px; padding:4px 8px;" id="banner-inspect-crit-btn" data-incident-id="${escapeHtml(topCrit.incident_id)}">
              Inspect &rarr;
            </button>
          </div>
        </div>
      `;
    }

    // 2. Table rows
    const rowsHtml = filteredIncidents.map((inc) => {
      const isSelected = inc.incident_id === selectedId;
      const sev = (inc.severity || 'INFO').toUpperCase();
      let sevBadge = `<span class="badge badge-info">${ICONS.info} Info</span>`;
      let timeIcon = ICONS.info;

      if (sev === 'CRITICAL') {
        sevBadge = `<span class="badge badge-critical">${ICONS.critical} Critical</span>`;
        timeIcon = ICONS.critical;
      } else if (sev === 'WARNING') {
        sevBadge = `<span class="badge badge-warning">${ICONS.warning} Warning</span>`;
        timeIcon = ICONS.warning;
      }

      // Status pill
      let statusPill = `<span class="status-pill info-only">Info</span>`;
      if (inc.status === 'OPEN') {
        statusPill = sev === 'CRITICAL' 
          ? `<span class="status-pill open-crit">Open</span>`
          : `<span class="status-pill open-warn">Open</span>`;
      } else if (inc.status === 'ACKNOWLEDGED') {
        statusPill = `<span class="status-pill acked">Acknowledged</span>`;
      } else if (inc.status === 'RESOLVED') {
        statusPill = `<span class="status-pill acked">Resolved</span>`;
      }

      const memberCount = inc.member_events?.length || 1;
      const utcTime = formatUtcTime(inc.first_detected_utc || inc.last_updated_utc);

      return `
        <tr class="${isSelected ? 'selected' : ''}" data-incident-id="${escapeHtml(inc.incident_id)}" role="button" tabindex="0">
          <td class="mono">
            <span style="display:inline-flex; align-items:center; gap:6px;">
              ${timeIcon}
              <span>${utcTime}</span>
            </span>
          </td>
          <td>${sevBadge}</td>
          <td>
            <strong>${escapeHtml(inc.type)}</strong>
            <span style="color:var(--text-muted); font-size:11px;">(${escapeHtml(inc.rule_id)})</span>
          </td>
          <td>
            <div>${escapeHtml(inc.plain_explanation || inc.title)}</div>
            ${inc.new_activity_since_ack ? `<span class="new-activity-tag">New activity since ack</span>` : ''}
            ${memberCount > 1 ? `<span style="font-size:10.5px; color:var(--text-muted); margin-left:4px;">[${memberCount} grouped events]</span>` : ''}
          </td>
          <td>${statusPill}</td>
          <td>
            <div style="display:inline-flex; align-items:center; gap:6px;">
              <button class="btn-secondary queue-view-btn" data-incident-id="${escapeHtml(inc.incident_id)}" style="font-size:11px; padding:3px 8px;">
                <span>View</span>
                <span>&rsaquo;</span>
              </button>
              ${sev === 'WARNING' && (inc.status === 'OPEN' || inc.new_activity_since_ack) ? `
                <button class="btn-warning-ack queue-ack-btn" data-incident-id="${escapeHtml(inc.incident_id)}" style="font-size:11px; padding:3px 8px;" title="Acknowledge Warning">
                  ${ICONS.warning}
                  <span>Ack</span>
                </button>
              ` : ''}
            </div>
          </td>
        </tr>
      `;
    }).join('');

    this.container.innerHTML = `
      ${criticalBannerHtml}

      <div class="queue-card" role="region" aria-label="Incidents Queue">
        <div class="card-header-bar">
          <div class="card-header-title">
            ${ICONS.defense}
            <span>Incidents Queue</span>
            <span class="badge badge-critical" style="border-radius:10px;">${openCount}</span>
            <span class="mono" style="font-size:11px; color:var(--text-secondary); margin-left:8px;">
              Rate: ${rates.incidentsPerHour} inc/hr &bull; ${rates.eventsPerHour} ev/hr
            </span>
          </div>

          <div class="queue-toolbar">
            <select class="queue-filter-select" id="queue-severity-filter" aria-label="Filter by Severity">
              <option value="ALL" ${this.state.filters.severity === 'ALL' ? 'selected' : ''}>Filter: All Severities</option>
              <option value="CRITICAL" ${this.state.filters.severity === 'CRITICAL' ? 'selected' : ''}>Critical Only</option>
              <option value="WARNING" ${this.state.filters.severity === 'WARNING' ? 'selected' : ''}>Warnings Only</option>
              <option value="INFO" ${this.state.filters.severity === 'INFO' ? 'selected' : ''}>Information Only</option>
            </select>

            <div class="queue-search-box">
              ${ICONS.search}
              <input type="text" id="queue-search-input" placeholder="Search incidents..." value="${escapeHtml(this.state.filters.search)}" aria-label="Search incidents" />
            </div>
          </div>
        </div>

        <div class="table-responsive">
          <table class="queue-table">
            <thead>
              <tr>
                <th data-col="time">Time &darr;</th>
                <th data-col="severity">Severity</th>
                <th data-col="type">Type</th>
                <th>Description</th>
                <th data-col="status">Status</th>
                <th>Actions</th>
              </tr>
            </thead>
            <tbody>
              ${rowsHtml || `
                <tr>
                  <td colspan="6" style="text-align:center; padding:32px; color:var(--text-muted);">
                    No incidents match current filter / search criteria.
                  </td>
                </tr>
              `}
            </tbody>
          </table>
        </div>
      </div>
    `;

    this.setupListeners();
  }

  setupListeners() {
    // Banner inspect button
    const bannerInspectBtn = this.container.querySelector('#banner-inspect-crit-btn');
    if (bannerInspectBtn) {
      bannerInspectBtn.addEventListener('click', () => {
        const incId = bannerInspectBtn.getAttribute('data-incident-id');
        if (incId) this.state.setSelectedIncident(incId);
      });
    }

    // Filter select
    const filterSelect = this.container.querySelector('#queue-severity-filter');
    if (filterSelect) {
      filterSelect.addEventListener('change', (e) => {
        this.state.setSeverityFilter(e.target.value);
      });
    }

    // Search input
    const searchInput = this.container.querySelector('#queue-search-input');
    if (searchInput) {
      searchInput.addEventListener('input', (e) => {
        this.state.setSearchQuery(e.target.value);
      });
    }

    // Column sorting
    const ths = this.container.querySelectorAll('.queue-table th[data-col]');
    ths.forEach((th) => {
      th.addEventListener('click', () => {
        const col = th.getAttribute('data-col');
        this.state.setSort(col);
      });
    });

    // Row selection & view buttons
    const rows = this.container.querySelectorAll('.queue-table tbody tr[data-incident-id]');
    rows.forEach((row) => {
      row.addEventListener('click', (e) => {
        const incId = row.getAttribute('data-incident-id');
        if (incId) this.state.setSelectedIncident(incId);
      });
      row.addEventListener('keydown', (e) => {
        if (e.key === 'Enter' || e.key === ' ') {
          e.preventDefault();
          const incId = row.getAttribute('data-incident-id');
          if (incId) this.state.setSelectedIncident(incId);
        }
      });
    });

    const viewBtns = this.container.querySelectorAll('.queue-view-btn');
    viewBtns.forEach((btn) => {
      btn.addEventListener('click', (e) => {
        e.stopPropagation();
        const incId = btn.getAttribute('data-incident-id');
        if (incId) this.state.setSelectedIncident(incId);
      });
    });

    // Warning Acknowledge buttons in queue rows
    const ackBtns = this.container.querySelectorAll('.queue-ack-btn');
    ackBtns.forEach((btn) => {
      btn.addEventListener('click', (e) => {
        e.stopPropagation();
        const incId = btn.getAttribute('data-incident-id');
        if (incId) {
          try {
            this.state.acknowledgeWarning(incId);
          } catch (err) {
            console.error('Failed to acknowledge warning:', err);
          }
        }
      });
    });
  }
}
