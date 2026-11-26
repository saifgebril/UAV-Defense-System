/**
 * UAV Defense Platform Ground Dashboard
 * Sidebar Navigation Component
 */

import { ICONS } from '../icons.js';

export class SidebarComponent {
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
    const activePage = this.state.activePage;
    const openAlertsCount = this.state.getOpenAlertsCount();

    this.container.innerHTML = `
      <div class="sidebar-header">
        <div class="sidebar-logo">
          ${ICONS.shieldDrone}
        </div>
        <div class="sidebar-brand">
          <h1>UAV Defense</h1>
          <p>Ground Control</p>
        </div>
      </div>

      <nav aria-label="Main Navigation">
        <ul class="sidebar-nav">
          <li class="${activePage === 'overview' ? 'active' : ''}">
            <a href="#overview" data-page="overview">
              ${ICONS.overview}
              <span>Overview</span>
            </a>
          </li>
          <li class="${activePage === 'alerts' ? 'active' : ''}">
            <a href="#alerts" data-page="alerts">
              ${ICONS.alerts}
              <span>Alerts</span>
              ${openAlertsCount > 0 ? `<span class="nav-badge" id="nav-open-alerts-badge">${openAlertsCount}</span>` : ''}
            </a>
          </li>
          <li class="${activePage === 'uavs' ? 'active' : ''}">
            <a href="#uavs" data-page="uavs">
              ${ICONS.uav}
              <span>UAVs</span>
            </a>
          </li>
          <li class="${activePage === 'defense' ? 'active' : ''}">
            <a href="#defense" data-page="defense">
              ${ICONS.defense}
              <span>Defense</span>
            </a>
          </li>
          <li class="${activePage === 'analytics' ? 'active' : ''}">
            <a href="#analytics" data-page="analytics">
              ${ICONS.analytics}
              <span>Analytics</span>
            </a>
          </li>
          <li class="${activePage === 'settings' ? 'active' : ''}">
            <a href="#settings" data-page="settings">
              ${ICONS.settings}
              <span>Settings</span>
            </a>
          </li>
        </ul>
      </nav>

      <div class="sidebar-footer">
        <div>Station: <strong>Node 3 (Ground)</strong></div>
        <div class="provenance-pill">
          ${this.state.connectionState === 'DEMO' ? 'SIMULATED DATA' : this.state.connectionState}
        </div>
      </div>
    `;

    this.setupListeners();
  }

  setupListeners() {
    const links = this.container.querySelectorAll('.sidebar-nav li a');
    links.forEach((link) => {
      link.addEventListener('click', (e) => {
        e.preventDefault();
        const page = link.getAttribute('data-page');
        if (page) {
          this.state.setActivePage(page);
          this.container.classList.remove('open');
        }
      });
    });
  }
}
