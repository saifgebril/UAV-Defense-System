/**
 * Tests for the detection-health warning bar (snapshot.system_status, contract section 2.1b).
 * Run: node --test tests/system_status.test.js
 */
import test from 'node:test';
import assert from 'node:assert/strict';

import { systemStatusBanner } from '../gui/src/dashboard/utils/system_status.js';
import { DashboardState } from '../gui/src/dashboard/state/dashboard_state.js';
import { SystemStatusBarComponent } from '../gui/src/dashboard/components/system_status_bar.js';

const healthy = {
  ok: true,
  warnings: [],
  modules: {
    detector: { enabled: true, loaded: true, error: null, input_gaps: ['R4 proxy'] },
    ml: { enabled: true, loaded: true, error: null },
    mission_impact: { enabled: true, loaded: true, error: null }
  },
  ingest: { rejected_records: 0, rejected_events: 0, last_reject: null }
};

const detectorDown = {
  ok: false,
  warnings: ['Rule detector (R1-R7) NOT loaded: FileNotFoundError: detection.py not found. Its alerts are missing.'],
  modules: {
    detector: { enabled: true, loaded: false, error: 'FileNotFoundError: detection.py not found' },
    ml: { enabled: true, loaded: true, error: null },
    mission_impact: { enabled: true, loaded: true, error: null }
  },
  ingest: { rejected_records: 0, rejected_events: 0, last_reject: null }
};

test('no bar when everything is loaded', () => {
  assert.equal(systemStatusBanner(healthy, 'LIVE'), null);
});

test('no bar outside live mode (demo fixtures, or backend unreachable)', () => {
  assert.equal(systemStatusBanner(detectorDown, 'DEMO'), null);
  assert.equal(systemStatusBanner(detectorDown, 'DISCONNECTED'), null);
  assert.equal(systemStatusBanner(null, 'DEMO'), null);
});

test('critical bar names the module that is not running and keeps the backend sentence', () => {
  const banner = systemStatusBanner(detectorDown, 'LIVE');
  assert.equal(banner.level, 'critical');
  assert.match(banner.title, /DETECTION DEGRADED/);
  assert.match(banner.title, /Rule detector \(R1-R7\)/);
  assert.deepEqual(banner.lines, detectorDown.warnings);
});

test('a module switched off on purpose is not reported as missing', () => {
  const mlOff = JSON.parse(JSON.stringify(healthy));
  mlOff.modules.ml = { enabled: false, loaded: false, error: null };
  assert.equal(systemStatusBanner(mlOff, 'LIVE'), null);
});

test('rejected input only (all modules loaded) gives a warning-level bar', () => {
  const rejected = JSON.parse(JSON.stringify(healthy));
  rejected.ok = false;
  rejected.warnings = ['2 telemetry record(s) and 1 alert(s) were malformed and skipped. Last: event: ValueError: bad timestamp'];
  const banner = systemStatusBanner(rejected, 'LIVE');
  assert.equal(banner.level, 'warning');
  assert.deepEqual(banner.lines, rejected.warnings);
});

test('ok false without warnings still explains where to look', () => {
  const banner = systemStatusBanner({ ok: false, warnings: [], modules: {} }, 'LIVE');
  assert.equal(banner.level, 'warning');
  assert.match(banner.lines[0], /api\/status/);
});

test('older backend without system_status shows an "unknown" warning, never silence', () => {
  const banner = systemStatusBanner(undefined, 'LIVE');
  assert.equal(banner.level, 'warning');
  assert.match(banner.title, /unknown/i);
});

test('applySnapshot stores system_status and re-renders when only it changes', () => {
  const state = new DashboardState({ incidents: [], connectionState: 'LIVE' });
  let renders = 0;
  state.subscribe(() => { renders += 1; });
  state.applySnapshot({ incidents: [], connectionState: 'LIVE', systemStatus: healthy });
  assert.equal(state.systemStatus.ok, true);
  state.applySnapshot({ incidents: [], connectionState: 'LIVE', systemStatus: detectorDown });
  assert.equal(state.systemStatus.ok, false);
  assert.equal(renders, 2);
  // copy, not the same object: later mutation of the snapshot does not leak into state
  detectorDown.modules.detector.loaded = 'mutated';
  assert.equal(state.systemStatus.modules.detector.loaded, false);
  detectorDown.modules.detector.loaded = false;
});

test('the bar component escapes backend text and hides itself when healthy', () => {
  const container = { innerHTML: '', hidden: true, className: '' };
  const state = { connectionState: 'LIVE', systemStatus: null };
  const bar = new SystemStatusBarComponent({ container, state });

  state.systemStatus = {
    ok: false,
    warnings: ['ML model NOT loaded: <img src=x onerror=alert(1)>'],
    modules: { ml: { enabled: true, loaded: false, error: 'x' } }
  };
  bar.render();
  assert.equal(container.hidden, false);
  assert.match(container.className, /critical/);
  assert.ok(!container.innerHTML.includes('<img'), 'backend text must be escaped');
  assert.match(container.innerHTML, /&lt;img/);

  state.systemStatus = healthy;
  bar.render();
  assert.equal(container.hidden, true);
  assert.equal(container.innerHTML, '');
});
