/**
 * UAV Defense Platform Ground Dashboard
 * Incident Details Panel Component
 *
 * Implements Section 6.G, Section 5, Section 4, and Section 3 Safety Constraints:
 * - Evidence tabs (Simulated Photo, Logs, Telemetry).
 * - Risk Assessment breakdown with non-negotiable limitation statement.
 * - Suggested response structure (what/why/effect/risk of inaction).
 * - Warning acknowledgement (creates audit record).
 * - Critical incidents CANNOT be acknowledged: disabled red button with explicit message.
 * - Ground override rendered as disabled with explicit "not connected" notice.
 */

import { ICONS } from '../icons.js';
import { formatUtcTime, formatRelativeTime, formatCoordinates, formatMetric } from '../utils/formatters.js';
import { escapeHtml } from '../utils/sanitizers.js';

export class IncidentDetailsComponent {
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
    const inc = this.state.getSelectedIncident();
    if (!inc) {
      this.container.classList.add('hidden');
      return;
    }
    this.container.classList.remove('hidden');

    const sev = (inc.severity || 'INFO').toUpperCase();
    let sevBadge = `<span class="badge badge-info">${ICONS.info} INFO</span>`;
    if (sev === 'CRITICAL') {
      sevBadge = `<span class="badge badge-critical">${ICONS.critical} CRITICAL</span>`;
    } else if (sev === 'WARNING') {
      sevBadge = `<span class="badge badge-warning">${ICONS.warning} WARNING</span>`;
    }

    const firstTime = formatUtcTime(inc.first_detected_utc);
    const relTime = formatRelativeTime(inc.first_detected_utc);
    const coordsStr = formatCoordinates(inc.location?.lat, inc.location?.lon);
    const activeTab = this.state.evidenceTab || 'image';

    // Evidence content rendering
    let evidenceHtml = '';
    if (activeTab === 'image') {
      if (inc.evidence?.photo_record) {
        const pr = inc.evidence.photo_record;
        evidenceHtml = `
          <div class="evidence-box">
            <div><strong>Simulated Photo Record (SC11)</strong></div>
            <div style="margin-top:4px;">Target Coordinates: ${formatCoordinates(pr.target_lat, pr.target_lon)}</div>
            <div>Actual Trigger Point: ${formatCoordinates(pr.actual_lat, pr.actual_lon)}</div>
            <div>Position Error: <strong style="color:var(--color-critical);">${formatMetric(pr.position_error_m, 'm')}</strong></div>
            <div>Altitude AGL: ${formatMetric(pr.altitude_m, 'm')}</div>
            <div class="mono" style="font-size:10px; margin-top:4px; word-break:break-all;">Image Hash: ${escapeHtml(pr.image_hash)}</div>
          </div>
        `;
      } else {
        evidenceHtml = `
          <div class="evidence-box">
            <div>Rule Triggered: <strong>${escapeHtml(inc.rule_id)}</strong></div>
            ${inc.detection_source ? `<div>Detected by: <strong>${escapeHtml(inc.detection_source)}</strong></div>` : ''}
            <div>Observed: <span class="mono">${escapeHtml(inc.evidence?.observed_value || '—')}</span></div>
            <div>Threshold: <span class="mono">${escapeHtml(inc.evidence?.threshold || '—')}</span></div>
            <div style="margin-top:6px; color:var(--text-muted); font-size:11px;">No camera trigger scheduled for this waypoint leg.</div>
          </div>
        `;
      }
    } else if (activeTab === 'logs') {
      const logs = inc.evidence?.logs || [];
      evidenceHtml = `
        <div class="evidence-box mono" style="font-size:11px; max-height:160px; overflow-y:auto;">
          ${logs.map((l) => `<div>${escapeHtml(l)}</div>`).join('') || '<div>No specific forensic log rows attached.</div>'}
        </div>
      `;
    } else if (activeTab === 'telemetry') {
      const rows = inc.evidence?.telemetry_rows || [];
      evidenceHtml = `
        <div class="evidence-box mono" style="font-size:11px; max-height:160px; overflow-y:auto;">
          ${rows.map((r) => `<div>seq=${r.seq} lat=${r.lat} lon=${r.lon} alt=${r.alt}m spd=${r.speed}m/s</div>`).join('') || '<div>Standard telemetry streams recorded in forensic archive.</div>'}
        </div>
      `;
    }

