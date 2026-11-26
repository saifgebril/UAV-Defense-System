/**
 * UAV Defense Platform Ground Dashboard
 * Mathematical & Statistical Calculations Engine
 *
 * Implements:
 * - Spec §11.1 Explainable Risk Score calculation and safety floor.
 * - Alert counting (open alerts: Critical + unacknowledged Warnings).
 * - Rolling window incident and event rates based on real timestamps.
 * - Dynamic SVG sparkline point generation.
 */

/**
 * Calculates the explainable risk score per Spec §11.1.
 * Formula: R = 0.30 * A + 0.30 * C + 0.25 * S + 0.15 * P
 *
 * @param {Object} params
 * @param {number} params.A - Highest severity of active events (Info: 0.1, Warning: 0.5, Critical: 1.0, none: 0.0)
 * @param {string|number} params.C - Comm state or factor ('HEALTHY': 0, 'DEGRADED': 0.5, 'CRITICAL_OUTAGE': 1.0, 'RECOVERING': 0.5)
 * @param {number} params.S - Fraction of failing consistency checks in window (0.0 to 1.0)
 * @param {number} params.durationWorstConditionSec - Duration of worst active condition in seconds
 * @param {boolean} [params.hasActiveCritical=false] - Whether any active rule is Critical
 * @returns {Object} { score: number, level: string, components: { A, C, S, P }, safetyFloorApplied: boolean, limitation: string }
 */
export function calculateRiskScore({
  A = 0.0,
  C = 0.0,
  S = 0.0,
  durationWorstConditionSec = 0,
  hasActiveCritical = false
}) {
  // Normalize C if string passed
  let cFactor = 0.0;
  if (typeof C === 'string') {
    switch (C.toUpperCase()) {
      case 'CRITICAL_OUTAGE':
        cFactor = 1.0;
        break;
      case 'DEGRADED':
      case 'RECOVERING':
        cFactor = 0.5;
        break;
      case 'HEALTHY':
      default:
        cFactor = 0.0;
        break;
    }
  } else {
    cFactor = Math.min(1.0, Math.max(0.0, Number(C) || 0.0));
  }

  // Normalize A (0.0 to 1.0)
  const aFactor = Math.min(1.0, Math.max(0.0, Number(A) || 0.0));

  // Normalize S (0.0 to 1.0)
  const sFactor = Math.min(1.0, Math.max(0.0, Number(S) || 0.0));

  // P: duration of worst active condition over 30 s, capped at 1.0
  const pFactor = Math.min(1.0, Math.max(0.0, (Number(durationWorstConditionSec) || 0) / 30.0));

  // R = 0.30 A + 0.30 C + 0.25 S + 0.15 P
  let rawScore = 0.30 * aFactor + 0.30 * cFactor + 0.25 * sFactor + 0.15 * pFactor;
  rawScore = Math.round(rawScore * 1000) / 1000;

  // Safety floor: any active Critical rule means at least High (spec §11.1)
  // Levels: Low < 0.25, Medium < 0.50, High < 0.75, Critical >= 0.75
  let safetyFloorApplied = false;
  let finalScore = rawScore;

  if (hasActiveCritical || aFactor >= 1.0) {
    if (finalScore < 0.50) {
      finalScore = 0.50; // Safety floor ensures at least High level
      safetyFloorApplied = true;
    }
  }

  let level = 'LOW';
  if (finalScore >= 0.75) {
    level = 'CRITICAL';
  } else if (finalScore >= 0.50) {
    level = 'HIGH';
  } else if (finalScore >= 0.25) {
    level = 'MEDIUM';
  } else {
    level = 'LOW';
  }

  return {
    score: Number(finalScore.toFixed(3)),
    rawScore: Number(rawScore.toFixed(3)),
    level,
    components: {
      A: Number(aFactor.toFixed(2)),
      C: Number(cFactor.toFixed(2)),
      S: Number(sFactor.toFixed(2)),
      P: Number(pFactor.toFixed(2))
    },
    safetyFloorApplied,
    limitation: 'Operational concern measure inside the simulation — not a probability of attack.'
  };
}

