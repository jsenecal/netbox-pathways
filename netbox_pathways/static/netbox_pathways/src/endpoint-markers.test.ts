/**
 * Tests for the locked endpoint markers module.
 *
 * Focus: name labels on the locked start/end markers, matching the
 * reference-layer label styling (permanent, right of the marker); the
 * bounded snap of a line's ends; and the widget wiring that keeps the
 * Start/End selects and the map in step.
 */

import { describe, it, expect, beforeEach, vi } from 'vitest';
import { type Anchor, type Measure, addLockedGeometry, endFate, fitPath, wireEndpoints } from './endpoint-markers';

function createMockLayer(type: string) {
    const layer: any = { _type: type };
    layer.addTo = vi.fn(() => layer);
    layer.bindTooltip = vi.fn(() => layer);
    return layer;
}

(globalThis as any).L = {
    circleMarker: vi.fn(() => createMockLayer('circleMarker')),
    polygon: vi.fn(() => createMockLayer('polygon')),
    point: vi.fn((x: number, y: number) => ({ x, y })),
    latLng: vi.fn((lat: number, lng: number) => ({ lat, lng })),
    latLngBounds: vi.fn((points: unknown[]) => ({ points })),
};

const mockMap = {} as L.Map;

const POINT: GeoJSON.Geometry = { type: 'Point', coordinates: [-73.55, 45.45] };
const POLYGON: GeoJSON.Geometry = {
    type: 'Polygon',
    coordinates: [[[0, 0], [0, 1], [1, 1], [0, 0]]],
};

beforeEach(() => {
    vi.clearAllMocks();
    localStorage.clear();
});

describe('addLockedGeometry labels', () => {
    it('labels a point endpoint with its structure name', () => {
        addLockedGeometry(mockMap, POINT, 'MH-100');
        const layer = (L.circleMarker as ReturnType<typeof vi.fn>).mock.results[0].value;
        expect(layer.bindTooltip).toHaveBeenCalledTimes(1);
        const [content, opts] = layer.bindTooltip.mock.calls[0];
        expect(content).toBe('MH-100');
        expect(opts.permanent).toBe(true);
        expect(opts.direction).toBe('right');
        expect(opts.className).toContain('pw-ref-label');
    });

    it('labels a polygon endpoint with its structure name', () => {
        addLockedGeometry(mockMap, POLYGON, 'Vault 7');
        const layer = (L.polygon as ReturnType<typeof vi.fn>).mock.results[0].value;
        expect(layer.bindTooltip).toHaveBeenCalledTimes(1);
        expect(layer.bindTooltip.mock.calls[0][0]).toBe('Vault 7');
    });

    it('escapes HTML in structure names', () => {
        addLockedGeometry(mockMap, POINT, '<b>MH</b>');
        const layer = (L.circleMarker as ReturnType<typeof vi.fn>).mock.results[0].value;
        expect(layer.bindTooltip.mock.calls[0][0]).toBe('&lt;b&gt;MH&lt;/b&gt;');
    });

    it('adds no label when the name is missing', () => {
        addLockedGeometry(mockMap, POINT);
        const layer = (L.circleMarker as ReturnType<typeof vi.fn>).mock.results[0].value;
        expect(layer.bindTooltip).not.toHaveBeenCalled();
    });
});

// A flat stand-in for the map: one coordinate unit is 10 px and 10 m, so the
// snap cap (20 px and 25 m) is 2 units.
const measure: Measure = (from, to) => {
    const distance = Math.hypot(from[0] - to[0], from[1] - to[1]) * 10;
    return { pixels: distance, metres: distance };
};

