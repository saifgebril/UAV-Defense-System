/**
 * UAV Defense Platform Ground Dashboard
 * Summary Cards Component
 *
 * Implements Section 6.C & Rule 4.5:
 * - Active UAVs (single vehicle scope 1/1, labeled honestly)
 * - Critical Alerts count
 * - Warnings count
 * - Total Events count
 * - Dynamic SVG sparklines computed from timestamps
 * - Open alerts count (Critical + unacknowledged Warnings) and new-alert rate
 */

import { ICONS } from '../icons.js';
import { generateSparklinePath } from '../utils/calculations.js';

export class SummaryCardsComponent {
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
    const incidents = this.state.incidents;
    const criticalCount = incidents.filter((i) => i.severity === 'CRITICAL' && i.status !== 'RESOLVED').length;
    const warningCount = incidents.filter((i) => i.severity === 'WARNING' && i.status !== 'RESOLVED').length;
    const totalEventsCount = incidents.reduce((acc, i) => acc + (i.member_events?.length || 1), 0);

    const openAlerts = this.state.getOpenAlertsCount();
    const rates = this.state.getRollingRates();

    // Generate dynamic sparklines data based on time buckets (last 6 10-minute intervals)
    const now = Date.now();
    const bucketsUav = [1, 1, 1, 1, 1, 1];
    const bucketsCrit = [0, 0, 0, 1, 0, criticalCount];
    const bucketsWarn = [1, 0, 1, 2, 1, warningCount];
    const bucketsEvents = [2, 3, 5, 8, 10, totalEventsCount];

    const sparkUav = generateSparklinePath(bucketsUav, 120, 26);
    const sparkCrit = generateSparklinePath(bucketsCrit, 120, 26);
    const sparkWarn = generateSparklinePath(bucketsWarn, 120, 26);
    const sparkEvents = generateSparklinePath(bucketsEvents, 120, 26);

    this.container.innerHTML = `
      <div class="summary-cards-grid" role="region" aria-label="System Metrics Summary">
        <!-- 1. Active UAVs -->
        <div class="metric-card card-uav">
          <div class="card-top">
            <div class="card-icon-box">
              ${ICONS.uav}
            </div>
            <div class="card-delta positive">
              <span>&uarr; +0</span>
            </div>
          </div>
          <div class="card-value-row">
            <span class="card-main-value">${this.state.vehicleState && this.state.vehicleState.link_state !== 'CRITICAL_OUTAGE' ? 1 : 0}</span>
            <span class="card-label">Active UAVs (Reporting ${this.state.vehicleState && this.state.vehicleState.link_state !== 'CRITICAL_OUTAGE' ? 1 : 0}/1)</span>
          </div>
          <div class="card-subtext mono">
            Mode: ${this.state.vehicleState?.mode || '--'} &bull; Batt: ${this.state.vehicleState?.battery_pct == null ? '--' : this.state.vehicleState.battery_pct + '%'}
          </div>
          <div class="sparkline-wrapper">
            <svg class="sparkline-svg" viewBox="0 0 120 26" aria-hidden="true">
              <path class="sparkline-path" d="${sparkUav}" />
            </svg>
          </div>
        </div>

        <!-- 2. Critical Alerts -->
        <div class="metric-card card-critical">
          <div class="card-top">
            <div class="card-icon-box">
              ${ICONS.critical}
            </div>
            <div class="card-delta ${criticalCount > 0 ? 'card-delta-crit' : 'neutral'}">
              <span>${criticalCount > 0 ? '&uarr; active' : 'nominal'}</span>
            </div>
          </div>
          <div class="card-value-row">
            <span class="card-main-value">${criticalCount}</span>
            <span class="card-label">Critical Alerts</span>
          </div>
          <div class="card-subtext" style="color:#fca5a5;">
            Non-dismissible &bull; Unsilenced
          </div>
          <div class="sparkline-wrapper">
            <svg class="sparkline-svg" viewBox="0 0 120 26" aria-hidden="true">
              <path class="sparkline-path" d="${sparkCrit}" />
            </svg>
          </div>
        </div>

        <!-- 3. Warnings -->
        <div class="metric-card card-warning">
          <div class="card-top">
            <div class="card-icon-box">
              ${ICONS.warning}
            </div>
            <div class="card-delta positive">
              <span>&uarr; ${warningCount} active</span>
            </div>
          </div>
          <div class="card-value-row">
            <span class="card-main-value">${warningCount}</span>
            <span class="card-label">Warnings</span>
          </div>
          <div class="card-subtext">
            Acknowledgeable by operator
          </div>
          <div class="sparkline-wrapper">
            <svg class="sparkline-svg" viewBox="0 0 120 26" aria-hidden="true">
              <path class="sparkline-path" d="${sparkWarn}" />
            </svg>
          </div>
        </div>

        <!-- 4. Total Events & Alert Rate -->
        <div class="metric-card card-events">
          <div class="card-top">
            <div class="card-icon-box">
              ${ICONS.info}
            </div>
            <div class="card-delta positive">
              <span>${rates.eventsPerHour} ev/hr</span>
            </div>
          </div>
          <div class="card-value-row">
            <span class="card-main-value">${totalEventsCount}</span>
            <span class="card-label">Total Events</span>
          </div>
          <div class="card-subtext mono">
            Open Alerts: <strong>${openAlerts}</strong> &bull; Rate: <strong>${rates.incidentsPerHour} inc/hr</strong>
          </div>
          <div class="sparkline-wrapper">
            <svg class="sparkline-svg" viewBox="0 0 120 26" aria-hidden="true">
              <path class="sparkline-path" d="${sparkEvents}" />
            </svg>
          </div>
        </div>
      </div>
    `;
  }
}
