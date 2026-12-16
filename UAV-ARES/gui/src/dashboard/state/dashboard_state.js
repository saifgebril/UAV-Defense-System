/**
 * UAV Defense Platform Ground Dashboard
 * Core State Container & Alert Behavior Rules Engine
 *
 * Implements strict constraints:
 * - Section 3.1: Dashboard NEVER commands UAV.
 * - Rule 4.1: Pre-grouped incidents with member events; severity = highest member-event severity.
 * - Rule 4.3: CRITICAL incidents CANNOT be acknowledged or silenced (enforced via program guard).
 * - Rule 4.4: WARNINGS can be acknowledged (audit log created). If a Warning escalates to Critical,
 *             acknowledgement is cleared and it becomes non-acknowledgeable.
 * - Rule 4.5: Open alerts = Critical + unacknowledged Warnings; rolling alert rate computed from real timestamps.
 */

import { globalAuditLogger } from './audit_logger.js';
import { calculateRiskScore, calculateOpenAlertsCount, calculateRollingRates, groupEvents } from '../utils/calculations.js';

export { groupEvents };

export class DashboardState {
  constructor({
    incidents = [],
    vehicleState = null,
    mapData = null,
    auditLogger = globalAuditLogger,
    connectionState = 'DEMO',
    operator = { id: 'operator_alpha', name: 'Eng. Team', role: 'Ground Monitor' }
  } = {}) {
    this.incidents = groupEvents(incidents);
    this.vehicleState = vehicleState ? JSON.parse(JSON.stringify(vehicleState)) : null;
    this.mapData = mapData ? JSON.parse(JSON.stringify(mapData)) : null;
    this.auditLogger = auditLogger;
    this.systemStatus = null; // snapshot.system_status in live mode (contract 2.1b); null in demo mode
    this.connectionState = connectionState; // 'DEMO' | 'DISCONNECTED' | 'CONNECTING' | 'LIVE' | 'STALE'
    this.operator = operator;

    this.activePage = 'overview'; // 'overview' | 'alerts' | 'uavs' | 'defense' | 'analytics' | 'settings'
    this.selectedIncidentId = this.incidents.length > 0 ? this.incidents[0].incident_id : null;
    this.evidenceTab = 'image'; // 'image' | 'logs' | 'telemetry'

    this.filters = {
      severity: 'ALL', // 'ALL' | 'CRITICAL' | 'WARNING' | 'INFO'
      search: ''
    };

    this.sort = {
      column: 'time', // 'time' | 'severity' | 'type' | 'status'
      direction: 'desc'
    };

    /** @type {Set<Function>} */
    this.subscribers = new Set();

    /**
     * Optional backend sink for operator actions (set in live mode). Actions are applied locally
     * first, then sent to the backend, which records them in its audit log. The backend never
     * sends anything to the aircraft.
     */
    this.remote = null;
  }

  /**
   * Replaces the displayed data with a fresh backend snapshot (live mode polling).
   * Keeps the selected incident when it still exists.
   */
  applySnapshot({ incidents = [], vehicleState = null, mapData = null, connectionState = this.connectionState, systemStatus = null } = {}) {
    // Skip the re-render when nothing changed (keeps map pan and zoom stable between polls).
    const key = JSON.stringify([incidents, vehicleState, mapData, connectionState, systemStatus]);
    if (key === this.lastSnapshotKey && this.connectionState === connectionState) return;
    this.lastSnapshotKey = key;
    const previousSelection = this.selectedIncidentId;
    this.incidents = groupEvents(incidents);
    this.vehicleState = vehicleState ? JSON.parse(JSON.stringify(vehicleState)) : null;
    this.mapData = mapData ? JSON.parse(JSON.stringify(mapData)) : null;
    this.connectionState = connectionState;
    this.systemStatus = systemStatus ? JSON.parse(JSON.stringify(systemStatus)) : null;
    const stillThere = this.incidents.some((i) => i.incident_id === previousSelection);
    this.selectedIncidentId = stillThere ? previousSelection : (this.incidents[0]?.incident_id ?? null);
    this.notify();
  }

