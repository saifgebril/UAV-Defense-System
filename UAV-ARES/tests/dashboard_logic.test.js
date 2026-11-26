/**
 * Automated Test Suite for UAV Defense Ground Dashboard Logic Engine
 * Uses Node.js native test runner (node:test) with zero external dependencies.
 */

import test from 'node:test';
import assert from 'node:assert/strict';

import { DashboardState } from '../gui/src/dashboard/state/dashboard_state.js';
import { AuditLogger } from '../gui/src/dashboard/state/audit_logger.js';
import { calculateRiskScore, calculateOpenAlertsCount, calculateRollingRates, groupEvents } from '../gui/src/dashboard/utils/calculations.js';
import { formatCoordinates, formatMetric, formatUtcTime, formatDataAge } from '../gui/src/dashboard/utils/formatters.js';
import { escapeHtml } from '../gui/src/dashboard/utils/sanitizers.js';
import { INITIAL_DEMO_INCIDENTS, DEMO_VEHICLE_STATE } from '../gui/src/dashboard/data/demo_fixtures.js';

test('1. Risk Score Calculation (Spec §11.1)', () => {
  // Test nominal baseline: A=0.1 (info), C=0 (healthy), S=0, P=0
  const nominal = calculateRiskScore({ A: 0.1, C: 'HEALTHY', S: 0, durationWorstConditionSec: 0 });
  assert.equal(nominal.score, 0.03);
  assert.equal(nominal.level, 'LOW');
  assert.equal(nominal.safetyFloorApplied, false);

  // Test warning condition: A=0.5, C=0.5 (degraded), S=0.2, P=15s (15/30 = 0.5)
  // Expected: 0.30*0.5 + 0.30*0.5 + 0.25*0.2 + 0.15*0.5 = 0.15 + 0.15 + 0.05 + 0.075 = 0.425
  const warning = calculateRiskScore({ A: 0.5, C: 'DEGRADED', S: 0.2, durationWorstConditionSec: 15 });
  assert.equal(warning.score, 0.425);
  assert.equal(warning.level, 'MEDIUM');

  // Test Safety Floor: Active Critical rule must ensure at least High (>= 0.50)
  // Even if raw calculation yields 0.30 (e.g. C=0, S=0, P=0, A=1.0 -> raw = 0.30)
  const floorTest = calculateRiskScore({
    A: 1.0,
    C: 'HEALTHY',
    S: 0.0,
    durationWorstConditionSec: 0,
    hasActiveCritical: true
  });
  assert.equal(floorTest.rawScore, 0.30);
  assert.equal(floorTest.score, 0.50); // Safety floor applied
  assert.equal(floorTest.safetyFloorApplied, true);
  assert.equal(floorTest.level, 'HIGH');

  // Test extreme critical: A=1.0, C=1.0, S=1.0, P=30s -> 0.3 + 0.3 + 0.25 + 0.15 = 1.0
  const maxCrit = calculateRiskScore({ A: 1.0, C: 'CRITICAL_OUTAGE', S: 1.0, durationWorstConditionSec: 30 });
  assert.equal(maxCrit.score, 1.0);
  assert.equal(maxCrit.level, 'CRITICAL');

  // Test limitation text presence (Spec §11.1 & §17)
  assert.equal(
    nominal.limitation,
    'Operational concern measure inside the simulation — not a probability of attack.'
  );
});

test('2. Missing Values & Stale Data Safety (Spec §10.1)', () => {
  // Rule: Missing values are never shown as zero
  assert.equal(formatMetric(null, 'm'), '—');
  assert.equal(formatMetric(undefined, '%'), '—');
  assert.equal(formatMetric(NaN, 'm/s'), '—');
  assert.notEqual(formatMetric(null), '0');

  // Normal value formatting
  assert.equal(formatMetric(18.54, 'm/s', 1), '18.5 m/s');
  assert.equal(formatMetric(0, '%', 0), '0 %');

  // Data age formatting
  assert.equal(formatDataAge(0.5), '< 1s');
  assert.equal(formatDataAge(24), '24s');
  assert.equal(formatDataAge(125), '2m 5s');
  assert.equal(formatDataAge(null), 'unknown age');

  // Coordinates explicitly labeled
  assert.equal(formatCoordinates(31.2356, 30.0444), 'lat: 31.2356, lon: 30.0444');
  assert.equal(formatCoordinates(null, null), 'lat: --, lon: --');
});