    // Member events list
    const memberEventsHtml = (inc.member_events || []).map((ev) => `
      <div style="padding:4px 0; border-bottom:1px solid var(--border-subtle); display:flex; justify-content:space-between; font-size:11px;">
        <span><strong>${escapeHtml(ev.rule_id)}</strong>: ${escapeHtml(ev.description)}</span>
        <span class="mono" style="color:var(--text-muted);">${formatUtcTime(ev.timestamp_utc)}</span>
      </div>
    `).join('');

    // Suggested response
    const rec = inc.recommendation || {
      what_to_do: 'Maintain standard situational oversight.',
      why: 'Anomaly within baseline thresholds.',
      expected_effect: 'Continued mission execution.',
      risk_of_inaction: 'None.'
    };

    // Action button logic
    let actionButtonsHtml = '';
    if (sev === 'CRITICAL') {
      actionButtonsHtml = `
        <div style="display:flex; flex-direction:column; gap:6px;">
          <button class="btn-danger-disabled" disabled aria-disabled="true" title="Critical incidents cannot be acknowledged or silenced">
            ${ICONS.forbidden}
            <span>Acknowledge</span>
          </button>
          <div class="ack-notice-text">
            <span>&bull; Critical incidents cannot be acknowledged or silenced.</span>
          </div>
        </div>
      `;
    } else if (sev === 'WARNING') {
      if (inc.status === 'ACKNOWLEDGED' && !inc.new_activity_since_ack) {
        actionButtonsHtml = `
          <button class="btn-secondary" disabled style="width:100%;">
            ${ICONS.check}
            <span>Acknowledged by ${escapeHtml(inc.acknowledged_by || 'Operator')}</span>
          </button>
        `;
      } else {
        actionButtonsHtml = `
          <button class="btn-warning-ack" id="btn-ack-warning" style="width:100%;">
            ${ICONS.warning}
            <span>${inc.new_activity_since_ack ? 'Re-Acknowledge Warning' : 'Acknowledge Warning'}</span>
          </button>
        `;
      }
    }

    // Recommendation approval buttons (if approval required for non-critical action)
    let approvalButtonsHtml = '';
    if (inc.requested_action && inc.requested_action.requires_approval) {
      const decision = inc.requested_action.decision;
      if (decision) {
        approvalButtonsHtml = `
          <div style="font-size:11px; padding:6px; background:rgba(37,99,235,0.15); border-radius:4px; text-align:center;">
            Recommendation Decision: <strong>${escapeHtml(decision)}</strong> by ${escapeHtml(inc.requested_action.decided_by || 'Operator')}
          </div>
        `;
      } else {
        approvalButtonsHtml = `
          <div style="display:flex; flex-direction:column; gap:4px; margin-top:8px;">
            <div style="font-size:11px; color:var(--color-cyan); font-weight:600;">Operator Decision Required:</div>
            <div class="approval-btns-row">
              <button class="btn-primary" id="btn-approve-rec" style="font-size:11px; padding:6px 10px;">
                ${ICONS.check} Approve Ground Action
              </button>
              <button class="btn-secondary" id="btn-reject-rec" style="font-size:11px; padding:6px 10px;">
                ${ICONS.close} Reject
              </button>
            </div>
          </div>
        `;
      }
    }

