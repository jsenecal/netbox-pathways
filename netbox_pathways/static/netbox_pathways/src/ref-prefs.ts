/**
 * Nearby-structures preference for the map edit widget.
 *
 * Whether the read-only reference layer is shown, and the zoom below which
 * it never is. Persists in localStorage, same pattern as occupancy-prefs.
 * Kept apart from reference-layer.ts so other widget bundles can read the
 * preference without pulling in (and re-registering) the layer itself.
 */

export const MIN_REF_ZOOM = 13;

const PREF_KEY = 'netbox-pathways:widget-ref-structures';

export function isRefEnabled(): boolean {
    try {
        return localStorage.getItem(PREF_KEY) !== '0';
    } catch {
        return true;
    }
}

export function setRefEnabled(on: boolean): void {
    try {
        localStorage.setItem(PREF_KEY, on ? '1' : '0');
    } catch { /* ignore */ }
}
