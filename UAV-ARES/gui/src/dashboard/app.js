/**
 * UAV Defense Platform Ground Dashboard
 * Application Entry Point & Controller
 */

import { DashboardState } from './state/dashboard_state.js';
import { DemoDataSource } from './data/demo_data_source.js';
import { LiveDataSource } from './data/live_data_source.js';
import { TopbarComponent } from './components/topbar.js';
import { SystemStatusBarComponent } from './components/system_status_bar.js';
import { SidebarComponent } from './components/sidebar.js';
import { ViewsManager } from './components/views_manager.js';

export async function bootstrapDashboard() {
  const urlParams = new URLSearchParams(window.location.search);
  const useLive = urlParams.get('mode') === 'live';

  // Instantiate appropriate data source
  const dataSource = useLive ? new LiveDataSource() : new DemoDataSource();
  const snapshot = await dataSource.getSnapshot();

  const state = new DashboardState({
    incidents: snapshot.incidents,
    vehicleState: snapshot.vehicleState,
    mapData: snapshot.mapData,
    connectionState: snapshot.connectionState
  });
  state.systemStatus = snapshot.systemStatus || null;

  const sidebarEl = document.getElementById('sidebar-container');
  const topbarEl = document.getElementById('topbar-container');
  const mainEl = document.getElementById('main-container');
  const statusBarEl = document.getElementById('system-status-container');

  const topbar = new TopbarComponent({ container: topbarEl, state });
  const statusBar = new SystemStatusBarComponent({ container: statusBarEl, state });
  const sidebar = new SidebarComponent({ container: sidebarEl, state });
  const viewsManager = new ViewsManager({ container: mainEl, state, dataSource });

  const renderAll = () => {
    topbar.render();
    statusBar.render();
    sidebar.render();
    viewsManager.render();
  };

  // Subscribe to state mutations
  state.subscribe(() => {
    renderAll();
  });

  // Live mode: send operator actions to the backend and refresh from it once per second (polling).
  // The backend is the source of truth for incidents and acknowledgements.
  if (useLive) {
    state.remote = dataSource;
    let refreshing = false;                       // never overlap two polls
    setInterval(async () => {
      if (refreshing) return;
      refreshing = true;
      try {
        const snap = await dataSource.getSnapshot();
        if (snap.connectionState === 'LIVE') {
          state.applySnapshot(snap);
        } else if (state.connectionState !== snap.connectionState) {
          // Backend unreachable: keep the last known data on screen and only show the connection state.
          state.setConnectionState(snap.connectionState);
        }
      } catch (err) {
        console.error('[Dashboard] Snapshot refresh failed:', err);
      } finally {
        refreshing = false;
      }
    }, 1000);
  }

  // Mobile menu button wiring
  document.addEventListener('click', (e) => {
    if (e.target.closest('#mobile-menu-btn')) {
      sidebarEl.classList.toggle('open');
    }
  });

  // Initial render
  renderAll();

  // Expose for testing & verification
  window.__UAV_DASHBOARD__ = {
    state,
    dataSource,
    topbar,
    statusBar,
    sidebar,
    viewsManager
  };

  console.log('[UAV Defense Platform] Ground Dashboard initialized successfully. Mode:', snapshot.connectionState);
}

// Bootstrap on DOM ready
if (document.readyState === 'loading') {
  document.addEventListener('DOMContentLoaded', bootstrapDashboard);
} else {
  bootstrapDashboard();
}