describe('fitPath', () => {
    const POLE: Anchor = { geometry: { type: 'Point', coordinates: [10, 0] } };
    // Square building spanning lng 0..1, lat 0..1.
    const FOOTPRINT: GeoJSON.Geometry = {
        type: 'Polygon',
        coordinates: [[[0, 0], [1, 0], [1, 1], [0, 1], [0, 0]]],
    };
    const BUILDING: Anchor = { geometry: FOOTPRINT, via: 'structure' };

    it('snaps ends drawn close to their anchors and keeps interior vertices', () => {
        const fitted = fitPath([[0.5, 2], [3, 5], [0.2, 9.5]], { start: BUILDING, end: POLE }, false, measure);
        expect(fitted).toEqual([[0.5, 1], [3, 5], [0, 10]]);
    });

    it('leaves an end drawn far from its anchor where it is', () => {
        const fitted = fitPath([[0.5, 2], [3, 5], [0, 15]], { start: BUILDING, end: POLE }, false, measure);
        expect(fitted).toEqual([[0.5, 1], [3, 5], [0, 15]]);
    });

    it('lands an end drawn inside its structure footprint on the outline', () => {
        const fitted = fitPath([[0.5, 0.2], [3, 5]], { start: BUILDING }, false, measure);
        expect(fitted).toEqual([[0.5, 0], [3, 5]]);
    });

    it('leaves an indoor end, reached through a location, inside the footprint', () => {
        const room: Anchor = { geometry: FOOTPRINT, via: 'location' };
        const fitted = fitPath([[0.5, 0.2], [3, 5]], { start: room }, false, measure);
        expect(fitted).toEqual([[0.5, 0.2], [3, 5]]);
    });

    it('collapses to the two landings when straight, however far the ends were drawn', () => {
        const fitted = fitPath([[0.5, 2], [3, 5], [4, 6], [0, 15]], { start: BUILDING, end: POLE }, true, measure);
        expect(fitted).toEqual([[0.5, 1], [0, 10]]);
    });

    it('does not collapse a straight line while one end is still unknown', () => {
        const fitted = fitPath([[0.5, 2], [3, 5], [7, 7]], { start: BUILDING }, true, measure);
        expect(fitted).toEqual([[0.5, 1], [3, 5], [7, 7]]);
    });
});

describe('endFate', () => {
    const POLE: Anchor = { geometry: { type: 'Point', coordinates: [10, 0] }, via: 'structure' };

    it('holds an end beyond the cap so the user is told instead of the line being dragged', () => {
        expect(endFate(POLE, [0, 10.5], measure)).toBe('move');
        expect(endFate(POLE, [0, 15], measure)).toBe('hold');
    });
});

// ---------------------------------------------------------------------------
// Widget wiring: the selects and the map kept in step
// ---------------------------------------------------------------------------

