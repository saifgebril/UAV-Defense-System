/**
 * UAV Defense Platform Ground Dashboard
 * HTML Sanitization and String Safety Utilities
 *
 * Prevents XSS injection when rendering dynamic data strings.
 */

/**
 * Escapes characters with special meaning in HTML.
 * @param {any} val - The input value to escape.
 * @returns {string} The HTML-safe escaped string.
 */
export function escapeHtml(val) {
  if (val === null || val === undefined) {
    return '';
  }
  const str = String(val);
  return str
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;');
}

/**
 * Safely sanitizes an attribute value.
 * @param {any} val - Attribute value.
 * @returns {string} Safe attribute string.
 */
export function escapeAttr(val) {
  return escapeHtml(val);
}
