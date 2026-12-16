/**
 * UAV Defense Platform Ground Dashboard
 * Live Data Source (Production Ground Station Integration Stub)
 *
 * Targets ground node services on TCP 8000 (spec §6.3 / §14.3).
 * Gracefully reports DISCONNECTED when backend server is absent.
 */

import { DataSource } from './data_source.js';

export class LiveDataSource extends DataSource {
  // Default: same origin as the page (the backend serves this dashboard on its own port).
  constructor(endpoint = 'ws://127.0.0.1:8000/ws', apiBase = `${window.location.origin}/api/v1`) {
    super();
    this.endpoint = endpoint;
    this.apiBase = apiBase;
    this.ws = null;
    this.subscribers = new Set();
    this.isConnected = false;
    this.lastReceivedUtc = null;
  }

  async getSnapshot() {
    try {
      const resp = await fetch(`${this.apiBase}/snapshot`, { signal: AbortSignal.timeout(2000) });
      if (!resp.ok) {
        throw new Error(`HTTP ${resp.status}`);
      }
      const data = await resp.json();
      this.isConnected = true;
      this.lastReceivedUtc = new Date().toISOString();
      return {
        connectionState: 'LIVE',
        incidents: data.incidents || [],
        vehicleState: data.vehicle_state || null,
        mapData: data.map_data || null,
        systemStatus: data.system_status || null
      };
    } catch (err) {
      // Backend not yet running on TCP 8000
      this.isConnected = false;
      return {
        connectionState: 'DISCONNECTED',
        incidents: [],
        vehicleState: null,
        mapData: null,
        systemStatus: null,
        error: `Ground station backend offline at ${this.apiBase}: ${err.message}`
      };
    }
  }

  subscribe(callback) {
    this.subscribers.add(callback);
    this.initWebSocket();
    return () => {
      this.subscribers.delete(callback);
      if (this.subscribers.size === 0 && this.ws) {
        this.ws.close();
      }
    };
  }

  initWebSocket() {
    if (this.ws || typeof WebSocket === 'undefined') return;

    try {
      this.ws = new WebSocket(this.endpoint);

      this.ws.onopen = () => {
        this.isConnected = true;
        this.emit('CONNECTION_STATE', { state: 'LIVE' });
      };

      this.ws.onmessage = (event) => {
        try {
          const msg = JSON.parse(event.data);
          this.lastReceivedUtc = new Date().toISOString();
          this.emit(msg.type, msg.data);
        } catch (err) {
          console.warn('[LiveDataSource] Received unparseable WS frame:', err);
        }
      };

      this.ws.onerror = () => {
        this.isConnected = false;
        this.emit('CONNECTION_STATE', { state: 'DISCONNECTED', error: 'WebSocket connection failed' });
      };

      this.ws.onclose = () => {
        this.isConnected = false;
        this.emit('CONNECTION_STATE', { state: 'DISCONNECTED' });
        this.ws = null;
      };
    } catch (err) {
      this.isConnected = false;
      this.emit('CONNECTION_STATE', { state: 'DISCONNECTED', error: err.message });
    }
  }

  emit(type, payload) {
    this.subscribers.forEach((cb) => {
      try {
        cb({ type, payload, timestamp_utc: new Date().toISOString() });
      } catch (err) {
        console.error('Error in live data subscriber:', err);
      }
    });
  }

  async acknowledgeWarning(incidentId, operatorId) {
    const resp = await fetch(`${this.apiBase}/incidents/${incidentId}/acknowledge`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ operator_id: operatorId, timestamp_utc: new Date().toISOString() })
    });
    if (!resp.ok) {
      const errData = await resp.json().catch(() => ({}));
      throw new Error(errData.detail || `Server returned HTTP ${resp.status}`);
    }
    return await resp.json();
  }

  async decideRecommendation(incidentId, decision, operatorId) {
    const resp = await fetch(`${this.apiBase}/incidents/${incidentId}/recommendation/decision`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ operator_id: operatorId, decision, timestamp_utc: new Date().toISOString() })
    });
    if (!resp.ok) {
      const errData = await resp.json().catch(() => ({}));
      throw new Error(errData.detail || `Server returned HTTP ${resp.status}`);
    }
    return await resp.json();
  }
}