describe('wireEndpoints', () => {
    // The fake map is flat: one coordinate unit is 1000 px and 1000 m, so the
    // snap cap (20 px and 25 m) is 0.02 units.
    const SCALE = 1000;
    const flat = (a: any, b: any) => Math.hypot(a.lat - b.lat, a.lng - b.lng) * SCALE;

    interface SetUp {
        selected?: Record<string, string>;
        injected?: object;
        line?: [number, number][];
        /** Form prefix, as in NetBox's quick-add modal. */
        prefix?: string;
        zoom?: number;
    }

    function setUp(opts: SetUp = {}) {
        const prefix = opts.prefix || '';
        const select = (name: string) =>
            `<select id="id_${name}"><option value=""></option><option value="5">P-5</option></select>`;
        const names = ['start_structure', 'end_structure', 'start_location', 'end_location', 'parent'];
        document.body.innerHTML =
            names.map((name) => select(prefix + name)).join('') +
            // Under a prefix, the page's own (bare) fields are still there.
            (prefix ? names.map(select).join('') : '') +
            `<div id="map" data-field-id="id_${prefix}geometry"></div><input id="id_${prefix}geometry">` +
            (opts.injected
                ? `<script type="application/json" id="id_${prefix}geometry-endpoints">${JSON.stringify(opts.injected)}</script>`
                : '');
        for (const [name, value] of Object.entries(opts.selected || {})) field(name).value = value;

        const container = document.getElementById('map') as HTMLElement;
        const handlers: Record<string, () => void> = {};
        const map = {
            getContainer: () => container,
            on: (event: string, fn: () => void) => { handlers[event] = fn; },
            getZoom: () => opts.zoom ?? 18,
            removeLayer: vi.fn(),
            latLngToContainerPoint: (ll: any) => ({ distanceTo: (other: any) => flat(ll, other.ll), ll }),
            distance: flat,
            getBounds: () => ({ contains: () => false }),
            fitBounds: vi.fn(),
        };
        const polyline = {
            latlngs: (opts.line || []).map(([lat, lng]) => ({ lat, lng })),
            getLatLngs() { return this.latlngs; },
            setLatLngs(latlngs: any[]) { this.latlngs = latlngs; },
            toGeoJSON() {
                return { geometry: { type: 'LineString', coordinates: this.latlngs.map((ll: any) => [ll.lng, ll.lat]) } };
            },
            on: vi.fn(),
        };
        const drawnItems = {
            getLayers: () => (polyline.latlngs.length ? [polyline] : []),
            eachLayer: (fn: (layer: unknown) => void) => { if (polyline.latlngs.length) fn(polyline); },
            on: vi.fn(),
        };
        const showInfo = vi.fn();
        wireEndpoints({ map, drawnItems, geomType: 'Line String', showInfo } as any);
        return {
            container,
            map,
            showInfo,
            /** Finish drawing `line` on the map. */
            draw(line: [number, number][]) {
                polyline.latlngs = line.map(([lat, lng]) => ({ lat, lng }));
                handlers['pm:create']();
            },
            ends: () => [polyline.latlngs[0], polyline.latlngs[polyline.latlngs.length - 1]]
                .map((ll) => [ll.lat, ll.lng]),
        };
    }

    const field = (name: string) => document.getElementById('id_' + name) as HTMLSelectElement;
    const published = () => JSON.parse(document.getElementById('id_geometry-endpoints')?.textContent || '{}');

    function anchor(id: number, lng: number, lat: number) {
        const name = 'P-' + id;
        return {
            anchor: {
                kind: 'structure', via: 'structure', name, structure: { id, name },
                geometry: { type: 'Point', coordinates: [lng, lat] },
            },
            ambiguous: false,
        };
    }
    const NOTHING = { anchor: null, ambiguous: false };
    const nearRequests = (fetchFn: ReturnType<typeof vi.fn>) =>
        fetchFn.mock.calls.filter(([url]) => url.includes('near=')).length;
    const choose = (name: string, value: string) => {
        field(name).value = value;
        field(name).dispatchEvent(new Event('change'));
    };

    /** Answer anchor requests by the first matching URL fragment; nothing otherwise. */
    function serve(answers: Record<string, object>) {
        const fn = vi.fn(async (url: string) => ({
            ok: true,
            json: async () => Object.entries(answers).find(([fragment]) => url.includes(fragment))?.[1] ?? NOTHING,
        }));
        (globalThis as any).fetch = fn;
        return fn;
    }

    /** Hold every anchor request until the test answers it, in any order. */
    function serveLater() {
        const pending: { url: string; answer: (body: object) => void }[] = [];
        const fn = vi.fn((url: string) => new Promise((resolve) => {
            pending.push({ url, answer: (body) => resolve({ ok: true, json: async () => body }) });
        }));
        (globalThis as any).fetch = fn;
        return { fetchFn: fn, pending };
    }
    /** Let answered requests reach the widget. */
    const settle = () => new Promise((resolve) => setTimeout(resolve, 0));

    it('shows the structure chosen in a dropdown and tells the reference layer', async () => {
        const fetchFn = serve({ 'anchor/?structure=5': anchor(5, 2, 1) });
        const { container, map } = setUp();
        const changed = vi.fn();
        container.addEventListener('pathways:endpoints-changed', changed);

        choose('start_structure', '5');

        await vi.waitFor(() => expect(L.circleMarker).toHaveBeenCalledWith([1, 2], expect.anything()));
        expect(fetchFn).toHaveBeenCalledTimes(1);
        expect(published()).toMatchObject({ start_ref: 'structure:5', start_name: 'P-5' });
        expect(changed).toHaveBeenCalled();
        // No line yet: the map goes to the marker.
        expect(map.fitBounds).toHaveBeenCalled();
    });

    it('draws a saved end from the injected anchor without asking the server', () => {
        const fetchFn = serve({});
        setUp({
            selected: { end_location: '5' },
            injected: { end: { type: 'Point', coordinates: [2, 1] }, end_name: 'Vault', end_ref: 'location:5', end_via: 'location' },
        });

        expect(L.circleMarker).toHaveBeenCalledWith([1, 2], expect.anything());
        expect(fetchFn).not.toHaveBeenCalled();
    });

    it('asks for the anchor when the selects no longer name what was injected', async () => {
        const fetchFn = serve({});
        setUp({
            selected: { end_structure: '5' },
            injected: { end: { type: 'Point', coordinates: [2, 1] }, end_ref: 'location:5', end_via: 'location' },
        });

        await vi.waitFor(() => expect(fetchFn).toHaveBeenCalledTimes(1));
        expect(fetchFn.mock.calls[0][0]).toContain('anchor/?structure=5');
        expect(L.circleMarker).not.toHaveBeenCalled();
    });

    it('sets an empty side from the structure under the drawn end and snaps to it', async () => {
        const fetchFn = serve({ 'near=0.005,0.005': anchor(7, 0, 0) });
        const { draw, ends } = setUp();

        draw([[0.005, 0.005], [1, 1]]);

        await vi.waitFor(() => expect(field('start_structure').value).toBe('7'));
        expect(fetchFn.mock.calls.map(([url]) => url)).toContain(
            '/api/plugins/pathways/geo/anchor/?near=0.005,0.005&radius=11.94',
        );
        expect(ends()).toEqual([[0, 0], [1, 1]]);
        expect(JSON.parse((document.getElementById('id_geometry') as HTMLInputElement).value).coordinates[0])
            .toEqual([0, 0]);
        expect(field('end_structure').value).toBe('');
    });

    it('clears a picked side when its end is moved off every structure', async () => {
        serve({ 'near=0.005,0.005': anchor(7, 0, 0) });
        const { draw, map } = setUp();
        draw([[0.005, 0.005], [1, 1]]);
        await vi.waitFor(() => expect(field('start_structure').value).toBe('7'));

        draw([[0.5, 0.5], [1, 1]]);

        await vi.waitFor(() => expect(field('start_structure').value).toBe(''));
        expect(map.removeLayer).toHaveBeenCalled();
        expect(published().start_ref).toBeUndefined();
    });

    it('never replaces a structure chosen by hand, and says when the line misses it', async () => {
        const fetchFn = serve({ 'near=0.5,0.5': anchor(7, 0.5, 0.5) });
        const { draw, ends, showInfo } = setUp({
            selected: { end_structure: '5', start_location: '5' },
            injected: { end: { type: 'Point', coordinates: [1, 1] }, end_name: 'P-5', end_ref: 'structure:5', end_via: 'structure' },
        });

        draw([[0, 0], [0.5, 0.5]]);

        await vi.waitFor(() => expect(showInfo).toHaveBeenCalled());
        expect(showInfo.mock.calls[0][0]).toBe(
            'End is 707 m from P-5; move it onto the structure or change End structure. ' +
            'The form will not save as drawn.',
        );
        expect(ends()[1]).toEqual([0.5, 0.5]);
        expect(field('end_structure').value).toBe('5');
        // Neither side is picked: the end was set by hand, the start names a location.
        expect(fetchFn.mock.calls.some(([url]) => url.includes('near='))).toBe(false);
    });

    it('asks the user to choose when two structures share the spot', async () => {
        serve({ 'near=0.005,0.005': { anchor: null, ambiguous: true } });
        const { draw, showInfo } = setUp();

        draw([[0.005, 0.005], [1, 1]]);

        await vi.waitFor(() => expect(showInfo).toHaveBeenCalledWith(
            'Two structures are near the start; choose one in Start structure.',
        ));
        expect(field('start_structure').value).toBe('');
    });

    it('explains once why nothing is picked while the nearby structures are hidden', async () => {
        const fetchFn = serve({});
        localStorage.setItem('netbox-pathways:widget-ref-structures', '0');
        const { draw, showInfo } = setUp();

        draw([[0, 0], [1, 1]]);
        draw([[0, 0], [1, 2]]);

        await vi.waitFor(() => expect(showInfo).toHaveBeenCalledWith(
            'Turn on nearby structures to set Start/End from the map.',
        ));
        expect(showInfo).toHaveBeenCalledTimes(1);
        expect(fetchFn).not.toHaveBeenCalled();
    });

    it('announces nothing when a form loads with the endpoints the server injected', () => {
        serve({});
        const changed = vi.fn();
        document.addEventListener('pathways:endpoints-changed', changed);
        const input = () => document.getElementById('id_geometry') as HTMLInputElement;

        setUp({
            selected: { start_structure: '5', end_location: '5' },
            injected: {
                start: { type: 'Point', coordinates: [0, 0] }, start_name: 'P-5', start_ref: 'structure:5', start_via: 'structure',
                end: { type: 'Point', coordinates: [1, 1] }, end_name: 'Vault', end_ref: 'location:5', end_via: 'location',
            },
            line: [[0, 0], [0.5, 0.2], [1, 1]],
        });

        document.removeEventListener('pathways:endpoints-changed', changed);
        expect(changed).not.toHaveBeenCalled();
        // A line nobody touched is submitted as it was loaded, not re-serialized.
        expect(input().value).toBe('');
    });

    it('fills the selects of its own form when the form has a prefix', async () => {
        serve({ 'near=0.005,0.005': anchor(7, 0, 0) });
        const { draw } = setUp({ prefix: 'quickadd-' });

        draw([[0.005, 0.005], [1, 1]]);

        await vi.waitFor(() => expect(field('quickadd-start_structure').value).toBe('7'));
        expect(field('start_structure').value).toBe('');
    });

    it('drops a pick answer that arrives after the line has moved', async () => {
        const { fetchFn, pending } = serveLater();
        const { draw } = setUp();
        draw([[0.005, 0.005], [1, 1]]);
        // A parent chosen meanwhile stops further picks, so nothing supersedes
        // the requests already on their way.
        field('parent').value = '5';
        draw([[0.5, 0.5], [1, 1]]);
        expect(nearRequests(fetchFn)).toBe(2);

        pending.find(({ url }) => url.includes('near=0.005,0.005'))!.answer(anchor(7, 0, 0));
        await settle();

        expect(field('start_structure').value).toBe('');
        expect(L.circleMarker).not.toHaveBeenCalled();
    });

    it('shows the latest choice when an older anchor answer arrives last', async () => {
        const { pending } = serveLater();
        setUp();
        field('start_structure').add(new Option('P-6', '6'));
        choose('start_structure', '5');
        choose('start_structure', '6');

        pending.find(({ url }) => url.includes('structure=6'))!.answer(anchor(6, 6, 6));
        pending.find(({ url }) => url.includes('structure=5'))!.answer(anchor(5, 2, 1));
        await settle();

        expect(published()).toMatchObject({ start_ref: 'structure:6', start_name: 'P-6' });
        expect(L.circleMarker).toHaveBeenCalledTimes(1);
    });

    it('picks nothing while a parent is selected', () => {
        const fetchFn = serve({});
        const { draw, showInfo } = setUp({ selected: { parent: '5' } });

        draw([[0.005, 0.005], [1, 1]]);

        expect(fetchFn).not.toHaveBeenCalled();
        expect(showInfo).not.toHaveBeenCalled();
    });

    it('picks nothing below the zoom the nearby structures appear at, and says to zoom in', async () => {
        const fetchFn = serve({});
        const { draw, showInfo } = setUp({ zoom: 12 });

        draw([[0.005, 0.005], [1, 1]]);

        await vi.waitFor(() => expect(showInfo).toHaveBeenCalledWith('Zoom in to set Start/End from the map.'));
        expect(fetchFn).not.toHaveBeenCalled();
    });

    it('stops following the line once a picked side is changed by hand', async () => {
        const fetchFn = serve({ 'near=0.005,0.005': anchor(7, 0, 0), 'anchor/?structure=5': anchor(5, 0, 0) });
        const { draw } = setUp();
        draw([[0.005, 0.005], [1, 1]]);
        await vi.waitFor(() => expect(field('start_structure').value).toBe('7'));

        choose('start_structure', '5');
        await vi.waitFor(() => expect(published().start_ref).toBe('structure:5'));
        draw([[0.5, 0.5], [1, 1]]);
        await settle();

        expect(field('start_structure').value).toBe('5');
        // One for each empty side of the first draw; none for the side now chosen by hand.
        expect(nearRequests(fetchFn)).toBe(3);
    });

    it('moves a picked end of a straight span to the structure it is dragged onto', async () => {
        const fetchFn = serve({
            'near=0,0': anchor(7, 0, 0), 'near=1,1': anchor(8, 1, 1), 'near=2,2': anchor(9, 2, 2),
        });
        const { draw, ends } = setUp({ injected: { straight: true } });
        draw([[0, 0], [1, 1]]);
        await vi.waitFor(() => expect(field('end_structure').value).toBe('8'));

        draw([[0, 0], [2, 2]]);

        await vi.waitFor(() => expect(field('end_structure').value).toBe('9'));
        expect(field('start_structure').value).toBe('7');
        expect(ends()).toEqual([[0, 0], [2, 2]]);
        expect(nearRequests(fetchFn)).toBe(3);
    });

    it('puts a straight span back on its supports when a dragged end finds no structure to answer', async () => {
        serve({ 'near=0,0': anchor(7, 0, 0), 'near=1,1': anchor(8, 1, 1) });
        const { draw, ends } = setUp({ injected: { straight: true } });
        draw([[0, 0], [1, 1]]);
        await vi.waitFor(() => expect(field('end_structure').value).toBe('8'));
        (globalThis as any).fetch = vi.fn(async () => ({ ok: false }));

        draw([[0, 0], [2, 2]]);
        await settle();

        expect(field('end_structure').value).toBe('8');
        expect(ends()).toEqual([[0, 0], [1, 1]]);
    });
});
