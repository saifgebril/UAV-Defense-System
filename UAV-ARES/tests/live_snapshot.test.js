/**
 * Tests for the live-mode additions to the dashboard state: snapshot polling and operator actions.
 * Run: node --test tests/live_snapshot.test.js
 */
import test from 'node:test';
import assert from 'node:assert/strict';

import { DashboardState } from '../gui/src/dashboard/state/dashboard_state.js';

function incident(overrides = {}) {
  return {
    incident_id: 'INC-2027-001',
    vehicle_id: 'UAV-01',
    rule_id: 'M1_COURSE_DEVIATION',
    severity: 'WARNING',
    status: 'OPEN',
    title: 'Course deviation',
    type: 'Course deviation',
    first_detected_utc: '2027-01-15T08:00:00Z',
    last_updated_utc: '2027-01-15T08:00:03Z',
    acknowledged_by: null,
    acknowledged_at_utc: null,
    new_activity_since_ack: false,
    member_events: [{
      event_id: 'EVT-1', timestamp_utc: '2027-01-15T08:00:00Z', rule_id: 'M1_COURSE_DEVIATION',
      severity: 'WARNING', value: '38.9 m', threshold: '30 m', description: 'off course'
    }],
    evidence: { rule_id: 'M1_COURSE_DEVIATION', observed_value: 38.9, threshold: 30, time_utc: '2027-01-15T08:00:03Z' },
    requested_action: { action_id: 'REVIEW_IMPACT', label: 'Review', requires_approval: true, decision: null },
    location: null,
    provenance: 'demo',
    ...overrides
  };
}

function liveState(remote = null) {
  const state = new DashboardState({
    incidents: [incident()], vehicleState: null, mapData: null, connectionState: 'LIVE'
  });
  state.remote = remote;
  return state;
}

test('applySnapshot replaces incidents and vehicle, and keeps the selected incident', () => {
  const state = liveState();
  state.setSelectedIncident('INC-2027-001');
  state.applySnapshot({
    incidents: [incident({ status: 'RESOLVED' })],
    vehicleState: { lat: -35.3, lon: 149.1, mode: 'AUTO', link_state: 'HEALTHY' },
    mapData: { actual_track: [] },
    connectionState: 'LIVE'
  });
  assert.equal(state.incidents[0].status, 'RESOLVED');
  assert.equal(state.vehicleState.lat, -35.3);
  assert.equal(state.selectedIncidentId, 'INC-2027-001');
});

test('an identical snapshot does not re-render, so map pan and zoom stay put', () => {
  const state = liveState();
  const snap = { incidents: [incident()], vehicleState: { lat: 1, lon: 2 }, mapData: {}, connectionState: 'LIVE' };
  let renders = 0;
  state.subscribe(() => { renders += 1; });
  state.applySnapshot(snap);
  state.applySnapshot(snap);
  state.applySnapshot(JSON.parse(JSON.stringify(snap)));
  assert.equal(renders, 1);
});

test('data identical to before an outage still clears the DISCONNECTED state', () => {
  const state = liveState();
  const snap = { incidents: [incident()], vehicleState: { lat: 1, lon: 2 }, mapData: {}, connectionState: 'LIVE' };
  state.applySnapshot(snap);
  state.setConnectionState('DISCONNECTED');                 // a poll failed
  assert.equal(state.connectionState, 'DISCONNECTED');
  assert.equal(state.incidents.length, 1);                  // last data stays on screen
  state.applySnapshot(JSON.parse(JSON.stringify(snap)));    // backend is back with the same data
  assert.equal(state.connectionState, 'LIVE');
});

test('acknowledging a warning is applied locally and sent to the backend', async () => {
  const calls = [];
  const state = liveState({
    acknowledgeWarning: async (id, op) => { calls.push(['ack', id, op]); return {}; },
    decideRecommendation: async () => ({})
  });
  state.acknowledgeWarning('INC-2027-001', 'operator_alpha');
  assert.equal(state.incidents[0].status, 'ACKNOWLEDGED');
  assert.deepEqual(calls, [['ack', 'INC-2027-001', 'operator_alpha']]);
});

test('a decision is sent to the backend', () => {
  const calls = [];
  const state = liveState({
    acknowledgeWarning: async () => ({}),
    decideRecommendation: async (id, decision, op) => { calls.push([id, decision, op]); return {}; }
  });
  state.decideRecommendation('INC-2027-001', 'APPROVED', 'operator_alpha');
  assert.deepEqual(calls, [['INC-2027-001', 'APPROVED', 'operator_alpha']]);
});

test('a backend that rejects the action does not crash the dashboard', async () => {
  const state = liveState({
    acknowledgeWarning: async () => { throw new Error('Server returned HTTP 409'); },
    decideRecommendation: async () => ({})
  });
  const originalError = console.error;
  console.error = () => {};
  try {
    assert.doesNotThrow(() => state.acknowledgeWarning('INC-2027-001', 'operator_alpha'));
    await new Promise((resolve) => setTimeout(resolve, 10));
  } finally {
    console.error = originalError;
  }
});

test('critical incidents are still refused locally and never reach the backend', () => {
  const calls = [];
  const state = new DashboardState({
    incidents: [incident({ severity: 'CRITICAL', member_events: [{ ...incident().member_events[0], severity: 'CRITICAL' }] })],
    connectionState: 'LIVE'
  });
  state.remote = { acknowledgeWarning: async (...a) => { calls.push(a); return {}; }, decideRecommendation: async () => ({}) };
  assert.throws(() => state.acknowledgeWarning('INC-2027-001', 'operator_alpha'), /Critical incidents cannot be acknowledged/);
  assert.equal(calls.length, 0);
});

test('without a remote (demo mode) acknowledgement stays local', () => {
  const state = liveState(null);
  assert.doesNotThrow(() => state.acknowledgeWarning('INC-2027-001', 'operator_alpha'));
  assert.equal(state.incidents[0].status, 'ACKNOWLEDGED');
});