  /**
   * Subscribes a listener to state changes.
   * @param {Function} callback
   * @returns {Function} Unsubscribe function
   */
  subscribe(callback) {
    this.subscribers.add(callback);
    return () => this.subscribers.delete(callback);
  }

  notify() {
    this.subscribers.forEach((cb) => {
      try {
        cb(this);
      } catch (err) {
        console.error('Error in state subscriber:', err);
      }
    });
  }

  setActivePage(page) {
    this.activePage = page;
    this.notify();
  }

  setSelectedIncident(incidentId) {
    this.selectedIncidentId = incidentId;
    this.notify();
  }

  setEvidenceTab(tab) {
    this.evidenceTab = tab;
    this.notify();
  }

  setSeverityFilter(severity) {
    this.filters.severity = (severity || 'ALL').toUpperCase();
    this.notify();
  }

  setSearchQuery(query) {
    this.filters.search = query || '';
    this.notify();
  }

  setSort(column, direction) {
    this.sort.column = column;
    this.sort.direction = direction || (this.sort.direction === 'asc' ? 'desc' : 'asc');
    this.notify();
  }

  setConnectionState(status) {
    this.connectionState = status;
    this.notify();
  }

  updateVehicleTelemetry(newTelemetry) {
    this.vehicleState = { ...this.vehicleState, ...newTelemetry };
    this.notify();
  }

  /**
   * Operator Acknowledge Action (spec §14.2 & Section 3/4).
   * Refuses Critical incidents programmatically.
   *
   * @param {string} incidentId
   * @param {string} [operatorId]
   * @returns {Object} Result
   */
  acknowledgeWarning(incidentId, operatorId = this.operator.id) {
    const incident = this.incidents.find((i) => i.incident_id === incidentId);
    if (!incident) {
      throw new Error(`Incident not found: ${incidentId}`);
    }

    // Safety Constraint Rule 4.3:
    // Critical incidents cannot be acknowledged or silenced. Guard in state layer.
    if (incident.severity === 'CRITICAL') {
      const refusalMsg = 'Critical incidents cannot be acknowledged or silenced.';
      console.warn(`[SAFETY GUARD REFUSAL] Attempted to acknowledge Critical incident ${incidentId}: ${refusalMsg}`);
      throw new Error(refusalMsg);
    }

    // Only Warnings can be acknowledged
    if (incident.severity !== 'WARNING') {
      throw new Error(`Cannot acknowledge incident of severity ${incident.severity}; only Warnings may be acknowledged.`);
    }

    const timestamp_utc = new Date().toISOString();
    incident.status = 'ACKNOWLEDGED';
    incident.acknowledged_by = operatorId;
    incident.acknowledged_at_utc = timestamp_utc;
    incident.new_activity_since_ack = false;

    // Log to forensic audit trail (SC8)
    this.auditLogger.log({
      operator_id: operatorId,
      incident_id: incidentId,
      action_type: 'ACKNOWLEDGE_WARNING',
      details: `Operator ${operatorId} acknowledged warning ${incidentId} (${incident.rule_id}: ${incident.title})`,
      provenance: incident.provenance || 'demo'
    });

    this.notify();
    if (this.remote) {
      this.remote.acknowledgeWarning(incidentId, operatorId).catch((err) =>
        console.error('[Dashboard] Backend did not record the acknowledgement:', err.message));
    }
    return { success: true, incident };
  }

  /**
   * Generic operator Acknowledge action alias.
   * Delegates to acknowledgeWarning for Warning incidents, refusing Critical.
   *
   * @param {string} incidentId
   * @param {string} [operatorId]
   * @returns {Object} Result
   */
  acknowledge(incidentId, operatorId = this.operator.id) {
    return this.acknowledgeWarning(incidentId, operatorId);
  }