test('3. HTML Sanitization & Safety', () => {
  const dirty = '<script>alert("hack")</script>&"\'';
  const clean = escapeHtml(dirty);
  assert.equal(clean, '&lt;script&gt;alert(&quot;hack&quot;)&lt;/script&gt;&amp;&quot;&#39;');
  assert.equal(escapeHtml(null), '');
  assert.equal(escapeHtml(undefined), '');
});

test('4. Open Alerts Count & Rolling Rates (Spec §14.2 & Rule 4.5)', () => {
  const testIncidents = [
    { incident_id: '1', severity: 'CRITICAL', status: 'OPEN' },
    { incident_id: '2', severity: 'WARNING', status: 'OPEN' },
    { incident_id: '3', severity: 'WARNING', status: 'ACKNOWLEDGED' }, // acknowledged, not open
    { incident_id: '4', severity: 'INFO', status: 'INFO_ONLY' }, // info only, not open alert
    { incident_id: '5', severity: 'WARNING', status: 'RESOLVED' } // resolved, not open
  ];

  // Open alerts = Critical + unacknowledged Warnings = 1 (Critical) + 1 (open Warning) = 2
  const openCount = calculateOpenAlertsCount(testIncidents);
  assert.equal(openCount, 2);

  // Rolling rates test
  const now = Date.now();
  const timeIncidents = [
    {
      incident_id: 'A',
      first_detected_utc: new Date(now - 10 * 60 * 1000).toISOString(),
      member_events: [
        { timestamp_utc: new Date(now - 10 * 60 * 1000).toISOString() },
        { timestamp_utc: new Date(now - 8 * 60 * 1000).toISOString() }
      ]
    },
    {
      incident_id: 'B',
      first_detected_utc: new Date(now - 25 * 60 * 1000).toISOString(),
      member_events: [
        { timestamp_utc: new Date(now - 25 * 60 * 1000).toISOString() }
      ]
    },
    {
      // Outside 1 hour window
      incident_id: 'C',
      first_detected_utc: new Date(now - 90 * 60 * 1000).toISOString(),
      member_events: [
        { timestamp_utc: new Date(now - 90 * 60 * 1000).toISOString() }
      ]
    }
  ];

  const rates = calculateRollingRates(timeIncidents, 3600000, now);
  // In last 1 hour: 2 incidents (A, B) and 3 events
  assert.equal(rates.incidentsPerHour, 2);
  assert.equal(rates.eventsPerHour, 3);
});

test('5. Critical Incident Refusal Guard (Rule 4.3 & Spec §14.2)', () => {
  const auditLogger = new AuditLogger();
  const state = new DashboardState({
    incidents: INITIAL_DEMO_INCIDENTS,
    auditLogger
  });

  const criticalInc = state.incidents.find((i) => i.severity === 'CRITICAL');
  assert.ok(criticalInc, 'Critical incident fixture exists');

  // Rule 4.3: The acknowledge function must itself refuse Critical incidents (guard in state layer)
  assert.throws(
    () => {
      state.acknowledgeWarning(criticalInc.incident_id, 'test_operator');
    },
    /Critical incidents cannot be acknowledged or silenced/,
    'State layer must throw when attempting to acknowledge Critical incident'
  );

  // Confirm status did not change and no audit log was created
  assert.equal(criticalInc.status, 'OPEN');
  assert.equal(criticalInc.acknowledged_by, null);
  assert.equal(auditLogger.getEntries().length, 0);
});

