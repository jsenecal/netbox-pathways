/**
 * Shared helpers and constants extracted from pathways-map.ts: colors,
 * marker icons, the common map control button, and small utilities.
 *
 * These are used by pathways-map, map-core, sidebar, popover, the geometry
 * edit widget, and tests.
 */

// ---------------------------------------------------------------------------
// Color & Icon Maps
// ---------------------------------------------------------------------------

export const STRUCTURE_COLORS: Record<string, string> = {
    'pole': '#2e7d32', 'manhole': '#1565c0', 'handhole': '#00838f',
    'cabinet': '#e65100', 'vault': '#6a1b9a', 'pedestal': '#f9a825',
    'building_entrance': '#c62828',
    'tower': '#b71c1c', 'roof': '#616161', 'equipment_room': '#00796b',
    'telecom_closet': '#283593', 'riser_room': '#ad1457',
};

export const STRUCTURE_SHAPES: Record<string, string> = {
    'pole':               '<circle cx="10" cy="10" r="7" fill="none" stroke-width="2.5"/><circle cx="10" cy="10" r="2.5"/>',
    'manhole':            '<circle cx="10" cy="10" r="8"/>',
    'handhole':           '<circle cx="10" cy="10" r="7" fill="none" stroke-width="2.5"/>',
    'cabinet':            '<rect x="2" y="2" width="16" height="16" rx="4"/>',
    'vault':              '<rect x="2" y="2" width="16" height="16" rx="2"/>',
    'pedestal':           '<rect x="3" y="3" width="14" height="14" rx="2" fill="none" stroke-width="2.5"/>',
    'building_entrance':  '<rect x="3" y="3" width="14" height="14" rx="2" fill="none" stroke-width="2.5"/><circle cx="10" cy="10" r="2.5"/>',
    'tower':              '<circle cx="10" cy="10" r="7" fill="none" stroke-width="2.5"/><line x1="10" y1="2" x2="10" y2="18" stroke-width="1.5"/><line x1="2" y1="10" x2="18" y2="10" stroke-width="1.5"/>',
    'roof':               '<polygon points="10,2 18,17 2,17"/>',
    'equipment_room':     '<rect x="3" y="3" width="14" height="14" rx="4" fill="none" stroke-width="2.5"/>',
    'telecom_closet':     '<rect x="3" y="3" width="10" height="10" rx="1" transform="rotate(45 10 10)"/>',
    'riser_room':         '<rect x="3.5" y="3.5" width="9" height="9" rx="1" fill="none" stroke-width="2.5" transform="rotate(45 10 10)"/>',
};

export const PATHWAY_COLORS: Record<string, string> = {
    'conduit': '#f57c00', 'conduit_bank': '#ad1457', 'aerial': '#1565c0',
    'direct_buried': '#616161', 'innerduct': '#e65100',
    'tray': '#2e7d32', 'raceway': '#00838f', 'submarine': '#1a237e',
};

export const PATHWAY_DASH: Record<string, string> = {
    'conduit': '5,5', 'conduit_bank': '', 'aerial': '10,5',
    'direct_buried': '2,4', 'innerduct': '8,3',
    'tray': '', 'raceway': '12,4', 'submarine': '6,2,2,2',
};

export interface PathwayStyleDef {
    color: string;
    weight: number;
    opacity: number;
    dashArray: string;
}

/** Return the polyline style for a given pathway_type key. */
export function pathwayStyle(pathwayType: string): PathwayStyleDef {
    const color = PATHWAY_COLORS[pathwayType] || '#888';
    const dash = PATHWAY_DASH[pathwayType] || '';
    const isBanks = pathwayType === 'conduit_bank';
    return {
        color,
        weight: isBanks ? 5 : 3,
        opacity: isBanks ? 0.8 : 0.7,
        dashArray: dash,
    };
}

// ---------------------------------------------------------------------------
// Marker helpers
// ---------------------------------------------------------------------------

