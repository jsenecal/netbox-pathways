/**
 * Tests for the reference-layer module (read-only nearby structures in the
 * map edit widget, issue #83).
 *
 * Strategy: stub Leaflet globals (L.marker, L.divIcon, L.layerGroup) and
 * globalThis.fetch, then test the toggle preference, URL construction,
 * rendering rules (clusters skipped, endpoint-coincident points skipped,
 * non-interactive markers, high-zoom labels), the refresh gating and the
 * re-read of the exclusions when the widget's endpoints change.
 */

import { describe, it, expect, beforeEach, vi } from 'vitest';
import { MIN_REF_ZOOM, isRefEnabled, setRefEnabled } from './ref-prefs';
import {
    LABEL_ZOOM,
    buildRefUrl,
    extractExcludePoints,
    readExclusions,
    renderReferenceStructures,
    refreshReferenceLayer,
    addToggleControl,
    wireReferenceLayer,
} from './reference-layer';

// ---------------------------------------------------------------------------
// Leaflet stubs
// ---------------------------------------------------------------------------

function createMockMarker() {
    return {
        _type: 'marker',
        bindTooltip: vi.fn(function (this: unknown) { return this; }),
    };
}

function createMockLayerGroup() {
    const layers: any[] = [];
    return {
        addLayer: vi.fn((l: any) => layers.push(l)),
        clearLayers: vi.fn(() => { layers.length = 0; }),
        _layers: layers,
    };
}

(globalThis as any).L = {
    marker: vi.fn((_latlng: any, _opts: any) => createMockMarker()),
    divIcon: vi.fn((opts: any) => ({ _type: 'divIcon', opts })),
    latLng: vi.fn((lat: number, lng: number) => ({ lat, lng })),
    layerGroup: vi.fn(() => {
        const group: any = createMockLayerGroup();
        group.addTo = () => group;
        return group;
    }),
    Control: {
        extend: (proto: any) =>
            class {
                options = proto.options;
                onAdd = proto.onAdd;
                _container: HTMLElement | undefined;
                addTo(map: any) {
                    this._container = this.onAdd(map);
                    return this;
                }
                getContainer() {
                    return this._container;
                }
            },
    },
    DomUtil: {
        create: (tag: string, className?: string, parent?: HTMLElement) => {
            const el = document.createElement(tag);
            if (className) el.className = className;
            if (parent) parent.appendChild(el);
            return el;
        },
    },
    DomEvent: {
        on: (el: HTMLElement, type: string, fn: EventListener) => el.addEventListener(type, fn),
        preventDefault: (e: Event) => e.preventDefault(),
        disableClickPropagation: vi.fn(),
    },
};

function createMockMap(zoom: number) {
    return {
        getZoom: vi.fn(() => zoom),
        getBounds: vi.fn(() => ({
            getWest: () => -73.6,
            getSouth: () => 45.4,
            getEast: () => -73.5,
            getNorth: () => 45.5,
        })),
    } as unknown as L.Map;
}

function featureCollection(features: GeoJSON.Feature[]): GeoJSON.FeatureCollection {
    return { type: 'FeatureCollection', features };
}

function pointFeature(
    lng: number, lat: number, props: Record<string, unknown> = {}, id?: number,
): GeoJSON.Feature {
    const feature: GeoJSON.Feature = {
        type: 'Feature',
        geometry: { type: 'Point', coordinates: [lng, lat] },
        properties: props,
    };
    if (id !== undefined) feature.id = id;
    return feature;
}

beforeEach(() => {
    localStorage.clear();
    vi.clearAllMocks();
});

// ---------------------------------------------------------------------------
// Toggle preference
// ---------------------------------------------------------------------------

describe('reference layer preference', () => {
    it('defaults to enabled', () => {
        expect(isRefEnabled()).toBe(true);
    });

    it('persists a disable across reads', () => {
        setRefEnabled(false);
        expect(isRefEnabled()).toBe(false);
        setRefEnabled(true);
        expect(isRefEnabled()).toBe(true);
    });
});

// ---------------------------------------------------------------------------
// URL construction
// ---------------------------------------------------------------------------

describe('buildRefUrl', () => {
    it('targets the structures endpoint with bbox and zoom', () => {
        const url = buildRefUrl('/api/plugins/pathways/geo/', '-73.6,45.4,-73.5,45.5', 15);
        expect(url).toBe(
            '/api/plugins/pathways/geo/structures/?format=json&bbox=-73.6,45.4,-73.5,45.5&zoom=15',
        );
    });
});