test('6. Warning Acknowledgement & Audit Log Creation (Rule 4.4 & Spec SC8)', () => {
  const auditLogger = new AuditLogger();
  const state = new DashboardState({
    incidents: INITIAL_DEMO_INCIDENTS,
    auditLogger
  });

  const warningInc = state.incidents.find((i) => i.severity === 'WARNING');
  assert.ok(warningInc, 'Warning incident fixture exists');
  assert.equal(warningInc.status, 'OPEN');

  const beforeOpenCount = state.getOpenAlertsCount();

  // Acknowledge warning
  const res = state.acknowledgeWarning(warningInc.incident_id, 'operator_bravo');
  assert.equal(res.success, true);
  assert.equal(warningInc.status, 'ACKNOWLEDGED');
  assert.equal(warningInc.acknowledged_by, 'operator_bravo');
  assert.ok(warningInc.acknowledged_at_utc);

  // Open alerts count must decrease by 1
  const afterOpenCount = state.getOpenAlertsCount();
  assert.equal(afterOpenCount, beforeOpenCount - 1);

  // Audit entry must be recorded per Spec SC8
  const auditEntries = auditLogger.getEntries();
  assert.equal(auditEntries.length, 1);
  assert.equal(auditEntries[0].action_type, 'ACKNOWLEDGE_WARNING');
  assert.equal(auditEntries[0].operator_id, 'operator_bravo');
  assert.equal(auditEntries[0].incident_id, warningInc.incident_id);
});

test('7. Warning -> Critical Escalation Clears Acknowledgement (Rule 4.4)', () => {
  const auditLogger = new AuditLogger();
  const state = new DashboardState({
    incidents: INITIAL_DEMO_INCIDENTS,
    auditLogger
  });

  const warningInc = state.incidents.find((i) => i.severity === 'WARNING');
  assert.ok(warningInc);

  // Step 1: Acknowledge the warning
  state.acknowledgeWarning(warningInc.incident_id, 'operator_charlie');
  assert.equal(warningInc.status, 'ACKNOWLEDGED');

  // Step 2: Warning escalates to Critical (e.g. sustained condition)
  state.simulateEscalation(warningInc.incident_id);

  // Step 3: Verify acknowledgement is cleared and state reset
  assert.equal(warningInc.severity, 'CRITICAL');
  assert.equal(warningInc.status, 'OPEN');
  assert.equal(warningInc.acknowledged_by, null);
  assert.equal(warningInc.acknowledged_at_utc, null);

  // Step 4: Now that it is Critical, acknowledging it MUST be refused!
  assert.throws(
    () => {
      state.acknowledgeWarning(warningInc.incident_id, 'operator_charlie');
    },
    /Critical incidents cannot be acknowledged or silenced/
  );
});

test('8. New Activity Since Acknowledgement & Severity Aggregation (Rule 4.1 & 4.4)', () => {
  const auditLogger = new AuditLogger();
  const state = new DashboardState({
    incidents: [
      {
        incident_id: 'INC-TEST-01',
        severity: 'WARNING',
        status: 'OPEN',
        member_events: [
          { event_id: 'E1', severity: 'WARNING', timestamp_utc: new Date().toISOString() }
        ]
      }
    ],
    auditLogger
  });

  const inc = state.incidents[0];

  // Acknowledge the warning
  state.acknowledgeWarning('INC-TEST-01', 'operator_delta');
  assert.equal(inc.status, 'ACKNOWLEDGED');
  assert.equal(inc.new_activity_since_ack, false);

  // Add another warning event
  state.addNewEventToIncident('INC-TEST-01', {
    event_id: 'E2',
    severity: 'WARNING',
    timestamp_utc: new Date().toISOString(),
    description: 'Additional warning pulse'
  });

  // Verify new activity flag is raised
  assert.equal(inc.new_activity_since_ack, true);

  // Add a CRITICAL member event -> Incident severity elevates to CRITICAL (Rule 4.1)
  state.addNewEventToIncident('INC-TEST-01', {
    event_id: 'E3',
    severity: 'CRITICAL',
    timestamp_utc: new Date().toISOString(),
    description: 'Extreme spike'
  });

  assert.equal(inc.severity, 'CRITICAL');
  assert.equal(inc.status, 'OPEN'); // Reset from ACKNOWLEDGED
});

