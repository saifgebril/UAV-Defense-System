/**
 * UAV Defense Platform Ground Dashboard
 * Demo Data Source
 *
 * Provides realistic spec-consistent fixtures with explicit DEMO provenance.
 */

import { DataSource } from './data_source.js';
import { INITIAL_DEMO_INCIDENTS, DEMO_VEHICLE_STATE, DEMO_MAP_DATA } from './demo_fixtures.js';

export class DemoDataSource extends DataSource {
  constructor() {
    super();
    this.subscribers = new Set();
    this.simulatedTimeSec = 0;
  }

  async getSnapshot() {
    return {
      connectionState: 'DEMO',
      incidents: JSON.parse(JSON.stringify(INITIAL_DEMO_INCIDENTS)),
      vehicleState: JSON.parse(JSON.stringify(DEMO_VEHICLE_STATE)),
      mapData: JSON.parse(JSON.stringify(DEMO_MAP_DATA))
    };
  }

  subscribe(callback) {
    this.subscribers.add(callback);
    return () => this.subscribers.delete(callback);
  }

  emit(type, payload) {
    this.subscribers.forEach((cb) => {
      try {
        cb({ type, payload, timestamp_utc: new Date().toISOString() });
      } catch (err) {
        console.error('Error emitting demo event:', err);
      }
    });
  }

  async acknowledgeWarning(incidentId, operatorId) {
    return { success: true, incidentId, operatorId, timestamp_utc: new Date().toISOString() };
  }

  async decideRecommendation(incidentId, decision, operatorId) {
    return { success: true, incidentId, decision, operatorId, timestamp_utc: new Date().toISOString() };
  }
}