// ---------------------------------------------------------------------------
// Endpoint exclusion extraction
// ---------------------------------------------------------------------------

describe('extractExcludePoints', () => {
    it('collects Point endpoint coordinates and ignores polygons', () => {
        const pts = extractExcludePoints({
            start: { type: 'Point', coordinates: [-73.55, 45.45] },
            end: {
                type: 'Polygon',
                coordinates: [[[0, 0], [0, 1], [1, 1], [0, 0]]],
            },
        });
        expect(pts).toEqual([[-73.55, 45.45]]);
    });

    it('returns empty for missing data', () => {
        expect(extractExcludePoints(null)).toEqual([]);
        expect(extractExcludePoints({})).toEqual([]);
    });
});

// ---------------------------------------------------------------------------
// Rendering
// ---------------------------------------------------------------------------

describe('renderReferenceStructures', () => {
    it('renders point features as non-interactive markers', () => {
        const group = createMockLayerGroup();
        const data = featureCollection([
            pointFeature(-73.55, 45.45, { name: 'MH-1', structure_type: 'manhole' }),
            pointFeature(-73.56, 45.46, { name: 'P-2', structure_type: 'pole' }),
        ]);
        const count = renderReferenceStructures(group as unknown as L.LayerGroup, data, { zoom: 15 });
        expect(count).toBe(2);
        expect(group.addLayer).toHaveBeenCalledTimes(2);
        const opts = (L.marker as ReturnType<typeof vi.fn>).mock.calls[0][1];
        expect(opts.interactive).toBe(false);
        expect(opts.keyboard).toBe(false);
        expect(opts.icon).toBeTruthy();
    });

    it('keeps the draw tools from snapping vertices to the markers', () => {
        const group = createMockLayerGroup();
        renderReferenceStructures(
            group as unknown as L.LayerGroup, featureCollection([pointFeature(-73.55, 45.45)]), { zoom: 15 },
        );
        expect((L.marker as ReturnType<typeof vi.fn>).mock.calls[0][1].snapIgnore).toBe(true);
    });

    it('clears previous markers before rendering', () => {
        const group = createMockLayerGroup();
        renderReferenceStructures(group as unknown as L.LayerGroup, featureCollection([]), { zoom: 15 });
        expect(group.clearLayers).toHaveBeenCalled();
    });

    it('skips server cluster features', () => {
        const group = createMockLayerGroup();
        const data = featureCollection([
            pointFeature(-73.55, 45.45, { cluster: true, point_count: 12 }),
            pointFeature(-73.56, 45.46, { name: 'P-2' }),
        ]);
        const count = renderReferenceStructures(group as unknown as L.LayerGroup, data, { zoom: 15 });
        expect(count).toBe(1);
    });

    it('skips structures coincident with locked endpoint markers', () => {
        const group = createMockLayerGroup();
        const data = featureCollection([
            pointFeature(-73.55, 45.45, { name: 'Start structure' }),
            pointFeature(-73.56, 45.46, { name: 'Mid pole' }),
        ]);
        const count = renderReferenceStructures(group as unknown as L.LayerGroup, data, {
            zoom: 15,
            exclude: { points: [[-73.55000000004, 45.44999999996]] },  // within epsilon
        });
        expect(count).toBe(1);
    });

    it('skips the structure being edited, wherever its marker has been dragged', () => {
        const group = createMockLayerGroup();
        const data = featureCollection([
            pointFeature(-73.55, 45.45, { name: 'This structure' }, 42),
            pointFeature(-73.56, 45.46, { name: 'Neighbour' }, 43),
        ]);
        const count = renderReferenceStructures(group as unknown as L.LayerGroup, data, {
            zoom: 15,
            exclude: { ids: ['42'] },
        });
        expect(count).toBe(1);
        expect(group._layers).toHaveLength(1);
    });

    it('matches the excluded id in properties when the feature has no top-level id', () => {
        const group = createMockLayerGroup();
        const data = featureCollection([pointFeature(-73.55, 45.45, { name: 'This', id: 42 })]);
        const count = renderReferenceStructures(group as unknown as L.LayerGroup, data, {
            zoom: 15,
            exclude: { ids: ['42'] },
        });
        expect(count).toBe(0);
    });
});