test('9. Filter & Search Logic and Persistent Critical Banner (Rule 4.3)', () => {
  const state = new DashboardState({
    incidents: INITIAL_DEMO_INCIDENTS
  });

  // Initial unfiltered list
  assert.equal(state.getFilteredIncidents().length, INITIAL_DEMO_INCIDENTS.length);

  // Filter by WARNING
  state.setSeverityFilter('WARNING');
  const warnings = state.getFilteredIncidents();
  assert.ok(warnings.length > 0);
  assert.ok(warnings.every((i) => i.severity === 'WARNING'));

  // Search by text "R10"
  state.setSeverityFilter('ALL');
  state.setSearchQuery('R10');
  const r10Search = state.getFilteredIncidents();
  assert.equal(r10Search.length, 1);
  assert.equal(r10Search[0].rule_id, 'R10');

  // Search for something that matches nothing in the queue
  state.setSearchQuery('NONEXISTENT_QUERY_XYZ');
  assert.equal(state.getFilteredIncidents().length, 0);

  // CRITICAL BANNER PERSISTENCE (Rule 4.3):
  // Filters and search must NEVER hide the active Critical banner!
  const criticals = state.getCriticalIncidents();
  assert.ok(criticals.length > 0, 'Critical incident remains accessible for banner');
  assert.equal(criticals[0].severity, 'CRITICAL');
});

test('10. Incident Grouping: 11 repeated R02 events produce one incident with 11 member events', () => {
  const baseTime = Date.now() - 60000;
  const elevenR02Events = Array.from({ length: 11 }, (_, i) => ({
    event_id: `EVT-R02-${String(i + 1).padStart(3, '0')}`,
    timestamp_utc: new Date(baseTime + i * 2000).toISOString(),
    rule_id: 'R02',
    vehicle_id: 'UAV-01',
    type: 'Heartbeat Lost',
    severity: 'CRITICAL',
    value: `gap ${(5.2 + i * 0.2).toFixed(1)}s`,
    threshold: '5.0s',
    description: `No heartbeat received for ${(5.2 + i * 0.2).toFixed(1)} seconds`
  }));

  // 1. Direct groupEvents call produces exactly 1 incident with 11 member events
  const grouped = groupEvents(elevenR02Events);
  assert.equal(grouped.length, 1, '11 repeated R02 events must produce exactly 1 active incident');
  
  const incident = grouped[0];
  assert.equal(incident.rule_id, 'R02');
  assert.equal(incident.vehicle_id, 'UAV-01');
  assert.equal(incident.type, 'Heartbeat Lost');
  assert.equal(incident.severity, 'CRITICAL');
  assert.equal(incident.status, 'OPEN');
  assert.equal(incident.member_events.length, 11, 'All 11 events must be preserved in member_events');
  
  // Verify all original events are preserved as member events with their original IDs
  for (let i = 0; i < 11; i++) {
    const expectedId = `EVT-R02-${String(i + 1).padStart(3, '0')}`;
    assert.equal(incident.member_events[i].event_id, expectedId);
    assert.equal(incident.member_events[i].rule_id, 'R02');
    assert.equal(incident.member_events[i].severity, 'CRITICAL');
  }

  // Verify timestamps: first detected is event 1, last updated is event 11
  assert.equal(incident.first_detected_utc, elevenR02Events[0].timestamp_utc);
  assert.equal(incident.last_updated_utc, elevenR02Events[10].timestamp_utc);

  // 2. State initialized with 11 repeated R02 events groups them into 1 incident
  const state = new DashboardState({ incidents: elevenR02Events });
  assert.equal(state.incidents.length, 1);
  assert.equal(state.incidents[0].member_events.length, 11);
  assert.equal(state.getFilteredIncidents().length, 1);

  // 3. Incremental ingestion via ingestEvent
  const freshState = new DashboardState({ incidents: [] });
  for (const ev of elevenR02Events) {
    freshState.ingestEvent(ev);
  }
  assert.equal(freshState.incidents.length, 1);
  assert.equal(freshState.incidents[0].member_events.length, 11);
});

