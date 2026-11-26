/**
 * UAV Defense Platform Ground Dashboard
 * Spec-Compliant Demo Fixtures
 *
 * Implements scenarios aligned with:
 * - Spec §8: Rules R01 to R16 with exact thresholds and severities.
 * - Spec §10.3: Communication Health states.
 * - Spec §11.1: Explainable Risk Score parameters.
 * - Spec §15: Red team scenarios RT01, RT05, GS1.
 * - Section 5: Reconciling visual direction with spec (no hostile aircraft, only anomaly locations).
 */

const NOW = Date.now();
const minutesAgo = (mins) => new Date(NOW - mins * 60 * 1000).toISOString();
const secondsAgo = (secs) => new Date(NOW - secs * 1000).toISOString();

export const INITIAL_DEMO_INCIDENTS = [
  {
    schema_version: '1.0.0',
    incident_id: 'INC-2026-001',
    vehicle_id: 'UAV-01',
    rule_id: 'R10',
    scenario_id: 'GS1',
    type: 'Position Jump',
    severity: 'CRITICAL',
    title: 'R10: Telemetry Position Jump Detected (Simulated Red-Team GS1)',
    plain_explanation:
      'Reported GPS position shifted by 520.4 m in a single telemetry sample, exceeding the airframe maximum speed constraint of 25.0 m/s. Anomaly indicative of simulated GNSS walk-off injection.',
    first_detected_utc: minutesAgo(2),
    last_updated_utc: secondsAgo(15),
    status: 'OPEN',
    acknowledged_by: null,
    acknowledged_at_utc: null,
    new_activity_since_ack: false,
    location: {
      lat: 31.2356,
      lon: 30.0444,
      alt_m: 120.5,
      area_label: 'Zone Alpha — Anomaly Point (Simulated)'
    },
    requested_action: {
      action_id: 'ACT-R10-FAILSAFE',
      label: 'Read-only monitoring: Arbiter automated RTL failsafe initiated onboard',
      requires_approval: false,
      decision: null,
      decided_by: null,
      decided_at_utc: null
    },
    recommendation: {
      what_to_do: 'Verify lost-link procedure and ArduPilot failsafe state through authorized ground channels.',
      why: 'Sudden 520 m position displacement violates kinematic model; flight controller is returning to launch point autonomously per §9.2.',
      expected_effect: 'UAV proceeds on emergency RTL profile to home coordinates (31.2310, 30.0380).',
      risk_of_inaction: 'If automatic failsafe were disabled, aircraft would drift outside designated mission safety geofence.'
    },
    evidence: {
      rule_id: 'R10',
      observed_value: 'Delta: 520.4 m in 0.10 s (implied speed: 5204 m/s)',
      threshold: 'Kinematic max: 25.0 m/s from SITL airframe parameters',
      time_utc: minutesAgo(2),
      logs: [
        '19:40:12.104 [INGEST] GLOBAL_POSITION_INT lat=31.235600, lon=30.044400, alt=120500',
        '19:40:12.105 [RULE_ENGINE] R10 POS_JUMP_TRIPPED: delta=520.4m dt=0.10s',
        '19:40:12.106 [ARBITER_ONBOARD] Automatic action RTL triggered per §9.2 authority rule',
        '19:40:12.210 [AUDIT] Logged automatic RTL proposal and execution confirmation'
      ],
      telemetry_rows: [
        { seq: 4210, time: minutesAgo(2.1), lat: 31.2312, lon: 30.0392, alt: 119.8, speed: 18.2 },
        { seq: 4211, time: minutesAgo(2.0), lat: 31.2356, lon: 30.0444, alt: 120.5, speed: 5204.0 }
      ],
      photo_record: {
        photo_id: 'PHOTO-SIM-042',
        timestamp_utc: minutesAgo(2),
        target_lat: 31.2312,
        target_lon: 30.0392,
        actual_lat: 31.2356,
        actual_lon: 30.0444,
        position_error_m: 482.3,
        altitude_m: 120.5,
        image_hash: 'SHA256:8b4e72c019efaa398d36125039ff01832bca2310',
        simulated_image_type: 'THERMAL_TARGET'
      }
    },
    risk_assessment: {
      score: 0.825,
      level: 'CRITICAL',
      formula: 'R = 0.30 A + 0.30 C + 0.25 S + 0.15 P',
      components: { A: 1.0, C: 0.5, S: 0.75, P: 1.0 },
      safety_floor_applied: false,
      explanation: 'Critical deterministic rule R10 active; consistency residual failure rate S=0.75; condition sustained >30s.',
      limitation_note: 'Operational concern measure inside the simulation — not a probability of attack.'
    },
    vehicle_state_at_trigger: {
      vehicle_id: 'UAV-01',
      mode: 'RTL',
      armed: true,
      lat: 31.2356,
      lon: 30.0444,
      alt_rel_m: 120.5,
      groundspeed_mps: 18.4,
      heading_deg: 215.0,
      battery_pct: 76.0,
      return_energy_needed_pct: 22.0,
      energy_margin_pct: 54.0,
      link_state: 'DEGRADED',
      seconds_since_heartbeat: 2.4,
      last_telemetry_utc: secondsAgo(15)
    },
    member_events: [
      {
        event_id: 'EVT-001-A',
        timestamp_utc: minutesAgo(2),
        rule_id: 'R10',
        severity: 'CRITICAL',
        value: '520.4 m step',
        threshold: '25.0 m/s limit',
        description: 'Position jump of 520.4 m in single sample exceeding kinematic limits'
      },
      {
        event_id: 'EVT-001-B',
        timestamp_utc: minutesAgo(1.9),
        rule_id: 'R07',
        severity: 'WARNING',
        value: 'Delta: 8.4 m',
        threshold: '3.5 m for 3 samples',
        description: 'GPS and barometric altitude disagree by 8.4 m'
      }
    ],
    provenance: 'simulated-red-team'
  },
  {
    schema_version: '1.0.0',
    incident_id: 'INC-2026-002',
    vehicle_id: 'UAV-01',
    rule_id: 'R16',
    scenario_id: 'GS3',
    type: 'Route Deviation',
    severity: 'WARNING',
    title: 'R16: Route Cross-Track Deviation Exceeding Threshold',
    plain_explanation:
      'Vehicle cross-track error measured at 4.6 m from planned mission corridor, exceeding the 2.0 m threshold with 0.5 m hysteresis. Digital twin indicates cross-wind drift or sensor misalignment.',
    first_detected_utc: minutesAgo(5),
    last_updated_utc: minutesAgo(1),
    status: 'OPEN',
    acknowledged_by: null,
    acknowledged_at_utc: null,
    new_activity_since_ack: false,
    location: {
      lat: 31.2405,
      lon: 30.0512,
      alt_m: 118.0,
      area_label: 'Waypoint Leg WP02-WP03'
    },
    requested_action: {
      action_id: 'ACT-R16-ACK',
      label: 'Operator Acknowledgement: Confirm visual track on ground map and monitor drift trend',
      requires_approval: false,
      decision: null,
      decided_by: null,
      decided_at_utc: null
    },
    recommendation: {
      what_to_do: 'Acknowledge warning and verify autopilot waypoint steering convergence.',
      why: 'Cross-track error is 4.6 m; safe mission boundary allows up to 15.0 m before geofence proximity warning R14.',
      expected_effect: 'Records operator oversight in audit log and suppresses duplicate warning notifications.',
      risk_of_inaction: 'If cross-track error continues to grow unchecked, flight path may intersect restricted zone boundary.'
    },
    evidence: {
      rule_id: 'R16',
      observed_value: 'Cross-track error: 4.6 m',
      threshold: '2.0 m limit (hysteresis: 0.5 m)',
      time_utc: minutesAgo(5),
      logs: [
        '19:37:50.012 [TWIN] Cross-track error exceeded 2.0m: current=4.6m on WP02->WP03',
        '19:37:50.014 [RULE_ENGINE] R16 ROUTE_DEVIATION Warning emitted',
        '19:38:15.220 [DIGITAL_TWIN] Planned heading 045 deg, actual track 052 deg'
      ],
      telemetry_rows: [
        { seq: 4180, time: minutesAgo(5), lat: 31.2398, lon: 30.0501, alt: 118.2, speed: 17.8 },
        { seq: 4185, time: minutesAgo(4.8), lat: 31.2405, lon: 30.0512, alt: 118.0, speed: 17.9 }
      ],
      photo_record: null
    },
    risk_assessment: {
      score: 0.445,
      level: 'MEDIUM',
      formula: 'R = 0.30 A + 0.30 C + 0.25 S + 0.15 P',
      components: { A: 0.5, C: 0.0, S: 0.35, P: 0.72 },
      safety_floor_applied: false,
      explanation: 'Warning rule R16 active; comms link healthy (C=0.0); twin residual S=0.35.',
      limitation_note: 'Operational concern measure inside the simulation — not a probability of attack.'
    },
    vehicle_state_at_trigger: {
      vehicle_id: 'UAV-01',
      mode: 'AUTO',
      armed: true,
      lat: 31.2405,
      lon: 30.0512,
      alt_rel_m: 118.0,
      groundspeed_mps: 17.9,
      heading_deg: 52.0,
      battery_pct: 82.0,
      return_energy_needed_pct: 20.0,
      energy_margin_pct: 62.0,
      link_state: 'HEALTHY',
      seconds_since_heartbeat: 0.6,
      last_telemetry_utc: minutesAgo(1)
    },
    member_events: [
      {
        event_id: 'EVT-002-A',
        timestamp_utc: minutesAgo(5),
        rule_id: 'R16',
        severity: 'WARNING',
        value: 'X-track 3.2 m',
        threshold: '2.0 m limit',
        description: 'Cross-track deviation above 2.0 m corridor boundary'
      },
      {
        event_id: 'EVT-002-B',
        timestamp_utc: minutesAgo(3.5),
        rule_id: 'R16',
        severity: 'WARNING',
        value: 'X-track 4.6 m',
        threshold: '2.0 m limit',
        description: 'Cross-track deviation peaked at 4.6 m'
      }
    ],
    provenance: 'demo'
  },
  {
    schema_version: '1.0.0',
    incident_id: 'INC-2026-003',
    vehicle_id: 'UAV-01',
    rule_id: 'R09',
    scenario_id: 'RT05',
    type: 'Unexpected Mode',
    severity: 'WARNING',
    title: 'R09: Unexpected Mode Request Received (Simulated Red-Team RT05)',
    plain_explanation:
      'A MAVLink SET_MODE command for GUIDED mode was intercepted on UDP 14550 without correlation to scheduled mission events. Mode was rejected by onboard arbiter authority rules (§9.1).',
    first_detected_utc: minutesAgo(10),
    last_updated_utc: minutesAgo(8),
    status: 'OPEN',
    acknowledged_by: null,
    acknowledged_at_utc: null,
    new_activity_since_ack: false,
    location: {
      lat: 31.2380,
      lon: 30.0460,
      alt_m: 120.0,
      area_label: 'Zone Bravo Corridor'
    },
    requested_action: {
      action_id: 'ACT-RT05-CONFIRM',
      label: 'Operator Approval Required: Increase downlink telemetry cadence on port 14550 (Non-critical ground action)',
      requires_approval: true,
      decision: null,
      decided_by: null,
      decided_at_utc: null
    },
    recommendation: {
      what_to_do: 'Approve non-critical ground monitoring adjustment to increase telemetry sampling rate.',
      why: 'Arbiter safely blocked unauthorized flight mode transition; enhanced telemetry will capture further spoofing signatures.',
      expected_effect: 'Ground node queries MAVLink stream rates at 10 Hz without changing vehicle flight authority.',
      risk_of_inaction: 'Slower telemetry rate may cause delayed detection if subsequent commands are injected.'
    },
    evidence: {
      rule_id: 'R09',
      observed_value: 'Requested: GUIDED (Mode 4), Current: AUTO (Mode 10)',
      threshold: 'Allowed mission modes: AUTO, RTL only',
      time_utc: minutesAgo(10),
      logs: [
        '19:32:10.880 [INGEST] SET_MODE command target_sys=1 target_comp=1 mode=GUIDED',
        '19:32:10.881 [ARBITER_ONBOARD] Authority Rule: Mode transition rejected — not permitted during cruise phase',
        '19:32:10.882 [RULE_ENGINE] R09 UNEXPECTED_MODE Warning emitted'
      ],
      telemetry_rows: [
        { seq: 3950, time: minutesAgo(10), lat: 31.2380, lon: 30.0460, alt: 120.0, speed: 18.0 }
      ],
      photo_record: null
    },
    risk_assessment: {
      score: 0.380,
      level: 'MEDIUM',
      formula: 'R = 0.30 A + 0.30 C + 0.25 S + 0.15 P',
      components: { A: 0.5, C: 0.0, S: 0.20, P: 0.53 },
      safety_floor_applied: false,
      explanation: 'Warning active; non-critical ground action awaits operator approval.',
      limitation_note: 'Operational concern measure inside the simulation — not a probability of attack.'
    },
    vehicle_state_at_trigger: {
      vehicle_id: 'UAV-01',
      mode: 'AUTO',
      armed: true,
      lat: 31.2380,
      lon: 30.0460,
      alt_rel_m: 120.0,
      groundspeed_mps: 18.0,
      heading_deg: 45.0,
      battery_pct: 86.0,
      return_energy_needed_pct: 18.0,
      energy_margin_pct: 68.0,
      link_state: 'HEALTHY',
      seconds_since_heartbeat: 0.5,
      last_telemetry_utc: minutesAgo(8)
    },
    member_events: [
      {
        event_id: 'EVT-003-A',
        timestamp_utc: minutesAgo(10),
        rule_id: 'R09',
        severity: 'WARNING',
        value: 'SET_MODE GUIDED',
        threshold: 'AUTO only',
        description: 'Attempted mode change to GUIDED rejected by arbiter'
      }
    ],
    provenance: 'simulated-red-team'
  },
  {
    schema_version: '1.0.0',
    incident_id: 'INC-2026-004',
    vehicle_id: 'UAV-01',
    rule_id: 'R15',
    scenario_id: 'MS1',
    type: 'Photo Target Verification',
    severity: 'INFO',
    title: 'R15: Simulated Reconnaissance Photo Triggered at Target Waypoint',
    plain_explanation:
      'Simulated camera trigger executed at planned target point (31.2420, 30.0540). Position error was 1.4 m, well within allowable 10.0 m operational tolerance (SC11 compliant).',
    first_detected_utc: minutesAgo(15),
    last_updated_utc: minutesAgo(15),
    status: 'INFO_ONLY',
    acknowledged_by: null,
    acknowledged_at_utc: null,
    new_activity_since_ack: false,
    location: {
      lat: 31.2420,
      lon: 30.0540,
      alt_m: 120.0,
      area_label: 'Target Area Zulu'
    },
    requested_action: {
      action_id: 'ACT-INFO-LOG',
      label: 'Information only — No operator action required',
      requires_approval: false,
      decision: null,
      decided_by: null,
      decided_at_utc: null
    },
    recommendation: {
      what_to_do: 'No operator action required. Imagery hash recorded in forensic black box.',
      why: 'Camera trigger occurred within 1.4 m of planned waypoint coordinates.',
      expected_effect: 'Forensic archive mirrors photo telemetry for post-flight reconstruction (SC11).',
      risk_of_inaction: 'None. Mission nominal.'
    },
    evidence: {
      rule_id: 'R15',
      observed_value: 'Position error: 1.4 m',
      threshold: 'Allowed tolerance: 10.0 m',
      time_utc: minutesAgo(15),
      logs: [
        '19:25:21.002 [CAMERA_SIM] Shutter triggered at WP03',
        '19:25:21.003 [FORENSICS] Stored simulated photo record: hash=SHA256:4a9e...',
        '19:25:21.004 [EVAL_SC11] Target error 1.4m recorded in metrics archive'
      ],
      telemetry_rows: [
        { seq: 3720, time: minutesAgo(15), lat: 31.2420, lon: 30.0540, alt: 120.0, speed: 17.5 }
      ],
      photo_record: {
        photo_id: 'PHOTO-SIM-001',
        timestamp_utc: minutesAgo(15),
        target_lat: 31.2420,
        target_lon: 30.0540,
        actual_lat: 31.24201,
        actual_lon: 30.05401,
        position_error_m: 1.4,
        altitude_m: 120.0,
        image_hash: 'SHA256:4a9e52c80112fa48194b3017ce998124ef12408b',
        simulated_image_type: 'EO_RECON'
      }
    },
    risk_assessment: {
      score: 0.030,
      level: 'LOW',
      formula: 'R = 0.30 A + 0.30 C + 0.25 S + 0.15 P',
      components: { A: 0.1, C: 0.0, S: 0.0, P: 0.0 },
      safety_floor_applied: false,
      explanation: 'Nominal operational status.',
      limitation_note: 'Operational concern measure inside the simulation — not a probability of attack.'
    },
    vehicle_state_at_trigger: {
      vehicle_id: 'UAV-01',
      mode: 'AUTO',
      armed: true,
      lat: 31.2420,
      lon: 30.0540,
      alt_rel_m: 120.0,
      groundspeed_mps: 17.5,
      heading_deg: 48.0,
      battery_pct: 91.0,
      return_energy_needed_pct: 16.0,
      energy_margin_pct: 75.0,
      link_state: 'HEALTHY',
      seconds_since_heartbeat: 0.3,
      last_telemetry_utc: minutesAgo(15)
    },
    member_events: [
      {
        event_id: 'EVT-004-A',
        timestamp_utc: minutesAgo(15),
        rule_id: 'R15',
        severity: 'INFO',
        value: 'Triggered, error 1.4m',
        threshold: '10.0 m',
        description: 'Simulated camera trigger successfully recorded at planned waypoint'
      }
    ],
    provenance: 'demo'
  },
  {
    schema_version: '1.0.0',
    incident_id: 'INC-2026-005',
    vehicle_id: 'UAV-01',
    rule_id: 'R01',
    scenario_id: 'RT00',
    type: 'System Health',
    severity: 'INFO',
    title: 'R01: Telemetry Link Health Check Completed Successfully',
    plain_explanation:
      'All 16 deterministic failsafe rules (R01–R16) verified operational. MAVLink packet sequence counter continuous with zero lost frames in current 5-minute sampling window.',
    first_detected_utc: minutesAgo(20),
    last_updated_utc: minutesAgo(20),
    status: 'INFO_ONLY',
    acknowledged_by: null,
    acknowledged_at_utc: null,
    new_activity_since_ack: false,
    location: {
      lat: 31.2310,
      lon: 30.0380,
      alt_m: 0.0,
      area_label: 'Ground Launch Station GCS'
    },
    requested_action: {
      action_id: 'ACT-INFO-STATUS',
      label: 'Information only — Routine system check',
      requires_approval: false,
      decision: null,
      decided_by: null,
      decided_at_utc: null
    },
    recommendation: {
      what_to_do: 'Maintain standard situational awareness.',
      why: 'Link heartbeat inter-arrival time is 0.20 s (nominal 1.0 s threshold).',
      expected_effect: 'Continuous forensic logging.',
      risk_of_inaction: 'None.'
    },
    evidence: {
      rule_id: 'R01',
      observed_value: 'Heartbeat interval: 0.20 s',
      threshold: 'R01 warning: > 2.0 s; R02 critical: > 5.0 s',
      time_utc: minutesAgo(20),
      logs: [
        '19:20:00.001 [HEALTH] MAVLink connection established on UDP 14550',
        '19:20:00.002 [RULES] Initialized rule set R01-R16',
        '19:20:00.005 [TWIN] Ground digital twin synchronized with SITL model'
      ],
      telemetry_rows: [],
      photo_record: null
    },
    risk_assessment: {
      score: 0.030,
      level: 'LOW',
      formula: 'R = 0.30 A + 0.30 C + 0.25 S + 0.15 P',
      components: { A: 0.1, C: 0.0, S: 0.0, P: 0.0 },
      safety_floor_applied: false,
      explanation: 'Nominal operational status.',
      limitation_note: 'Operational concern measure inside the simulation — not a probability of attack.'
    },
    vehicle_state_at_trigger: {
      vehicle_id: 'UAV-01',
      mode: 'AUTO',
      armed: true,
      lat: 31.2310,
      lon: 30.0380,
      alt_rel_m: 0.0,
      groundspeed_mps: 0.0,
      heading_deg: 0.0,
      battery_pct: 98.0,
      return_energy_needed_pct: 5.0,
      energy_margin_pct: 93.0,
      link_state: 'HEALTHY',
      seconds_since_heartbeat: 0.2,
      last_telemetry_utc: minutesAgo(20)
    },
    member_events: [
      {
        event_id: 'EVT-005-A',
        timestamp_utc: minutesAgo(20),
        rule_id: 'R01',
        severity: 'INFO',
        value: 'dt=0.20s',
        threshold: 'dt<2.0s',
        description: 'Heartbeat cadence nominal'
      }
    ],
    provenance: 'demo'
  }
];

