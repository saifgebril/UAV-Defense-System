/**
 * UAV Defense Platform Ground Dashboard
 * Formatting Utilities
 *
 * Implements strict spec rules:
 * - Missing values are NEVER shown as zero (spec §10.1).
 * - Stale values show their age.
 * - Coordinates are explicitly labeled "lat, lon" (Section 5).
 * - UTC timestamps are strictly formatted.
 */

/**
 * Formats a coordinate pair into an explicit, unambiguous string.
 * @param {number|null|undefined} lat
 * @param {number|null|undefined} lon
 * @param {number} [decimals=4]
 * @returns {string}
 */
export function formatCoordinates(lat, lon, decimals = 4) {
  if (lat === null || lat === undefined || lon === null || lon === undefined) {
    return 'lat: --, lon: --';
  }
  return `lat: ${Number(lat).toFixed(decimals)}, lon: ${Number(lon).toFixed(decimals)}`;
}

/**
 * Formats an ISO UTC timestamp into standard operational format: HH:mm:ss (or YYYY-MM-DD HH:mm:ss UTC).
 * @param {string|number|Date} dateVal
 * @param {boolean} [includeDate=false]
 * @returns {string}
 */
export function formatUtcTime(dateVal, includeDate = false) {
  if (!dateVal) return '--:--:-- UTC';
  try {
    const d = new Date(dateVal);
    if (isNaN(d.getTime())) return '--:--:-- UTC';
    const hours = String(d.getUTCHours()).padStart(2, '0');
    const mins = String(d.getUTCMinutes()).padStart(2, '0');
    const secs = String(d.getUTCSeconds()).padStart(2, '0');
    const timeStr = `${hours}:${mins}:${secs}`;
    if (!includeDate) return timeStr;
    const year = d.getUTCFullYear();
    const month = String(d.getUTCMonth() + 1).padStart(2, '0');
    const day = String(d.getUTCDate()).padStart(2, '0');
    return `${year}-${month}-${day} ${timeStr} UTC`;
  } catch (err) {
    return '--:--:-- UTC';
  }
}

/**
 * Formats relative time (e.g. "just now", "45s ago", "2 min ago", "1h ago")
 * @param {string|number|Date} dateVal
 * @param {number} [nowEpoch=Date.now()]
 * @returns {string}
 */
export function formatRelativeTime(dateVal, nowEpoch = Date.now()) {
  if (!dateVal) return 'unknown';
  const time = new Date(dateVal).getTime();
  if (isNaN(time)) return 'unknown';
  const diffSec = Math.max(0, Math.floor((nowEpoch - time) / 1000));
  if (diffSec < 5) return 'just now';
  if (diffSec < 60) return `${diffSec}s ago`;
  const diffMin = Math.floor(diffSec / 60);
  if (diffMin < 60) return `${diffMin} min ago`;
  const diffHours = Math.floor(diffMin / 60);
  if (diffHours < 24) return `${diffHours}h ago`;
  const diffDays = Math.floor(diffHours / 24);
  return `${diffDays}d ago`;
}

/**
 * Formats a metric value, guaranteeing that missing values are NEVER shown as 0.
 * @param {number|null|undefined} value
 * @param {string} [unit='']
 * @param {number} [decimals=1]
 * @returns {string}
 */
export function formatMetric(value, unit = '', decimals = 1) {
  if (value === null || value === undefined || isNaN(value)) {
    return '—';
  }
  const formatted = typeof value === 'number' ? value.toFixed(decimals) : String(value);
  return unit ? `${formatted} ${unit}` : formatted;
}

/**
 * Formats data age for stale indicators.
 * @param {number|null|undefined} seconds
 * @returns {string}
 */
export function formatDataAge(seconds) {
  if (seconds === null || seconds === undefined || isNaN(seconds)) {
    return 'unknown age';
  }
  if (seconds < 1) return '< 1s';
  if (seconds < 60) return `${Math.floor(seconds)}s`;
  const m = Math.floor(seconds / 60);
  const s = Math.floor(seconds % 60);
  return `${m}m ${s}s`;
}