test('11. Incident Grouping: Unrelated incidents remain separate (no merging by severity)', () => {
  const baseTime = Date.now() - 30000;
  const mixedEvents = [
    // 11 repeated R02 events (CRITICAL)
    ...Array.from({ length: 11 }, (_, i) => ({
      event_id: `EVT-R02-${String(i + 1).padStart(3, '0')}`,
      timestamp_utc: new Date(baseTime + i * 1000).toISOString(),
      rule_id: 'R02',
      vehicle_id: 'UAV-01',
      type: 'Heartbeat Lost',
      severity: 'CRITICAL',
      value: `gap ${(5.2 + i * 0.2).toFixed(1)}s`,
      threshold: '5.0s',
      description: `R02 heartbeat lost`
    })),
    // Unrelated Critical event (R10 Position Jump) - MUST NOT merge with R02
    {
      event_id: 'EVT-R10-001',
      timestamp_utc: new Date(baseTime + 12000).toISOString(),
      rule_id: 'R10',
      vehicle_id: 'UAV-01',
      type: 'Position Jump',
      severity: 'CRITICAL',
      value: '520m jump',
      threshold: '25m/s',
      description: 'Position jump detected'
    },
    // Unrelated Warning event (R16 Route Deviation)
    {
      event_id: 'EVT-R16-001',
      timestamp_utc: new Date(baseTime + 13000).toISOString(),
      rule_id: 'R16',
      vehicle_id: 'UAV-01',
      type: 'Route Deviation',
      severity: 'WARNING',
      value: '4.6m cross-track',
      threshold: '2.0m',
      description: 'Cross-track deviation'
    },
    // Unrelated Warning event (R09 Unexpected Mode) - MUST NOT merge with R16 despite same severity
    {
      event_id: 'EVT-R09-001',
      timestamp_utc: new Date(baseTime + 14000).toISOString(),
      rule_id: 'R09',
      vehicle_id: 'UAV-01',
      type: 'Unexpected Mode',
      severity: 'WARNING',
      value: 'GUIDED requested',
      threshold: 'AUTO only',
      description: 'Unexpected mode request'
    },
    // Unrelated Info event (R15 Photo Target)
    {
      event_id: 'EVT-R15-001',
      timestamp_utc: new Date(baseTime + 15000).toISOString(),
      rule_id: 'R15',
      vehicle_id: 'UAV-01',
      type: 'Photo Target Verification',
      severity: 'INFO',
      value: '1.4m error',
      threshold: '10m',
      description: 'Target photo triggered'
    }
  ];

  const grouped = groupEvents(mixedEvents);
  
  // Exactly 5 distinct incidents:
  // 1: R02 (11 events, CRITICAL)
  // 2: R10 (1 event, CRITICAL)
  // 3: R16 (1 event, WARNING)
  // 4: R09 (1 event, WARNING)
  // 5: R15 (1 event, INFO)
  assert.equal(grouped.length, 5, 'Must produce 5 separate incidents, not merged by severity');

  const r02 = grouped.find((i) => i.rule_id === 'R02');
  const r10 = grouped.find((i) => i.rule_id === 'R10');
  const r16 = grouped.find((i) => i.rule_id === 'R16');
  const r09 = grouped.find((i) => i.rule_id === 'R09');
  const r15 = grouped.find((i) => i.rule_id === 'R15');

  assert.ok(r02, 'R02 incident exists');
  assert.ok(r10, 'R10 incident exists');
  assert.ok(r16, 'R16 incident exists');
  assert.ok(r09, 'R09 incident exists');
  assert.ok(r15, 'R15 incident exists');

  assert.equal(r02.member_events.length, 11);
  assert.equal(r10.member_events.length, 1);
  assert.equal(r16.member_events.length, 1);
  assert.equal(r09.member_events.length, 1);
  assert.equal(r15.member_events.length, 1);

  // Verify criticals are not merged
  assert.notEqual(r02.incident_id, r10.incident_id);
  assert.equal(r02.severity, 'CRITICAL');
  assert.equal(r10.severity, 'CRITICAL');

  // Verify warnings are not merged
  assert.notEqual(r16.incident_id, r09.incident_id);
  assert.equal(r16.severity, 'WARNING');
  assert.equal(r09.severity, 'WARNING');
});