/**
 * Calculates open alerts count per spec §14.2 & rule 4.5:
 * Open alerts = Critical incidents + unacknowledged Warning incidents.
 *
 * @param {Array<Object>} incidents
 * @returns {number}
 */
export function calculateOpenAlertsCount(incidents = []) {
  if (!Array.isArray(incidents)) return 0;
  return incidents.reduce((count, inc) => {
    if (!inc || inc.status === 'RESOLVED') return count;
    const sev = (inc.severity || '').toUpperCase();
    if (sev === 'CRITICAL') {
      // Critical is always open and cannot be acknowledged or silenced
      return count + 1;
    }
    if (sev === 'WARNING' && inc.status === 'OPEN') {
      // Unacknowledged warning
      return count + 1;
    }
    return count;
  }, 0);
}

/**
 * Calculates rolling rates of new incidents and events from timestamps.
 *
 * @param {Array<Object>} incidents - List of incidents
 * @param {number} [windowMs=3600000] - Rolling window in ms (default 1 hour = 3600000ms)
 * @param {number} [referenceTime=Date.now()] - Reference epoch
 * @returns {Object} { incidentsPerHour: number, eventsPerHour: number, activeIncidentsInWindow: number }
 */
export function calculateRollingRates(incidents = [], windowMs = 3600000, referenceTime = Date.now()) {
  if (!Array.isArray(incidents) || incidents.length === 0) {
    return { incidentsPerHour: 0, eventsPerHour: 0, activeIncidentsInWindow: 0 };
  }

  const windowStart = referenceTime - windowMs;
  let incidentCount = 0;
  let eventCount = 0;

  incidents.forEach((inc) => {
    const incTime = new Date(inc.first_detected_utc || inc.last_updated_utc).getTime();
    if (incTime >= windowStart && incTime <= referenceTime) {
      incidentCount++;
    }

    if (Array.isArray(inc.member_events)) {
      inc.member_events.forEach((ev) => {
        const evTime = new Date(ev.timestamp_utc).getTime();
        if (evTime >= windowStart && evTime <= referenceTime) {
          eventCount++;
        }
      });
    } else {
      if (incTime >= windowStart && incTime <= referenceTime) {
        eventCount++;
      }
    }
  });

  const hourMultiplier = 3600000 / windowMs;
  const incidentsPerHour = Math.round(incidentCount * hourMultiplier * 10) / 10;
  const eventsPerHour = Math.round(eventCount * hourMultiplier * 10) / 10;

  return {
    incidentsPerHour,
    eventsPerHour,
    activeIncidentsInWindow: incidentCount
  };
}

/**
 * Generates an SVG polyline/path string for sparklines given a time series.
 * @param {Array<number>} values - Array of numeric values
 * @param {number} [width=120]
 * @param {number} [height=28]
 * @returns {string} SVG path 'd' attribute
 */
export function generateSparklinePath(values = [], width = 120, height = 28) {
  if (!Array.isArray(values) || values.length === 0) {
    return `M 0,${height / 2} L ${width},${height / 2}`;
  }
  if (values.length === 1) {
    return `M 0,${height / 2} L ${width},${height / 2}`;
  }

  const min = Math.min(...values);
  const max = Math.max(...values);
  const range = max - min || 1;
  const padding = 3;
  const effectiveHeight = height - padding * 2;

  const points = values.map((val, idx) => {
    const x = (idx / (values.length - 1)) * width;
    const normalized = (val - min) / range;
    const y = height - padding - normalized * effectiveHeight;
    return `${x.toFixed(1)},${y.toFixed(1)}`;
  });

  return `M ${points.join(' L ')}`;
}

/**
 * Standard rule catalog metadata mapping R01 to R16.
 */
