/**
 * UAV Defense Platform Ground Dashboard
 * Audit Logger
 *
 * Implements Spec SC8: Every decision, recommendation, approval, override,
 * and operator action must be recorded in the audit log.
 */

export class AuditLogger {
  constructor() {
    /** @type {Array<Object>} */
    this.entries = [];
  }

  /**
   * Records an audit event.
   * @param {Object} entry
   * @param {string} entry.operator_id
   * @param {string} entry.incident_id
   * @param {string} entry.action_type - e.g. 'ACKNOWLEDGE_WARNING', 'RECOMMENDATION_DECISION'
   * @param {string} entry.details
   * @param {string} [entry.provenance='demo']
   * @returns {Object} The recorded audit entry
   */
  log({
    operator_id = 'operator_alpha',
    incident_id,
    action_type,
    details,
    provenance = 'demo'
  }) {
    const timestamp_utc = new Date().toISOString();
    const idNum = String(this.entries.length + 1).padStart(4, '0');
    const audit_id = `AUD-${new Date().toISOString().slice(0, 10).replace(/-/g, '')}-${idNum}`;

    const auditEntry = {
      audit_id,
      timestamp_utc,
      operator_id,
      incident_id,
      action_type,
      details,
      provenance
    };

    this.entries.unshift(auditEntry);
    return auditEntry;
  }

  /**
   * Retrieves all entries.
   * @returns {Array<Object>}
   */
  getEntries() {
    return [...this.entries];
  }

  /**
   * Clears audit log (used in testing).
   */
  clear() {
    this.entries = [];
  }
}

export const globalAuditLogger = new AuditLogger();