export function structureIcon(type: string, size = 20): L.DivIcon {
    const color = STRUCTURE_COLORS[type] || '#616161';
    const shape = STRUCTURE_SHAPES[type] || '<circle cx="10" cy="10" r="8"/>';
    const isOutline = shape.includes('fill="none"');
    const half = size / 2;
    return L.divIcon({
        className: 'pw-marker',
        html: '<svg class="pw-marker-svg" viewBox="0 0 20 20" width="' + size +
              '" height="' + size + '" stroke="' + (isOutline ? color : 'white') +
              '" fill="' + color + '">' + shape + '</svg>',
        iconSize: [size, size] as [number, number],
        iconAnchor: [half, half] as [number, number],
        popupAnchor: [0, -(half + 2)] as [number, number],
    });
}

export function clusterIcon(count: number): L.DivIcon {
    let cls: string;
    let size: number;
    if (count < 10) {
        cls = 'pw-cluster-small'; size = 34;
    } else if (count < 100) {
        cls = 'pw-cluster-medium'; size = 40;
    } else {
        cls = 'pw-cluster-large'; size = 46;
    }
    return L.divIcon({
        className: 'pw-server-cluster',
        html: '<div class="pw-cluster-ring ' + cls + '" style="width:' + size +
              'px;height:' + size + 'px"><div class="pw-cluster-inner"><span>' +
              count + '</span></div></div>',
        iconSize: [size, size] as [number, number],
        iconAnchor: [size / 2, size / 2] as [number, number],
    });
}

// ---------------------------------------------------------------------------
// Control helpers
// ---------------------------------------------------------------------------

export interface IconButtonControlOptions {
    /** Material Design Icons class for the glyph, e.g. 'mdi-fullscreen'. */
    icon: string;
    title: string;
    onClick: () => void;
    /** Leaflet corner to dock in. Defaults to 'topleft'. */
    position?: L.ControlPosition;
    /** Extra classes for the bar, on top of the shared leaflet-bar styling. */
    className?: string;
    /**
     * Called once with the finished container. For controls that must show,
     * hide or observe their own button after it exists.
     */
    onReady?: (container: HTMLElement) => void;
}

/**
 * A single-button `leaflet-bar` control styled like Leaflet's own zoom
 * buttons.
 *
 * Every icon button on our maps -- locate, kiosk, sidebar toggle, and the
 * widget's maximize toggle -- is this same bar with a different glyph and
 * click handler, so the markup lives here and callers bring only behavior.
 */
export function createIconButtonControl(opts: IconButtonControlOptions): L.Control {
    const IconButtonControl = L.Control.extend({
        options: { position: opts.position || 'topleft' },
        onAdd: function (): HTMLElement {
            const classes = 'leaflet-control-zoom leaflet-bar' +
                            (opts.className ? ' ' + opts.className : '');
            const container = L.DomUtil.create('div', classes);
            const link = L.DomUtil.create('a', '', container) as HTMLAnchorElement;
            link.href = '#';
            link.title = opts.title;
            L.DomUtil.create('i', 'mdi ' + opts.icon, link);
            link.style.display = 'flex';
            link.style.alignItems = 'center';
            link.style.justifyContent = 'center';
            link.style.fontSize = '18px';

            L.DomEvent.disableClickPropagation(container);
            L.DomEvent.on(link, 'click', function (e: Event) {
                L.DomEvent.preventDefault(e);
                opts.onClick();
            });

            if (opts.onReady) opts.onReady(container);
            return container;
        },
    });
    return new IconButtonControl();
}

/**
 * Stop a Bootstrap modal from shifting the page sideways as it opens.
 *
 * Bootstrap takes the scrollbar away (`overflow: hidden` on body) and adds an
 * equal `padding-right` to replace the width it assumes it just reclaimed.
 * NetBox reserves that width permanently instead, with `scrollbar-gutter:
 * stable` on :root above 992px, so hiding the scrollbar reclaims nothing and
 * the padding is pure surplus -- the content jumps left on open and back on
 * close.
 *
 * Releasing the gutter while the modal is up makes Bootstrap's assumption
 * true rather than overriding its arithmetic: the width it reclaims is the
 * width it pays back. That also degrades to a no-op if NetBox ever drops the
 * gutter (their code carries a TODO to, once Tabler #2271 ships), where
 * fighting the padding with !important would start causing the very shift it
 * was added to prevent.
 *
 * `show`/`hidden` rather than `shown`/`hide`: Bootstrap adjusts the scrollbar
 * after firing `show` and restores it before firing `hidden`, so this brackets
 * its work from outside.
 */