test('12. Warning Acknowledgment: Updates incident status and records forensic audit log', () => {
  const auditLogger = new AuditLogger();
  const warningIncident = {
    incident_id: 'INC-WARN-001',
    rule_id: 'R16',
    vehicle_id: 'UAV-01',
    type: 'Route Deviation',
    severity: 'WARNING',
    title: 'R16: Route Deviation',
    status: 'OPEN',
    member_events: [
      { event_id: 'EVT-1', rule_id: 'R16', severity: 'WARNING', timestamp_utc: new Date().toISOString() }
    ]
  };
  const otherWarning = {
    incident_id: 'INC-WARN-002',
    rule_id: 'R09',
    vehicle_id: 'UAV-01',
    type: 'Unexpected Mode',
    severity: 'WARNING',
    title: 'R09: Unexpected Mode',
    status: 'OPEN',
    member_events: [
      { event_id: 'EVT-2', rule_id: 'R09', severity: 'WARNING', timestamp_utc: new Date().toISOString() }
    ]
  };

  const state = new DashboardState({
    incidents: [warningIncident, otherWarning],
    auditLogger
  });

  // Acknowledge INC-WARN-001
  const operatorName = 'operator_verified';
  const result = state.acknowledgeWarning('INC-WARN-001', operatorName);
  
  assert.equal(result.success, true);
  const target = state.incidents.find((i) => i.incident_id === 'INC-WARN-001');
  assert.equal(target.status, 'ACKNOWLEDGED');
  assert.equal(target.acknowledged_by, operatorName);
  assert.ok(target.acknowledged_at_utc);
  assert.equal(target.new_activity_since_ack, false);

  // Other warning MUST remain OPEN
  const untouched = state.incidents.find((i) => i.incident_id === 'INC-WARN-002');
  assert.equal(untouched.status, 'OPEN');
  assert.equal(untouched.acknowledged_by, null);

  // Audit log verification
  const auditEntries = auditLogger.getEntries();
  assert.equal(auditEntries.length, 1);
  const entry = auditEntries[0];
  assert.equal(entry.action_type, 'ACKNOWLEDGE_WARNING');
  assert.equal(entry.incident_id, 'INC-WARN-001');
  assert.equal(entry.operator_id, operatorName);
  assert.ok(entry.timestamp_utc);

  // Generic alias acknowledge() also works
  const resultAlias = state.acknowledge('INC-WARN-002', 'operator_alias');
  assert.equal(resultAlias.success, true);
  assert.equal(untouched.status, 'ACKNOWLEDGED');
  assert.equal(auditLogger.getEntries().length, 2);
});

test('13. Critical Acknowledgment Guard: Rejected in application logic and UI', () => {
  const auditLogger = new AuditLogger();
  const criticalIncident = {
    incident_id: 'INC-CRIT-001',
    rule_id: 'R02',
    vehicle_id: 'UAV-01',
    type: 'Heartbeat Lost',
    severity: 'CRITICAL',
    title: 'R02: Heartbeat Lost',
    status: 'OPEN',
    member_events: [
      { event_id: 'EVT-CRIT-1', rule_id: 'R02', severity: 'CRITICAL', timestamp_utc: new Date().toISOString() }
    ]
  };

  const state = new DashboardState({
    incidents: [criticalIncident],
    auditLogger
  });

  // 1. acknowledgeWarning MUST throw on Critical
  assert.throws(
    () => {
      state.acknowledgeWarning('INC-CRIT-001', 'operator_unauthorized');
    },
    /Critical incidents cannot be acknowledged or silenced/
  );

  // 2. Generic acknowledge alias MUST also throw on Critical
  assert.throws(
    () => {
      state.acknowledge('INC-CRIT-001', 'operator_unauthorized');
    },
    /Critical incidents cannot be acknowledged or silenced/
  );

  // 3. Status must remain OPEN and acknowledged_by remains null
  const inc = state.incidents.find((i) => i.incident_id === 'INC-CRIT-001');
  assert.equal(inc.status, 'OPEN');
  assert.equal(inc.acknowledged_by, null);
  assert.equal(inc.acknowledged_at_utc, null);

  // 4. Audit log MUST NOT record an acknowledgment for the rejected attempt
  assert.equal(auditLogger.getEntries().length, 0);
});