    this.container.innerHTML = `
      <div class="panel-header">
        <h3>Incident Details</h3>
        <button id="details-close-btn" class="map-btn" aria-label="Close Incident Details Panel">
          ${ICONS.close}
        </button>
      </div>

      <div class="panel-content">
        <!-- Severity & Title -->
        <div class="panel-title-section">
          <div>${sevBadge}</div>
          <h4>${escapeHtml(inc.title)}</h4>
          <p style="font-size:12px; color:var(--text-secondary); line-height:1.4;">
            ${escapeHtml(inc.plain_explanation)}
          </p>
        </div>

        <!-- Meta Info -->
        <div class="panel-meta-list">
          <div class="panel-meta-item">
            ${ICONS.clock}
            <span class="mono">${firstTime} (${relTime})</span>
          </div>
          <div class="panel-meta-item">
            ${ICONS.mapPin}
            <span class="mono">${coordsStr} &bull; ${escapeHtml(inc.location?.area_label || 'Mission Zone')}</span>
          </div>
          <div class="panel-meta-item">
            ${ICONS.uav}
            <span>Vehicle: <strong>${escapeHtml(inc.vehicle_id)}</strong> &bull; Mode: <strong>${escapeHtml(inc.vehicle_state_at_trigger?.mode || '--')}</strong> &bull; Link: <strong>${escapeHtml(inc.vehicle_state_at_trigger?.link_state || '--')}</strong></span>
          </div>
        </div>

        <!-- Simulated Photo Placeholder -->
        <div class="photo-preview-box">
          <div class="photo-label-overlay">SIMULATED PHOTO RECORD (SC11)</div>
          <div class="photo-canvas-area" id="photo-canvas-container">
            <svg viewBox="0 0 320 160" style="width:100%; height:100%;" aria-label="Simulated Photo Sensor Capture">
              <!-- Grid background -->
              <defs>
                <pattern id="thermalGrid" width="20" height="20" patternUnits="userSpaceOnUse">
                  <path d="M 20 0 L 0 0 0 20" fill="none" stroke="rgba(255,255,255,0.06)" stroke-width="1"/>
                </pattern>
              </defs>
              <rect width="100%" height="100%" fill="#040812"/>
              <rect width="100%" height="100%" fill="url(#thermalGrid)"/>
              
              <!-- Crosshair center -->
              <line x1="160" y1="20" x2="160" y2="140" stroke="rgba(255,255,255,0.2)" stroke-dasharray="2,2"/>
              <line x1="40" y1="80" x2="280" y2="80" stroke="rgba(255,255,255,0.2)" stroke-dasharray="2,2"/>

              <!-- Target Reticle -->
              <circle cx="160" cy="80" r="16" fill="none" stroke="#34d399" stroke-width="1.5"/>
              <text x="160" y="70" fill="#34d399" font-size="9" text-anchor="middle">PLANNED TARGET</text>

              <!-- Anomaly / Actual Offset Reticle -->
              ${inc.evidence?.photo_record ? `
                <rect x="180" y="55" width="28" height="28" fill="none" stroke="#ef4444" stroke-width="1.5"/>
                <text x="194" y="50" fill="#fca5a5" font-size="8" text-anchor="middle">ACTUAL POINT</text>
                <line x1="160" y1="80" x2="194" y2="69" stroke="#f87171" stroke-dasharray="3,2"/>
              ` : ''}

              <!-- Corner brackets -->
              <path d="M 20 30 L 20 20 L 30 20" fill="none" stroke="rgba(255,255,255,0.4)" stroke-width="1.5"/>
              <path d="M 300 30 L 300 20 L 290 20" fill="none" stroke="rgba(255,255,255,0.4)" stroke-width="1.5"/>
              <path d="M 20 130 L 20 140 L 30 140" fill="none" stroke="rgba(255,255,255,0.4)" stroke-width="1.5"/>
              <path d="M 300 130 L 300 140 L 290 140" fill="none" stroke="rgba(255,255,255,0.4)" stroke-width="1.5"/>
            </svg>
          </div>
          <div class="photo-meta-bar mono">
            <span>Sens: EO/IR Sim</span>
            <span>Error: ${formatMetric(inc.evidence?.photo_record?.position_error_m, 'm')}</span>
            <span>Alt: ${formatMetric(inc.location?.alt_m, 'm')}</span>
          </div>
        </div>

        <!-- Evidence Section with Tabs -->
        <div class="evidence-section">
          <div class="evidence-nav-tabs">
            <button class="evidence-tab-btn ${activeTab === 'image' ? 'active' : ''}" data-tab="image">Photo Record</button>
            <button class="evidence-tab-btn ${activeTab === 'logs' ? 'active' : ''}" data-tab="logs">Logs</button>
            <button class="evidence-tab-btn ${activeTab === 'telemetry' ? 'active' : ''}" data-tab="telemetry">Telemetry</button>
          </div>
          ${evidenceHtml}
        </div>

        <!-- Grouped Member Events -->
        <div style="background:var(--bg-input); border:1px solid var(--border-color); border-radius:4px; padding:10px;">
          <div style="font-weight:600; font-size:11px; margin-bottom:6px; color:#ffffff;">
            Grouped Member Events (${inc.member_events?.length || 1})
          </div>
          <div style="max-height:100px; overflow-y:auto;">
            ${memberEventsHtml}
          </div>
        </div>

        <!-- Risk Assessment Box (Spec §11.1) -->
        <div class="risk-box">
          <div class="risk-header-row">
            <div>
              <span style="font-size:11px; color:var(--text-muted); text-transform:uppercase;">Explainable Risk Score</span>
              <div class="risk-score-badge ${inc.risk_assessment?.level === 'CRITICAL' ? 'mono' : 'mono'}">
                Score: ${inc.risk_assessment?.score ?? '—'} &bull; Level: ${escapeHtml(inc.risk_assessment?.level || 'LOW')}
              </div>
            </div>
            <div class="risk-formula-text mono">
              ${escapeHtml(inc.risk_assessment?.formula || 'R = 0.30 A + 0.30 C + 0.25 S + 0.15 P')}
            </div>
          </div>
          <div class="mono" style="font-size:10.5px; color:var(--text-secondary);">
            Components: A=${inc.risk_assessment?.components?.A ?? '—'} &bull; C=${inc.risk_assessment?.components?.C ?? '—'} &bull; S=${inc.risk_assessment?.components?.S ?? '—'} &bull; P=${inc.risk_assessment?.components?.P ?? '—'}
            ${inc.risk_assessment?.safety_floor_applied ? ' &bull; <strong style="color:var(--color-warning);">Safety Floor Applied</strong>' : ''}
          </div>
          <div class="risk-limitation-warning">
            <strong>Limitation:</strong> Operational concern measure inside the simulation — not a probability of attack.
          </div>
        </div>

        <!-- Suggested Response (Spec §5.1 / §11.3) -->
        <div class="suggested-response-box">
          <div class="response-title">
            ${ICONS.defense}
            <span>Suggested Operational Response</span>
          </div>
          <div style="font-size:11.5px; display:flex; flex-direction:column; gap:4px;">
            <div><strong>What to do:</strong> ${escapeHtml(rec.what_to_do)}</div>
            <div><strong>Why:</strong> ${escapeHtml(rec.why)}</div>
            <div><strong>Expected effect:</strong> ${escapeHtml(rec.expected_effect)}</div>
            <div style="color:#fca5a5;"><strong>Risk of inaction:</strong> ${escapeHtml(rec.risk_of_inaction)}</div>
          </div>
          ${approvalButtonsHtml}
        </div>
      </div>

      <!-- Action Footer -->
      <div class="panel-actions-footer">
        ${actionButtonsHtml}
        
        <!-- Safety Rule 3.3: Ground override not wired up -->
        <div class="override-disabled-banner" title="Ground override (hold/cancel return) per spec §9.2 is not wired to flight authority">
          Ground Override (Hold/Cancel Return): <strong>Not Connected — Backend Integration Required</strong>
        </div>
      </div>
    `;