export function bindModalScrollbarGutter(modal: HTMLElement): void {
    const root = document.documentElement;
    modal.addEventListener('show.bs.modal', function () {
        root.style.scrollbarGutter = 'auto';
    });
    modal.addEventListener('hidden.bs.modal', function () {
        root.style.scrollbarGutter = '';
    });
}

// ---------------------------------------------------------------------------
// Utility helpers
// ---------------------------------------------------------------------------

/**
 * Keep a map drawn to the size of its container.
 *
 * Leaflet sizes its panes once, from whatever the container measured at
 * init. That is often not the final size: a detail-page column is still
 * settling, and a form swapped into a modal is measured while the modal is
 * hidden, as an empty box. Re-measure whenever the box actually changes,
 * which also covers window resizes.
 */
export function keepMapSized(map: L.Map, container: HTMLElement): void {
    if (typeof ResizeObserver === 'undefined') return;
    new ResizeObserver(() => {
        map.invalidateSize({ animate: false });
    }).observe(container);
}

/**
 * Representative point for any layer type.
 *
 * Markers answer getLatLng(); paths (polylines, and the polygon a Structure
 * with a footprint geometry becomes) only have bounds.
 */
export function layerCenter(layer: L.Layer): L.LatLng {
    const marker = layer as L.Marker;
    if (typeof marker.getLatLng === 'function') return marker.getLatLng();
    return (layer as L.Polyline).getBounds().getCenter();
}

interface DimmablePath extends L.Path {
    _preDimStyle?: { opacity?: number; fillOpacity?: number };
}

/**
 * Fade `layer` to `opacity`, or restore it when `opacity` is null.
 *
 * Markers fade via setOpacity; paths -- polylines and the polygon a Structure
 * with a footprint geometry becomes -- fade via setStyle, remembering the
 * values they carried before the first dim.
 */
export function setLayerDimmed(layer: L.Layer, opacity: number | null): void {
    const marker = layer as L.Marker;
    if (typeof marker.setOpacity === 'function') {
        marker.setOpacity(opacity == null ? 1 : opacity);
        return;
    }
    const path = layer as DimmablePath;
    if (typeof path.setStyle !== 'function') return;

    if (opacity == null) {
        const orig = path._preDimStyle;
        delete path._preDimStyle;
        path.setStyle({
            opacity: orig && orig.opacity != null ? orig.opacity : 1,
            fillOpacity: orig && orig.fillOpacity != null ? orig.fillOpacity : 0.2,
        });
        return;
    }
    if (!path._preDimStyle) {
        const opts = (path.options || {}) as L.PathOptions;
        path._preDimStyle = { opacity: opts.opacity, fillOpacity: opts.fillOpacity };
    }
    path.setStyle({ opacity: opacity, fillOpacity: opacity });
}

export function esc(text: string): string {
    const el = document.createElement('span');
    el.textContent = text;
    return el.innerHTML;
}

export function titleCase(str: string): string {
    return (str || '').replace(/_/g, ' ').replace(/\b\w/g, function (c: string) { return c.toUpperCase(); });
}

/**
 * Web UI URL of the object a NetBox REST URL points at.
 *
 * NetBox serves every REST endpoint at its UI path under an `api/` segment,
 * so dropping the first `api` segment of the path yields the UI page. Core
 * brief serializers expose only the REST `url`; this is how a related object
 * gets a link a person can follow. Works for absolute and relative URLs and
 * under a BASE_PATH prefix; a URL with no `api` path segment is returned
 * unchanged.
 */