export const RULE_METADATA = {
  R01: {
    type: 'Link Latency',
    name: 'Telemetry Link Delayed',
    severity: 'WARNING',
    scenario_id: 'RT00',
    threshold: 'Gap above 2.0 s',
    plain_explanation: 'MAVLink heartbeat latency exceeded 2.0 s threshold.',
    recommendation: {
      what_to_do: 'Verify telemetry link hardware and RF noise levels.',
      why: 'Link latency approaching failsafe cutoff.',
      expected_effect: 'Telemetry stream restored to nominal cadence.',
      risk_of_inaction: 'Extended latency may trip R02 heartbeat loss.'
    }
  },
  R02: {
    type: 'Heartbeat Lost',
    name: 'Telemetry Heartbeat Lost (Simulated Red-Team RT01)',
    severity: 'CRITICAL',
    scenario_id: 'RT01',
    threshold: 'R02 threshold: 5.0 s',
    plain_explanation: 'No MAVLink heartbeat packet received for > 5.0 s. Communication monitor transitioned to CRITICAL_OUTAGE per spec §10.3.',
    recommendation: {
      what_to_do: 'Verify telemetry link hardware and monitor arbiter failsafe timer.',
      why: 'Heartbeat loss > 5.0 s indicates link disruption or jamming in simulation.',
      expected_effect: 'If heartbeat is not recovered within 10.0 s, arbiter executes autonomous RTL.',
      risk_of_inaction: 'Lost link prevents ground oversight; onboard arbiter must take safe action autonomously.'
    }
  },
  R03: {
    type: 'Channel Stale',
    name: 'Control Channel Stale',
    severity: 'WARNING',
    scenario_id: 'RT02',
    threshold: 'No update for > 3x nominal',
    plain_explanation: 'Control channel has not received updates for > 3x nominal period.',
    recommendation: {
      what_to_do: 'Check control channel uplink.',
      why: 'Control inputs may not be received by airframe.',
      expected_effect: 'Channel refreshed.',
      risk_of_inaction: 'Stale inputs could cause uncommanded flight deviations.'
    }
  },
  R04: {
    type: 'Timing Irregular',
    name: 'Timing Irregular',
    severity: 'WARNING',
    scenario_id: 'RT03',
    threshold: 'Inter-arrival > 4 stdev',
    plain_explanation: 'Packet inter-arrival jitter exceeds 4 standard deviations.',
    recommendation: {
      what_to_do: 'Monitor communication link for timing anomalies.',
      why: 'Possible packet buffering or radio interference.',
      expected_effect: 'Timing stabilizes.',
      risk_of_inaction: 'May indicate jamming or network saturation.'
    }
  },
  R05: {
    type: 'Sequence Gap',
    name: 'Sequence Gap',
    severity: 'WARNING',
    scenario_id: 'RT04',
    threshold: '> 5 missing seq in 10 s',
    plain_explanation: 'More than 5 missing sequence numbers detected in 10-second sampling window.',
    recommendation: {
      what_to_do: 'Check for packet drop on RF link.',
      why: 'Packet loss exceeds acceptable quality of service.',
      expected_effect: 'Packet sequencing recovers.',
      risk_of_inaction: 'Degraded telemetry resolution.'
    }
  },
  R06: {
    type: 'Replay Detected',
    name: 'Replay or Duplicate Frame',
    severity: 'CRITICAL',
    scenario_id: 'RT06',
    threshold: 'Duplicate sequence & payload',
    plain_explanation: 'Duplicate MAVLink sequence number and payload detected, indicating possible replay attack.',
    recommendation: {
      what_to_do: 'Reject replayed packets and verify telemetry source authentication.',
      why: 'Replay injection detected on telemetry port.',
      expected_effect: 'Malicious packets filtered.',
      risk_of_inaction: 'Spoofed commands may mislead navigation.'
    }
  },
  R07: {
    type: 'Sensor Disagreement',
    name: 'Source/Altitude Inconsistency',
    severity: 'WARNING',
    scenario_id: 'GS2',
    threshold: 'Alt diff > 3.5 m for 3 samples',
    plain_explanation: 'Barometric and GPS altitude disagree by > 3.5 m for 3 consecutive samples.',
    recommendation: {
      what_to_do: 'Cross-check sensor health and barometric calibration.',
      why: 'Altitude discrepancy exceeds sensor tolerance.',
      expected_effect: 'Identify faulty altitude sensor.',
      risk_of_inaction: 'Vertical navigation error.'
    }
  },
  R08: {
    type: 'Heading Disagreement',
    name: 'Heading Disagreement',
    severity: 'WARNING',
    scenario_id: 'GS4',
    threshold: 'IMU & mag diff > 15 deg',
    plain_explanation: 'Heading disagreement between IMU and magnetometer exceeds 15 degrees.',
    recommendation: {
      what_to_do: 'Inspect compass calibration and magnetic interference.',
      why: 'Sensor inconsistency in yaw estimation.',
      expected_effect: 'Heading estimate converges.',
      risk_of_inaction: 'Drift from planned flight path.'
    }
  },
  R09: {
    type: 'Unexpected Mode',
    name: 'Unexpected Mode Request Received (Simulated Red-Team RT05)',
    severity: 'WARNING',
    scenario_id: 'RT05',
    threshold: 'Mode not allowed in phase',
    plain_explanation: 'A MAVLink SET_MODE command for GUIDED mode was intercepted on UDP 14550 without correlation to scheduled mission events. Mode was rejected by onboard arbiter authority rules (§9.1).',
    recommendation: {
      what_to_do: 'Approve non-critical ground monitoring adjustment to increase telemetry sampling rate.',
      why: 'Arbiter safely blocked unauthorized flight mode transition; enhanced telemetry will capture further spoofing signatures.',
      expected_effect: 'Ground node queries MAVLink stream rates at 10 Hz without changing vehicle flight authority.',
      risk_of_inaction: 'Slower telemetry rate may cause delayed detection if subsequent commands are injected.'
    }
  },
  R10: {
    type: 'Position Jump',
    name: 'Telemetry Position Jump Detected (Simulated Red-Team GS1)',
    severity: 'CRITICAL',
    scenario_id: 'GS1',
    threshold: 'Kinematic max: 25.0 m/s from SITL airframe parameters',
    plain_explanation: 'Reported GPS position shifted by 520.4 m in a single telemetry sample, exceeding the airframe maximum speed constraint of 25.0 m/s. Anomaly indicative of simulated GNSS walk-off injection.',
    recommendation: {
      what_to_do: 'Verify lost-link procedure and ArduPilot failsafe state through authorized ground channels.',
      why: 'Sudden 520 m position displacement violates kinematic model; flight controller is returning to launch point autonomously per §9.2.',
      expected_effect: 'UAV proceeds on emergency RTL profile to home coordinates (31.2310, 30.0380).',
      risk_of_inaction: 'If automatic failsafe were disabled, aircraft would drift outside designated mission safety geofence.'
    }
  },
  R11: {
    type: 'Vibration High',
    name: 'Vibration Level High',
    severity: 'WARNING',
    scenario_id: 'HW01',
    threshold: 'Above sustained limit',
    plain_explanation: 'IMU vibration levels exceed sustained operational threshold.',
    recommendation: {
      what_to_do: 'Inspect motor and propeller balance.',
      why: 'High vibration degrades sensor accuracy.',
      expected_effect: 'Vibration within limits.',
      risk_of_inaction: 'Structural damage or sensor clipping.'
    }
  },
  R12: {
    type: 'Parameter Changed',
    name: 'Flight Parameter Modified',
    severity: 'CRITICAL',
    scenario_id: 'RT07',
    threshold: 'Differs from start snapshot',
    plain_explanation: 'A critical autopilot parameter differs from the authorized mission baseline snapshot.',
    recommendation: {
      what_to_do: 'Restore parameter baseline and investigate unauthorized modification.',
      why: 'Safety parameters altered in flight.',
      expected_effect: 'Parameters reverted to safe baseline.',
      risk_of_inaction: 'Unpredictable flight dynamics.'
    }
  },
  R13: {
    type: 'Energy Depletion',
    name: 'Insufficient Return Energy',
    severity: 'CRITICAL',
    scenario_id: 'EN01',
    threshold: 'Battery < energy to return + margin',
    plain_explanation: 'Remaining battery energy is below the calculated energy needed to return to launch plus safety margin.',
    recommendation: {
      what_to_do: 'Execute immediate return to launch or land at designated emergency waypoint.',
      why: 'Energy depletion imminent.',
      expected_effect: 'Safe landing before battery exhaustion.',
      risk_of_inaction: 'Loss of power in flight.'
    }
  },
  R14: {
    type: 'Geofence Breach',
    name: 'Geofence Boundary Breach',
    severity: 'CRITICAL',
    scenario_id: 'GF01',
    threshold: 'Position outside allowed area',
    plain_explanation: 'UAV has breached or is within critical proximity of the active safety geofence boundary.',
    recommendation: {
      what_to_do: 'Monitor onboard arbiter geofence recovery maneuver.',
      why: 'Airframe outside authorized airspace.',
      expected_effect: 'Autopilot turns back into containment volume.',
      risk_of_inaction: 'Airspace violation.'
    }
  },
  R15: {
    type: 'Photo Target Verification',
    name: 'Simulated Reconnaissance Photo Triggered at Target Waypoint',
    severity: 'INFO',
    scenario_id: 'MS1',
    threshold: 'Allowed tolerance: 10.0 m',
    plain_explanation: 'Simulated camera trigger executed at planned target point. Position error was within allowable operational tolerance (SC11 compliant).',
    recommendation: {
      what_to_do: 'No operator action required. Imagery hash recorded in forensic black box.',
      why: 'Camera trigger occurred within allowed operational tolerance.',
      expected_effect: 'Forensic archive mirrors photo telemetry for post-flight reconstruction (SC11).',
      risk_of_inaction: 'None. Mission nominal.'
    }
  },
  R16: {
    type: 'Route Deviation',
    name: 'Route Cross-Track Deviation Exceeding Threshold',
    severity: 'WARNING',
    scenario_id: 'GS3',
    threshold: '2.0 m limit (hysteresis: 0.5 m)',
    plain_explanation: 'Vehicle cross-track error measured from planned mission corridor exceeds 2.0 m threshold.',
    recommendation: {
      what_to_do: 'Acknowledge warning and verify autopilot waypoint steering convergence.',
      why: 'Cross-track error is above threshold; safe mission boundary allows up to 15.0 m before geofence proximity warning R14.',
      expected_effect: 'Records operator oversight in audit log and suppresses duplicate warning notifications.',
      risk_of_inaction: 'If cross-track error continues to grow unchecked, flight path may intersect restricted zone boundary.'
    }
  }
};