    this.setupListeners(inc);
  }

  setupListeners(inc) {
    // Close button
    const closeBtn = this.container.querySelector('#details-close-btn');
    if (closeBtn) {
      closeBtn.addEventListener('click', () => {
        this.container.classList.add('hidden');
      });
    }

    // Evidence tabs
    const tabBtns = this.container.querySelectorAll('.evidence-tab-btn');
    tabBtns.forEach((btn) => {
      btn.addEventListener('click', () => {
        const tab = btn.getAttribute('data-tab');
        this.state.setEvidenceTab(tab);
      });
    });

    // Warning Acknowledge button
    const ackBtn = this.container.querySelector('#btn-ack-warning');
    if (ackBtn) {
      ackBtn.addEventListener('click', () => {
        try {
          this.state.acknowledgeWarning(inc.incident_id);
        } catch (err) {
          alert(`Acknowledgement failed: ${err.message}`);
        }
      });
    }

    // Recommendation Decision buttons
    const approveBtn = this.container.querySelector('#btn-approve-rec');
    if (approveBtn) {
      approveBtn.addEventListener('click', () => {
        this.state.decideRecommendation(inc.incident_id, 'APPROVED');
      });
    }
    const rejectBtn = this.container.querySelector('#btn-reject-rec');
    if (rejectBtn) {
      rejectBtn.addEventListener('click', () => {
        this.state.decideRecommendation(inc.incident_id, 'REJECTED');
      });
    }
  }
}