// ---------------------------------------------------------------------------
// Anchor point for non-Point geometry (issue #90) -- featureAnchor itself is
// tested in map-utils.test.ts; this covers rendering it into a marker.
// ---------------------------------------------------------------------------

describe('renderReferenceStructures polygon footprints', () => {
    it('draws a marker at the polygon centroid instead of skipping it', () => {
        const group = createMockLayerGroup();
        const data: GeoJSON.FeatureCollection = {
            type: 'FeatureCollection',
            features: [{
                type: 'Feature',
                id: 9,
                geometry: {
                    type: 'Polygon',
                    coordinates: [[[0, 0], [4, 0], [4, 4], [0, 4], [0, 0]]],
                },
                properties: { name: 'Vault', structure_type: 'vault' },
            }],
        };
        const count = renderReferenceStructures(group as unknown as L.LayerGroup, data, { zoom: 15 });
        expect(count).toBe(1);
        const coords = (L.marker as ReturnType<typeof vi.fn>).mock.calls[0][0];
        expect(coords).toEqual([2, 2]);
    });
});

// ---------------------------------------------------------------------------
// Exclusions read off the widget container
// ---------------------------------------------------------------------------

describe('readExclusions', () => {
    function container(dataset: Record<string, string>): HTMLElement {
        const el = document.createElement('div');
        for (const [key, value] of Object.entries(dataset)) el.dataset[key] = value;
        return el;
    }

    it('reads the edited object id and the locked endpoint points', () => {
        document.body.innerHTML =
            '<script type="application/json" id="id_geometry-endpoints">' +
            '{"start": {"type": "Point", "coordinates": [-73.55, 45.45]}}</script>';
        const excl = readExclusions(container({ fieldId: 'id_geometry', refExcludeId: '42' }));
        expect(excl.ids).toEqual(['42']);
        expect(excl.points).toEqual([[-73.55, 45.45]]);
    });

    it('yields nothing to exclude on an add form', () => {
        document.body.innerHTML = '';
        const excl = readExclusions(container({ fieldId: 'id_geometry' }));
        expect(excl.ids).toEqual([]);
        expect(excl.points).toEqual([]);
    });

    it('adds permanent name labels only at high zoom', () => {
        const group = createMockLayerGroup();
        const data = featureCollection([pointFeature(-73.55, 45.45, { name: 'P-1' })]);

        renderReferenceStructures(group as unknown as L.LayerGroup, data, { zoom: LABEL_ZOOM - 1 });
        expect(group._layers[0].bindTooltip).not.toHaveBeenCalled();

        renderReferenceStructures(group as unknown as L.LayerGroup, data, { zoom: LABEL_ZOOM });
        const marker = group._layers[0];
        expect(marker.bindTooltip).toHaveBeenCalledTimes(1);
        const [content, tooltipOpts] = marker.bindTooltip.mock.calls[0];
        expect(content).toBe('P-1');
        expect(tooltipOpts.permanent).toBe(true);
        expect(tooltipOpts.direction).toBe('right');
        expect(tooltipOpts.className).toContain('pw-ref-label');
    });
});

// ---------------------------------------------------------------------------
// Refresh gating
// ---------------------------------------------------------------------------