  /**
   * Operator Recommendation Decision (Approve / Reject non-critical actions).
   * @param {string} incidentId
   * @param {'APPROVED'|'REJECTED'} decision
   * @param {string} [operatorId]
   */
  decideRecommendation(incidentId, decision, operatorId = this.operator.id) {
    const incident = this.incidents.find((i) => i.incident_id === incidentId);
    if (!incident) {
      throw new Error(`Incident not found: ${incidentId}`);
    }
    if (!incident.requested_action || !incident.requested_action.requires_approval) {
      throw new Error(`Incident ${incidentId} does not require an approval decision.`);
    }

    const validDecisions = ['APPROVED', 'REJECTED'];
    if (!validDecisions.includes(decision)) {
      throw new Error(`Invalid decision '${decision}'. Must be APPROVED or REJECTED.`);
    }

    const timestamp_utc = new Date().toISOString();
    incident.requested_action.decision = decision;
    incident.requested_action.decided_by = operatorId;
    incident.requested_action.decided_at_utc = timestamp_utc;

    this.auditLogger.log({
      operator_id: operatorId,
      incident_id: incidentId,
      action_type: 'RECOMMENDATION_DECISION',
      details: `Operator ${operatorId} ${decision} recommendation for ${incidentId} (${incident.requested_action.label})`,
      provenance: incident.provenance || 'demo'
    });

    this.notify();
    if (this.remote) {
      this.remote.decideRecommendation(incidentId, decision, operatorId).catch((err) =>
        console.error('[Dashboard] Backend did not record the decision:', err.message));
    }
    return { success: true, incident };
  }

  /**
   * Simulates a Warning incident escalating to Critical (Rule 4.4).
   * Per Rule 4.4: "If a Warning incident later escalates to Critical,
   * its acknowledgement is cleared and it becomes non-acknowledgeable."
   *
   * @param {string} incidentId
   */
  simulateEscalation(incidentId) {
    const incident = this.incidents.find((i) => i.incident_id === incidentId);
    if (!incident) {
      throw new Error(`Incident not found: ${incidentId}`);
    }

    const previousSeverity = incident.severity;
    const wasAcknowledged = incident.status === 'ACKNOWLEDGED';

    incident.severity = 'CRITICAL';
    incident.status = 'OPEN'; // Reset to OPEN
    incident.acknowledged_by = null;
    incident.acknowledged_at_utc = null;
    incident.new_activity_since_ack = false;
    incident.last_updated_utc = new Date().toISOString();

    // Add escalating member event
    const escalationEvent = {
      event_id: `EVT-ESC-${Date.now()}`,
      timestamp_utc: incident.last_updated_utc,
      rule_id: incident.rule_id,
      severity: 'CRITICAL',
      value: 'Sustained beyond 10s',
      threshold: 'Critical threshold met',
      description: `Escalation: Condition sustained beyond tolerance, elevating incident from ${previousSeverity} to CRITICAL.`
    };
    if (!Array.isArray(incident.member_events)) {
      incident.member_events = [];
    }
    incident.member_events.push(escalationEvent);

    // Update risk assessment to reflect Critical
    incident.risk_assessment = calculateRiskScore({
      A: 1.0,
      C: this.vehicleState?.link_state || 'HEALTHY',
      S: 0.65,
      durationWorstConditionSec: 35,
      hasActiveCritical: true
    });

    this.auditLogger.log({
      operator_id: 'SYSTEM',
      incident_id: incidentId,
      action_type: 'INCIDENT_ESCALATION',
      details: `Incident ${incidentId} escalated from ${previousSeverity} to CRITICAL. Prior acknowledgement cleared: ${wasAcknowledged}.`,
      provenance: incident.provenance || 'demo'
    });

    this.notify();
    return { success: true, incident };
  }