export const DEMO_VEHICLE_STATE = {
  vehicle_id: 'UAV-01',
  reporting_status: 'Reporting 1/1 vehicles',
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
  link_state: 'HEALTHY',
  seconds_since_heartbeat: 0.4,
  last_telemetry_utc: secondsAgo(1),
  provenance: 'demo'
};

export const DEMO_MAP_DATA = {
  home_launch: { lat: 31.2310, lon: 30.0380, label: 'Launch Station (GCS Node 3)' },
  current_uav: { lat: 31.2382, lon: 30.0468, heading: 46.5, label: 'UAV-01 (Reported)' },
  twin_expected: { lat: 31.2380, lon: 30.0465, heading: 45.0, label: 'UAV-01 (Twin Expected)' },
  photo_target: { lat: 31.2420, lon: 30.0540, label: 'Photo Target Point (WP03)' },
  anomaly_location: { lat: 31.2356, lon: 30.0444, label: 'Anomaly Location (R10 Jump Point)' },
  planned_route: [
    { lat: 31.2310, lon: 30.0380, wp: 'WP01 (Launch)' },
    { lat: 31.2350, lon: 30.0430, wp: 'WP02 (Climb)' },
    { lat: 31.2420, lon: 30.0540, wp: 'WP03 (Target Photo)' },
    { lat: 31.2440, lon: 30.0480, wp: 'WP04 (Turn)' },
    { lat: 31.2360, lon: 30.0390, wp: 'WP05 (Inbound)' },
    { lat: 31.2310, lon: 30.0380, wp: 'WP06 (Return)' }
  ],
  actual_track: [
    { lat: 31.2310, lon: 30.0380 },
    { lat: 31.2330, lon: 30.0405 },
    { lat: 31.2350, lon: 30.0430 },
    { lat: 31.2365, lon: 30.0450 },
    { lat: 31.2382, lon: 30.0468 }
  ],
  geofence_boundary: [
    { lat: 31.2260, lon: 30.0320 },
    { lat: 31.2480, lon: 30.0360 },
    { lat: 31.2510, lon: 30.0580 },
    { lat: 31.2410, lon: 30.0650 },
    { lat: 31.2240, lon: 30.0520 },
    { lat: 31.2260, lon: 30.0320 }
  ]
};
