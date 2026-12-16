/**
 * UAV Defense Platform Ground Dashboard
 * System status banner logic (pure, no DOM) — see docs/DASHBOARD_DATA_CONTRACT.md section 2.1b.
 *
 * The backend snapshot carries `system_status` = { ok, warnings[], modules{detector, ml, mission_impact}, ingest }.
 * When `ok` is false the operator must see why, so the dashboard never looks "LIVE and fine" while a
 * detection module is missing (audit finding B-01).
 */

const MODULE_LABELS = {
  detector: 'Rule detector (R1-R7)',
  ml: 'ML model',
  mission_impact: 'Mission impact'
};

/**
 * Decides what the warning bar shows.
 *
 * @param {Object|null|undefined} systemStatus  snapshot.system_status (null when the backend did not send it)
 * @param {string} connectionState              'LIVE' | 'DISCONNECTED' | 'DEMO' | 'STALE' | ...
 * @returns {null | { level: 'critical'|'warning', title: string, lines: string[] }}
 *          null = show no bar.
 */
export function systemStatusBanner(systemStatus, connectionState) {
  // Only live data is judged. Demo mode is fixtures; DISCONNECTED is already shown in the top bar.
  if (connectionState !== 'LIVE') return null;

  if (!systemStatus || typeof systemStatus !== 'object') {
    return {
      level: 'warning',
      title: 'Detection status unknown',
      lines: ['The backend did not report which detection modules are running (backend older than branch 08?).']
    };
  }
  if (systemStatus.ok === true) return null;

  const modules = systemStatus.modules || {};
  const missing = Object.keys(MODULE_LABELS).filter((key) => modules[key]?.enabled && !modules[key]?.loaded);
  let lines = Array.isArray(systemStatus.warnings) ? systemStatus.warnings.filter((w) => typeof w === 'string' && w) : [];
  if (lines.length === 0) lines = ['The backend reported a problem but gave no details. Check /api/status.'];

  if (missing.length > 0) {
    const names = missing.map((key) => MODULE_LABELS[key]).join(', ');
    return { level: 'critical', title: `DETECTION DEGRADED: ${names} not running, alerts may be missing`, lines };
  }
  return { level: 'warning', title: 'Data warning', lines };
}