  /**
   * Adds a new event to an existing incident.
   * If incident was acknowledged, flags 'new activity since acknowledgement' (Rule 4.4).
   * Recalculates highest severity of member events (Rule 4.1).
   *
   * @param {string} incidentId
   * @param {Object} event
   */
  addNewEventToIncident(incidentId, event) {
    const incident = this.incidents.find((i) => i.incident_id === incidentId);
    if (!incident) {
      throw new Error(`Incident not found: ${incidentId}`);
    }

    if (!Array.isArray(incident.member_events)) {
      incident.member_events = [];
    }
    incident.member_events.push(event);

    if (incident.status === 'ACKNOWLEDGED') {
      incident.new_activity_since_ack = true;
    }

    incident.last_updated_utc = event.timestamp_utc || new Date().toISOString();
    if (incident.evidence) {
      incident.evidence.time_utc = incident.last_updated_utc;
      if (event.value || event.observed_value) {
        incident.evidence.observed_value = event.value || event.observed_value;
      }
    }

    // Recalculate highest severity (Rule 4.1)
    const severityHierarchy = { CRITICAL: 3, WARNING: 2, INFO: 1 };
    let highestRank = severityHierarchy[incident.severity] || 1;
    let highestSeverity = incident.severity;

    incident.member_events.forEach((ev) => {
      const rank = severityHierarchy[(ev.severity || '').toUpperCase()] || 1;
      if (rank > highestRank) {
        highestRank = rank;
        highestSeverity = ev.severity.toUpperCase();
      }
    });

    if (highestSeverity === 'CRITICAL' && incident.severity !== 'CRITICAL') {
      // Escalated to critical
      incident.severity = 'CRITICAL';
      incident.status = 'OPEN';
      incident.acknowledged_by = null;
      incident.acknowledged_at_utc = null;
    } else {
      incident.severity = highestSeverity;
    }

    this.notify();
    return incident;
  }

  /**
   * Ingests a single event into the state.
   * If an active incident for the event's rule & vehicle already exists,
   * adds this event to that incident's member_events (grouping).
   * Otherwise, creates a new incident for this event.
   *
   * @param {Object} event
   * @returns {Object} Updated or created incident
   */
  ingestEvent(event) {
    if (!event) return null;
    const vehicleId = event.vehicle_id || 'UAV-01';
    const ruleId = event.rule_id || 'UNKNOWN';
    const activeInc = this.incidents.find(
      (i) => (i.vehicle_id || 'UAV-01') === vehicleId && i.rule_id === ruleId && i.status !== 'RESOLVED'
    );

    let targetIncident;
    if (activeInc) {
      targetIncident = this.addNewEventToIncident(activeInc.incident_id, event);
    } else {
      const grouped = groupEvents([event], this.incidents);
      this.incidents = grouped;
      targetIncident = this.incidents.find(
        (i) => (i.vehicle_id || 'UAV-01') === vehicleId && i.rule_id === ruleId && i.status !== 'RESOLVED'
      );
      this.notify();
    }
    return targetIncident;
  }

  /**
   * Ingests an array of raw events, grouping repeated events into active incidents.
   *
   * @param {Array<Object>} events
   * @returns {Array<Object>} Updated incidents list
   */
  ingestEvents(events = []) {
    this.incidents = groupEvents(events, this.incidents);
    this.notify();
    return this.incidents;
  }

