/**
 * UAV Defense Platform Ground Dashboard
 * DataSource Abstract Interface
 */

export class DataSource {
  /**
   * Retrieves full initial snapshot of dashboard data.
   * @returns {Promise<Object>} { incidents, vehicleState, mapData, connectionState }
   */
  async getSnapshot() {
    throw new Error('Not implemented');
  }

  /**
   * Subscribes to telemetry, incident, and state push events.
   * @param {Function} callback - (event) => void
   * @returns {Function} Unsubscribe function
   */
  subscribe(callback) {
    throw new Error('Not implemented');
  }

  /**
   * Acknowledges a warning incident.
   * @param {string} incidentId
   * @param {string} operatorId
   * @returns {Promise<Object>}
   */
  async acknowledgeWarning(incidentId, operatorId) {
    throw new Error('Not implemented');
  }

  /**
   * Records decision on an approval-required non-critical recommendation.
   * @param {string} incidentId
   * @param {'APPROVED'|'REJECTED'} decision
   * @param {string} operatorId
   * @returns {Promise<Object>}
   */
  async decideRecommendation(incidentId, decision, operatorId) {
    throw new Error('Not implemented');
  }
}