/**
 * Creates a fully formed incident object from a raw event.
 *
 * @param {Object} event
 * @param {number} [index=1]
 * @returns {Object} Complete Incident conforming to Data Contract
 */
export function createIncidentFromEvent(event, index = 1) {
  const ruleId = event.rule_id || 'R02';
  const meta = RULE_METADATA[ruleId] || {
    type: event.type || 'System Anomaly',
    name: event.title || `Rule ${ruleId} Anomaly`,
    severity: event.severity || 'WARNING',
    scenario_id: event.scenario_id || 'DEMO',
    threshold: event.threshold || 'N/A',
    plain_explanation: event.description || `Rule ${ruleId} anomaly detected.`,
    recommendation: {
      what_to_do: 'Inspect flight telemetry and maintain situational oversight.',
      why: 'Rule engine detection.',
      expected_effect: 'Operational monitoring active.',
      risk_of_inaction: 'Unmonitored anomaly.'
    }
  };

  const idNum = String(index).padStart(3, '0');
  const timestamp = event.timestamp_utc || new Date().toISOString();
  const severity = (event.severity || meta.severity || 'WARNING').toUpperCase();

  const memberEvent = {
    ...event,
    event_id: event.event_id || `EVT-${ruleId}-${idNum}-1`,
    timestamp_utc: timestamp,
    rule_id: ruleId,
    severity: severity,
    value: event.value || event.observed_value || 'Threshold exceeded',
    threshold: event.threshold || meta.threshold,
    description: event.description || meta.plain_explanation
  };

  return {
    schema_version: '1.0.0',
    incident_id: event.incident_id || `INC-2026-${idNum}`,
    vehicle_id: event.vehicle_id || 'UAV-01',
    rule_id: ruleId,
    scenario_id: event.scenario_id || meta.scenario_id || 'RT01',
    type: event.type || meta.type,
    severity: severity,
    title: event.title || `${ruleId}: ${meta.name}`,
    plain_explanation: event.plain_explanation || event.description || meta.plain_explanation,
    first_detected_utc: timestamp,
    last_updated_utc: timestamp,
    status: severity === 'INFO' ? 'INFO_ONLY' : (event.status || 'OPEN'),
    acknowledged_by: event.acknowledged_by || null,
    acknowledged_at_utc: event.acknowledged_at_utc || null,
    new_activity_since_ack: false,
    location: event.location || {
      lat: 31.2382,
      lon: 30.0468,
      alt_m: 119.5,
      area_label: 'Flight Corridor Point'
    },
    requested_action: event.requested_action || {
      action_id: `ACT-${ruleId}`,
      label: `Read-only monitoring: Arbiter ${ruleId} failsafe active`,
      requires_approval: false,
      decision: null,
      decided_by: null,
      decided_at_utc: null
    },
    recommendation: event.recommendation || meta.recommendation,
    evidence: event.evidence || {
      rule_id: ruleId,
      observed_value: memberEvent.value,
      threshold: memberEvent.threshold,
      time_utc: timestamp,
      logs: [
        `${timestamp.slice(11, 23)} [RULE_ENGINE] ${ruleId} tripped: ${memberEvent.value}`
      ],
      telemetry_rows: [],
      photo_record: event.photo_record || null
    },
    risk_assessment: event.risk_assessment || calculateRiskScore({
      A: severity === 'CRITICAL' ? 1.0 : (severity === 'WARNING' ? 0.5 : 0.1),
      C: severity === 'CRITICAL' ? 1.0 : 0.0,
      S: severity === 'CRITICAL' ? 0.4 : 0.2,
      durationWorstConditionSec: 15,
      hasActiveCritical: severity === 'CRITICAL'
    }),
    vehicle_state_at_trigger: event.vehicle_state_at_trigger || {
      vehicle_id: event.vehicle_id || 'UAV-01',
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
      link_state: severity === 'CRITICAL' ? 'CRITICAL_OUTAGE' : 'HEALTHY',
      seconds_since_heartbeat: severity === 'CRITICAL' ? 7.2 : 0.5,
      last_telemetry_utc: timestamp
    },
    member_events: [memberEvent],
    provenance: event.provenance || 'demo'
  };
}