  /**
   * Injects a new simulated Critical incident to test immediate push & persistent banner (Rule 4.3).
   * If an active R02 incident already exists on UAV-01, groups the repeated event into that incident (Task 1).
   */
  simulateNewCritical() {
    const timestamp_utc = new Date().toISOString();
    const existingR02 = this.incidents.find(
      (i) => (i.vehicle_id || 'UAV-01') === 'UAV-01' && i.rule_id === 'R02' && i.status !== 'RESOLVED'
    );

    if (existingR02) {
      const nextNum = existingR02.member_events.length + 1;
      const newEvt = {
        event_id: `EVT-R02-${String(nextNum).padStart(3, '0')}`,
        timestamp_utc: timestamp_utc,
        rule_id: 'R02',
        vehicle_id: 'UAV-01',
        type: 'Heartbeat Lost',
        severity: 'CRITICAL',
        value: `gap ${(7.0 + nextNum * 0.2).toFixed(1)}s`,
        threshold: '5.0s',
        description: `No heartbeat received for ${(7.0 + nextNum * 0.2).toFixed(1)} seconds`
      };

      this.addNewEventToIncident(existingR02.incident_id, newEvt);
      this.selectedIncidentId = existingR02.incident_id;

      if (this.vehicleState) {
        this.vehicleState.link_state = 'CRITICAL_OUTAGE';
        this.vehicleState.seconds_since_heartbeat = Number((7.0 + nextNum * 0.2).toFixed(1));
      }

      this.auditLogger.log({
        operator_id: 'DEMO_INJECTION',
        incident_id: existingR02.incident_id,
        action_type: 'INJECT_CRITICAL_DEMO',
        details: `Simulated injection of repeated R02 Heartbeat Loss event (member #${nextNum})`,
        provenance: 'simulated-red-team'
      });

      this.notify();
      return existingR02;
    }

    const idNum = String(this.incidents.length + 1).padStart(3, '0');
    const newInc = {
      schema_version: '1.0.0',
      incident_id: `INC-2026-${idNum}`,
      vehicle_id: 'UAV-01',
      rule_id: 'R02',
      scenario_id: 'RT01',
      type: 'Heartbeat Lost',
      severity: 'CRITICAL',
      title: 'R02: Telemetry Heartbeat Lost (Simulated Red-Team RT01)',
      plain_explanation:
        'No MAVLink heartbeat packet received for > 5.0 s (current gap: 7.2 s). Communication monitor transitioned to CRITICAL_OUTAGE per spec §10.3.',
      first_detected_utc: timestamp_utc,
      last_updated_utc: timestamp_utc,
      status: 'OPEN',
      acknowledged_by: null,
      acknowledged_at_utc: null,
      new_activity_since_ack: false,
      location: {
        lat: this.vehicleState?.lat || 31.2382,
        lon: this.vehicleState?.lon || 30.0468,
        alt_m: this.vehicleState?.alt_rel_m || 119.5,
        area_label: 'Flight Corridor Point'
      },
      requested_action: {
        action_id: 'ACT-R02-LINK-LOSS',
        label: 'Read-only monitoring: Arbiter link loss countdown active (§9.2)',
        requires_approval: false,
        decision: null,
        decided_by: null,
        decided_at_utc: null
      },
      recommendation: {
        what_to_do: 'Verify telemetry link hardware and monitor arbiter failsafe timer.',
        why: 'Heartbeat loss > 5.0 s indicates link disruption or jamming in simulation.',
        expected_effect: 'If heartbeat is not recovered within 10.0 s, arbiter executes autonomous RTL.',
        risk_of_inaction: 'Lost link prevents ground oversight; onboard arbiter must take safe action autonomously.'
      },
      evidence: {
        rule_id: 'R02',
        observed_value: 'Heartbeat gap: 7.2 s',
        threshold: 'R02 threshold: 5.0 s',
        time_utc: timestamp_utc,
        logs: [
          `${timestamp_utc.slice(11, 23)} [COMM] Heartbeat gap exceeded 5.0s`,
          `${timestamp_utc.slice(11, 23)} [STATE_MACHINE] Link state -> CRITICAL_OUTAGE`
        ],
        telemetry_rows: [],
        photo_record: null
      },
      risk_assessment: {
        score: 0.850,
        level: 'CRITICAL',
        formula: 'R = 0.30 A + 0.30 C + 0.25 S + 0.15 P',
        components: { A: 1.0, C: 1.0, S: 0.40, P: 1.0 },
        safetyFloorApplied: false,
        explanation: 'Heartbeat outage sustained; link state CRITICAL_OUTAGE.',
        limitation_note: 'Operational concern measure inside the simulation — not a probability of attack.'
      },
      vehicle_state_at_trigger: {
        vehicle_id: 'UAV-01',
        mode: 'AUTO',
        armed: true,
        lat: 31.2382,
        lon: 30.0468,
        alt_rel_m: 119.5,
        groundspeed_mps: 18.2,
        heading_deg: 46.5,
        battery_pct: 74.5,
        return_energy_needed_pct: 21.0,
        energy_margin_pct: 53.5,
        link_state: 'CRITICAL_OUTAGE',
        seconds_since_heartbeat: 7.2,
        last_telemetry_utc: timestamp_utc
      },
      member_events: [
        {
          event_id: `EVT-${idNum}-A`,
          timestamp_utc: timestamp_utc,
          rule_id: 'R02',
          severity: 'CRITICAL',
          value: 'gap 7.2s',
          threshold: '5.0s',
          description: 'No heartbeat received for 7.2 seconds'
        }
      ],
      provenance: 'simulated-red-team'
    };

    this.incidents.unshift(newInc);
    this.selectedIncidentId = newInc.incident_id;

    if (this.vehicleState) {
      this.vehicleState.link_state = 'CRITICAL_OUTAGE';
      this.vehicleState.seconds_since_heartbeat = 7.2;
    }

    this.auditLogger.log({
      operator_id: 'DEMO_INJECTION',
      incident_id: newInc.incident_id,
      action_type: 'INJECT_CRITICAL_DEMO',
      details: 'Simulated injection of R02 Heartbeat Loss Critical incident',
      provenance: 'simulated-red-team'
    });

    this.notify();
    return newInc;
  }