test('14. Overview Counters: Correctly reflect incident counts vs raw member events', () => {
  const baseTime = Date.now() - 60000;
  const events = [
    // 11 repeated R02 events (CRITICAL) -> 1 incident
    ...Array.from({ length: 11 }, (_, i) => ({
      event_id: `EVT-R02-${i + 1}`,
      timestamp_utc: new Date(baseTime + i * 1000).toISOString(),
      rule_id: 'R02',
      vehicle_id: 'UAV-01',
      severity: 'CRITICAL'
    })),
    // 1 R10 event (CRITICAL) -> 1 incident
    {
      event_id: 'EVT-R10-1',
      timestamp_utc: new Date(baseTime + 12000).toISOString(),
      rule_id: 'R10',
      vehicle_id: 'UAV-01',
      severity: 'CRITICAL'
    },
    // 2 R16 events (WARNING) -> 1 incident
    {
      event_id: 'EVT-R16-1',
      timestamp_utc: new Date(baseTime + 13000).toISOString(),
      rule_id: 'R16',
      vehicle_id: 'UAV-01',
      severity: 'WARNING'
    },
    {
      event_id: 'EVT-R16-2',
      timestamp_utc: new Date(baseTime + 14000).toISOString(),
      rule_id: 'R16',
      vehicle_id: 'UAV-01',
      severity: 'WARNING'
    },
    // 1 R09 event (WARNING) -> 1 incident
    {
      event_id: 'EVT-R09-1',
      timestamp_utc: new Date(baseTime + 15000).toISOString(),
      rule_id: 'R09',
      vehicle_id: 'UAV-01',
      severity: 'WARNING'
    },
    // 1 R15 event (INFO) -> 1 incident
    {
      event_id: 'EVT-R15-1',
      timestamp_utc: new Date(baseTime + 16000).toISOString(),
      rule_id: 'R15',
      vehicle_id: 'UAV-01',
      severity: 'INFO'
    }
  ];

  // Total raw events = 11 + 1 + 2 + 1 + 1 = 16 events
  // Total grouped incidents = 5 incidents (2 Critical, 2 Warning, 1 Info)
  const state = new DashboardState({ incidents: events });
  assert.equal(state.incidents.length, 5, 'Must have 5 grouped incidents');

  // Verify Critical Incident counter counts INCIDENTS (2), NOT raw events (12)
  const criticalIncidentsCount = state.incidents.filter(
    (i) => i.severity === 'CRITICAL' && i.status !== 'RESOLVED'
  ).length;
  assert.equal(criticalIncidentsCount, 2, 'Critical incident count must be 2, NOT 12');

  // Verify Warning Incident counter counts INCIDENTS (2), NOT raw events (3)
  const warningIncidentsCount = state.incidents.filter(
    (i) => i.severity === 'WARNING' && i.status !== 'RESOLVED'
  ).length;
  assert.equal(warningIncidentsCount, 2, 'Warning incident count must be 2, NOT 3');

  // Verify Open Alerts count = Critical incidents (2) + Open Warning incidents (2) = 4 (NOT 15)
  const openAlertsCount = state.getOpenAlertsCount();
  assert.equal(openAlertsCount, 4, 'Open alerts must be 4 incidents (2 crit + 2 warn), NOT 15');

  // Verify Total Events counter counts raw member events (16)
  const totalEventsCount = state.incidents.reduce(
    (acc, i) => acc + (i.member_events?.length || 1),
    0
  );
  assert.equal(totalEventsCount, 16, 'Total events must reflect all 16 raw member events');

  // Verify rolling rates differentiate incidents per hour from events per hour
  const rates = state.getRollingRates();
  assert.equal(rates.incidentsPerHour, 5, 'Incidents rate must reflect 5 incidents/hr');
  assert.equal(rates.eventsPerHour, 16, 'Events rate must reflect 16 events/hr');

  // Acknowledge one Warning incident (R16)
  const r16Inc = state.incidents.find((i) => i.rule_id === 'R16');
  state.acknowledgeWarning(r16Inc.incident_id, 'test_operator');

  // Open alerts should now be 3 (2 Critical + 1 unacknowledged Warning)
  assert.equal(state.getOpenAlertsCount(), 3);
  // Total incidents and total events unchanged
  assert.equal(state.incidents.length, 5);
  assert.equal(
    state.incidents.reduce((acc, i) => acc + (i.member_events?.length || 1), 0),
    16
  );
});