export function uiUrlFromApiUrl(url: string): string {
    const origin = /^(?:[a-z][a-z0-9+.-]*:)?\/\/[^/?#]*/i.exec(url);
    const prefix = origin ? origin[0] : '';
    const rest = url.slice(prefix.length);
    const pathEnd = rest.search(/[?#]/);
    const path = pathEnd === -1 ? rest : rest.slice(0, pathEnd);
    return prefix + path.replace('/api/', '/') + rest.slice(path.length);
}

/**
 * Base URL of the plugin's GeoJSON API. Read lazily: on form pages
 * PATHWAYS_CONFIG is injected after the widget bundles load.
 */
export function geoApiBase(): string {
    return window.PATHWAYS_CONFIG?.apiBase || '/api/plugins/pathways/geo/';
}

/** Parse a `<script type="application/json">` element by id; null when absent or invalid. */
export function readJsonScript<T>(id: string): T | null {
    const el = document.getElementById(id);
    if (!el) return null;
    try {
        return JSON.parse(el.textContent || '') as T;
    } catch {
        return null;
    }
}

export function getCookie(name: string): string | null {
    const value = '; ' + document.cookie;
    const parts = value.split('; ' + name + '=');
    if (parts.length === 2) return parts.pop()!.split(';').shift() || null;
    return null;
}

export function bboxParam(map: L.Map): string {
    const b = map.getBounds();
    return b.getWest() + ',' + b.getSouth() + ',' + b.getEast() + ',' + b.getNorth();
}

export function debounce(fn: () => void, delay: number): () => void {
    let timer: ReturnType<typeof setTimeout>;
    return function () {
        clearTimeout(timer);
        timer = setTimeout(fn, delay);
    };
}

function ringCentroid(ring: GeoJSON.Position[] | undefined): GeoJSON.Position | null {
    if (!ring || ring.length < 4) return null;
    // Work relative to the first vertex: a footprint spans far less than its
    // coordinates, so the shoelace terms of absolute lon/lat nearly cancel and
    // rounding error moves the result by tens of metres.
    const [ox, oy] = ring[0];
    let area = 0, cx = 0, cy = 0;
    for (let i = 0; i < ring.length - 1; i++) {
        const x0 = ring[i][0] - ox, y0 = ring[i][1] - oy;
        const x1 = ring[i + 1][0] - ox, y1 = ring[i + 1][1] - oy;
        const cross = x0 * y1 - x1 * y0;
        area += cross;
        cx += (x0 + x1) * cross;
        cy += (y0 + y1) * cross;
    }
    if (area === 0) {
        // Degenerate ring (zero area): fall back to the vertex average.
        const n = ring.length - 1;
        let sx = 0, sy = 0;
        for (let i = 0; i < n; i++) { sx += ring[i][0]; sy += ring[i][1]; }
        return [sx / n, sy / n];
    }
    return [ox + cx / (3 * area), oy + cy / (3 * area)];
}

/**
 * Map anchor for a feature geometry: the point itself, or the centroid of a
 * polygon footprint. Shared by every map view that must place a single
 * marker for a feature that may carry an area geometry -- the reference
 * layer's read-only structure markers and the main data layer's collapsed
 * footprints alike. Null means "cannot anchor, skip".
 */
export function featureAnchor(geometry: GeoJSON.Geometry): GeoJSON.Position | null {
    if (geometry.type === 'Point') return (geometry as GeoJSON.Point).coordinates;
    if (geometry.type === 'Polygon') {
        return ringCentroid((geometry as GeoJSON.Polygon).coordinates[0]);
    }
    if (geometry.type === 'MultiPolygon') {
        const first = (geometry as GeoJSON.MultiPolygon).coordinates[0];
        return first ? ringCentroid(first[0]) : null;
    }
    return null;
}

export function haversine(lat1: number, lon1: number, lat2: number, lon2: number): number {
    const R = 6371000;
    const p1 = lat1 * Math.PI / 180;
    const p2 = lat2 * Math.PI / 180;
    const dp = (lat2 - lat1) * Math.PI / 180;
    const dl = (lon2 - lon1) * Math.PI / 180;
    const a = Math.sin(dp / 2) * Math.sin(dp / 2) +
              Math.cos(p1) * Math.cos(p2) * Math.sin(dl / 2) * Math.sin(dl / 2);
    return R * 2 * Math.atan2(Math.sqrt(a), Math.sqrt(1 - a));
}