  // --- Selectors & Computed Properties ---

  getSelectedIncident() {
    return this.incidents.find((i) => i.incident_id === this.selectedIncidentId) || this.incidents[0] || null;
  }

  /**
   * Returns all active Critical incidents for the persistent banner.
   * Crucial (Rule 4.3): This is INDEPENDENT of filters and search.
   * @returns {Array<Object>}
   */
  getCriticalIncidents() {
    return this.incidents.filter((i) => i.severity === 'CRITICAL' && i.status !== 'RESOLVED');
  }

  /**
   * Returns filtered and sorted incidents.
   * @returns {Array<Object>}
   */
  getFilteredIncidents() {
    const sevFilter = this.filters.severity;
    const query = (this.filters.search || '').trim().toLowerCase();

    let list = this.incidents.filter((inc) => {
      // Severity filter
      if (sevFilter !== 'ALL' && (inc.severity || '').toUpperCase() !== sevFilter) {
        return false;
      }
      // Text search: matches incident ID, rule ID, type, description, title
      if (query) {
        const match =
          (inc.incident_id || '').toLowerCase().includes(query) ||
          (inc.rule_id || '').toLowerCase().includes(query) ||
          (inc.type || '').toLowerCase().includes(query) ||
          (inc.title || '').toLowerCase().includes(query) ||
          (inc.plain_explanation || '').toLowerCase().includes(query);
        if (!match) return false;
      }
      return true;
    });

    // Sorting
    const col = this.sort.column;
    const dir = this.sort.direction === 'asc' ? 1 : -1;
    const severityOrder = { CRITICAL: 3, WARNING: 2, INFO: 1 };

    list.sort((a, b) => {
      if (col === 'time') {
        const tA = new Date(a.first_detected_utc || a.last_updated_utc).getTime();
        const tB = new Date(b.first_detected_utc || b.last_updated_utc).getTime();
        return (tA - tB) * dir;
      }
      if (col === 'severity') {
        const sA = severityOrder[(a.severity || '').toUpperCase()] || 0;
        const sB = severityOrder[(b.severity || '').toUpperCase()] || 0;
        return (sA - sB) * dir;
      }
      if (col === 'type') {
        return (a.type || '').localeCompare(b.type || '') * dir;
      }
      if (col === 'status') {
        return (a.status || '').localeCompare(b.status || '') * dir;
      }
      return 0;
    });

    return list;
  }

  /**
   * Computes open alerts count (Critical + unacknowledged Warnings).
   * @returns {number}
   */
  getOpenAlertsCount() {
    return calculateOpenAlertsCount(this.incidents);
  }

  /**
   * Computes rolling alert rates from real timestamps.
   * @returns {Object}
   */
  getRollingRates() {
    return calculateRollingRates(this.incidents, 3600000, Date.now());
  }

  /**
   * Aggregates recent activity events chronologically.
   * @returns {Array<Object>}
   */
  getRecentActivityEvents() {
    const events = [];
    this.incidents.forEach((inc) => {
      if (Array.isArray(inc.member_events)) {
        inc.member_events.forEach((ev) => {
          events.push({
            incident_id: inc.incident_id,
            event_id: ev.event_id,
            rule_id: ev.rule_id,
            severity: ev.severity,
            timestamp_utc: ev.timestamp_utc,
            description: ev.description || inc.title,
            provenance: inc.provenance
          });
        });
      }
    });

    // Sort descending by time
    events.sort((a, b) => new Date(b.timestamp_utc).getTime() - new Date(a.timestamp_utc).getTime());
    return events;
  }
}