describe('refreshReferenceLayer', () => {
    function mockFetch(features: GeoJSON.Feature[]) {
        const fn = vi.fn(async () => ({
            ok: true,
            json: async () => featureCollection(features),
        }));
        (globalThis as any).fetch = fn;
        return fn;
    }

    it('fetches the viewport and renders when enabled at data zoom', async () => {
        const fetchFn = mockFetch([pointFeature(-73.55, 45.45, { name: 'P-1' })]);
        const group = createMockLayerGroup();
        await refreshReferenceLayer(createMockMap(15), group as unknown as L.LayerGroup, {});
        expect(fetchFn).toHaveBeenCalledTimes(1);
        const url = fetchFn.mock.calls[0][0] as string;
        expect(url).toContain('structures/?format=json&bbox=-73.6,45.4,-73.5,45.5&zoom=15');
        expect(group.addLayer).toHaveBeenCalledTimes(1);
    });

    it('does not fetch below the minimum zoom and clears the layer', async () => {
        const fetchFn = mockFetch([]);
        const group = createMockLayerGroup();
        await refreshReferenceLayer(createMockMap(MIN_REF_ZOOM - 1), group as unknown as L.LayerGroup, {});
        expect(fetchFn).not.toHaveBeenCalled();
        expect(group.clearLayers).toHaveBeenCalled();
    });

    it('does not fetch when the layer is disabled and clears it', async () => {
        setRefEnabled(false);
        const fetchFn = mockFetch([]);
        const group = createMockLayerGroup();
        await refreshReferenceLayer(createMockMap(15), group as unknown as L.LayerGroup, {});
        expect(fetchFn).not.toHaveBeenCalled();
        expect(group.clearLayers).toHaveBeenCalled();
    });

    it('swallows fetch errors and leaves the layer as-is', async () => {
        (globalThis as any).fetch = vi.fn(async () => { throw new Error('network'); });
        const group = createMockLayerGroup();
        await expect(
            refreshReferenceLayer(createMockMap(15), group as unknown as L.LayerGroup, {}),
        ).resolves.toBeUndefined();
    });
});

// ---------------------------------------------------------------------------
// Toggle control -- the layer state is sticky, so the button has to show
// which way it is latched rather than looking identical either way.
// ---------------------------------------------------------------------------

describe('addToggleControl', () => {
    function build() {
        const onToggle = vi.fn();
        const control = addToggleControl({} as L.Map, onToggle);
        const button = control.getContainer()!.querySelector('a')!;
        return { button, onToggle };
    }

    beforeEach(() => {
        window.localStorage.clear();
    });

    it('starts pressed when the layer is already on', () => {
        setRefEnabled(true);
        const { button } = build();

        expect(button.classList.contains('is-active')).toBe(true);
        expect(button.getAttribute('aria-pressed')).toBe('true');
        expect(button.title).toBe('Hide nearby structures');
    });

    it('starts unpressed when the layer is off', () => {
        setRefEnabled(false);
        const { button } = build();

        expect(button.classList.contains('is-active')).toBe(false);
        expect(button.getAttribute('aria-pressed')).toBe('false');
        expect(button.title).toBe('Show nearby structures');
    });

    it('flips its own appearance on click, not just the layer', () => {
        setRefEnabled(false);
        const { button, onToggle } = build();

        button.click();
        expect(button.classList.contains('is-active')).toBe(true);
        expect(button.getAttribute('aria-pressed')).toBe('true');
        expect(button.title).toBe('Hide nearby structures');
        expect(isRefEnabled()).toBe(true);
        expect(onToggle).toHaveBeenLastCalledWith(true);

        button.click();
        expect(button.classList.contains('is-active')).toBe(false);
        expect(button.title).toBe('Show nearby structures');
        expect(isRefEnabled()).toBe(false);
        expect(onToggle).toHaveBeenLastCalledWith(false);
    });
});

// ---------------------------------------------------------------------------
// Widget wiring
// ---------------------------------------------------------------------------

describe('wireReferenceLayer', () => {
    it('re-reads the exclusions when the widget endpoints change', async () => {
        document.body.innerHTML = '<div id="map" data-field-id="id_geometry"></div>';
        const container = document.getElementById('map') as HTMLElement;
        (globalThis as any).fetch = vi.fn(async () => ({
            ok: true,
            json: async () => featureCollection([pointFeature(-73.55, 45.45, { name: 'P-1' })]),
        }));
        const map = Object.assign(createMockMap(15), { getContainer: () => container, on: vi.fn() });

        wireReferenceLayer(map as unknown as L.Map);
        await vi.waitFor(() => expect(L.marker).toHaveBeenCalledTimes(1));

        // The pole becomes the pathway's start: its locked marker replaces
        // the reference one.
        container.insertAdjacentHTML(
            'afterend',
            '<script type="application/json" id="id_geometry-endpoints">' +
            '{"start": {"type": "Point", "coordinates": [-73.55, 45.45]}}</script>',
        );
        container.dispatchEvent(new CustomEvent('pathways:endpoints-changed'));

        const group = (L.layerGroup as ReturnType<typeof vi.fn>).mock.results[0].value;
        await vi.waitFor(() => expect(globalThis.fetch).toHaveBeenCalledTimes(2));
        await vi.waitFor(() => expect(group._layers).toHaveLength(0));
    });
});