/**
 * Groups repeated events into active incidents.
 *
 * Implements Task 1 & Spec §14.2:
 * - Groups repeated events for the same active condition (same rule_id & vehicle_id) into one incident.
 * - Preserves all original events as member events in `member_events`.
 * - Aggregates severity to highest member event severity.
 * - Keeps unrelated incidents strictly separate (never merges solely due to same severity).
 *
 * @param {Array<Object>} items - Array of events or pre-existing incidents
 * @param {Array<Object>} [existingIncidents=[]] - Existing incident collection to merge into
 * @returns {Array<Object>} Grouped incidents array
 */
export function groupEvents(items = [], existingIncidents = []) {
  const result = [];
  const incidentMap = new Map();

  const getKey = (vehicleId, ruleId) => `${vehicleId || 'UAV-01'}_${ruleId || 'UNKNOWN'}`;

  // 1. Populate map with existing incidents (deep cloned)
  if (Array.isArray(existingIncidents)) {
    for (const inc of existingIncidents) {
      if (!inc) continue;
      const clone = JSON.parse(JSON.stringify(inc));
      if (!Array.isArray(clone.member_events)) {
        clone.member_events = [];
      }
      if (clone.acknowledged_by === undefined) {
        clone.acknowledged_by = null;
      }
      if (clone.acknowledged_at_utc === undefined) {
        clone.acknowledged_at_utc = null;
      }
      result.push(clone);
      if (clone.status !== 'RESOLVED') {
        incidentMap.set(getKey(clone.vehicle_id, clone.rule_id), clone);
      }
    }
  }

  if (!Array.isArray(items) || items.length === 0) {
    return result;
  }

  let nextIdCounter = result.length + 1;

  // 2. Process incoming items
  for (const item of items) {
    if (!item) continue;

    const isIncident = Boolean(item.incident_id && Array.isArray(item.member_events));
    const vehicleId = item.vehicle_id || 'UAV-01';
    const ruleId = item.rule_id || (isIncident ? item.rule_id : 'UNKNOWN');
    const key = getKey(vehicleId, ruleId);

    const existing = incidentMap.get(key);

    if (existing && existing.status !== 'RESOLVED') {
      // Merge into existing active incident
      const eventsToAdd = isIncident
        ? (item.member_events.length > 0 ? item.member_events : [item])
        : [item];

      for (const ev of eventsToAdd) {
        const evSeverity = (ev.severity || item.severity || 'WARNING').toUpperCase();
        const evTimestamp = ev.timestamp_utc || item.last_updated_utc || new Date().toISOString();

        // Preserve all original event properties
        const memberEv = {
          ...ev,
          event_id: ev.event_id || `EVT-${ruleId}-${Date.now()}-${Math.random().toString(36).slice(2, 6)}`,
          timestamp_utc: evTimestamp,
          rule_id: ev.rule_id || ruleId,
          severity: evSeverity,
          value: ev.value || ev.observed_value || item.evidence?.observed_value || 'Threshold exceeded',
          threshold: ev.threshold || item.evidence?.threshold || '5.0s',
          description: ev.description || ev.plain_explanation || item.title || `${ruleId} condition detected`
        };

        existing.member_events.push(memberEv);

        if (new Date(evTimestamp).getTime() > new Date(existing.last_updated_utc).getTime()) {
          existing.last_updated_utc = evTimestamp;
          if (existing.evidence) {
            existing.evidence.time_utc = evTimestamp;
            existing.evidence.observed_value = memberEv.value;
          }
        }
        if (new Date(evTimestamp).getTime() < new Date(existing.first_detected_utc).getTime()) {
          existing.first_detected_utc = evTimestamp;
        }

        if (existing.status === 'ACKNOWLEDGED') {
          existing.new_activity_since_ack = true;
        }
      }

      // Recalculate highest severity
      const severityHierarchy = { CRITICAL: 3, WARNING: 2, INFO: 1 };
      let highestRank = 1;
      let highestSev = existing.severity;

      for (const ev of existing.member_events) {
        const rank = severityHierarchy[(ev.severity || '').toUpperCase()] || 1;
        if (rank > highestRank) {
          highestRank = rank;
          highestSev = (ev.severity || '').toUpperCase();
        }
      }

      if (highestSev === 'CRITICAL' && existing.severity !== 'CRITICAL') {
        existing.severity = 'CRITICAL';
        existing.status = 'OPEN';
        existing.acknowledged_by = null;
        existing.acknowledged_at_utc = null;
        existing.new_activity_since_ack = false;
      } else {
        existing.severity = highestSev;
      }
    } else {
      // Create new incident
      let newInc;
      if (isIncident) {
        newInc = JSON.parse(JSON.stringify(item));
        if (!Array.isArray(newInc.member_events)) {
          newInc.member_events = [];
        }
        if (newInc.acknowledged_by === undefined) {
          newInc.acknowledged_by = null;
        }
        if (newInc.acknowledged_at_utc === undefined) {
          newInc.acknowledged_at_utc = null;
        }
      } else {
        newInc = createIncidentFromEvent(item, nextIdCounter++);
      }

      result.push(newInc);
      if (newInc.status !== 'RESOLVED') {
        incidentMap.set(key, newInc);
      }
    }
  }

  return result;
}
