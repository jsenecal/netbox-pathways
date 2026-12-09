/**
 * Start/End of a pathway on the map edit widget.
 *
 * Keeps the form's Start/End selects and the map in step, both ways:
 *
 * - choosing a structure, location or junction shows the geometry that end
 *   lands on as a locked marker and snaps the line to it;
 * - finishing a line whose end sits on a structure sets that structure as
 *   Start/End when the side is still empty (a pick).
 *
 * An end only moves onto its anchor when it was drawn close to it; farther
 * away it stays put and a notice says the form will not save as drawn, so a
 * line drawn to the wrong structure is never silently dragged to the
 * selected one. The anchors come from the server (geo/anchor/), which
 * resolves them by the rule a save applies; the saved pathway's own are
 * injected by PathwaysMapWidget so an edit form needs no request.
 *
 * In straight mode (aerial spans) the line is always the two landings: no
 * vertices can be added or removed, a point structure pins its end, and an
 * end on a polygon structure slides along the boundary. The server applies
 * the same rules; this only keeps the editor honest.
 */

import { type Side, decideSide, pickRadius, sideReference, withinCap } from './endpoint-pick';
import { esc, geoApiBase, readJsonScript } from './map-utils';
import { MIN_REF_ZOOM, isRefEnabled } from './ref-prefs';

/** Where one end lands, and how the form names it. */
export interface Anchor {
  geometry: GeoJSON.Geometry;
  name?: string;
  /** The field that names it: structure, location or junction. */
  via?: string;
}

export interface Anchors {
  start?: Anchor | null;
  end?: Anchor | null;
}

/** The widget payload: what PathwaysMapWidget injects and this module republishes. */
interface EndpointData {
  start?: GeoJSON.Geometry;
  end?: GeoJSON.Geometry;
  start_name?: string;
  end_name?: string;
  start_ref?: string;
  end_ref?: string;
  start_via?: string;
  end_via?: string;
  straight?: boolean;
}

/** The anchor endpoint's answer. */
interface AnchorResponse {
  anchor: {
    via: string;
    name: string;
    structure: { id: number; name: string } | null;
    geometry: GeoJSON.Geometry;
  } | null;
  ambiguous: boolean;
}

type LatLngTuple = [number, number];

/** How far apart two map positions are, on screen and on the ground. */
export type Measure = (from: LatLngTuple, to: LatLngTuple) => { pixels: number; metres: number };

interface FieldReadyDetail {
  map: L.Map;
  drawnItems: L.FeatureGroup;
  geomType: string;
  showInfo?: (msg: string) => void;
}

const SIDES: Side[] = ['start', 'end'];
const KINDS = ['structure', 'location', 'junction'] as const;
const SIDE_LABEL: Record<Side, string> = { start: 'Start', end: 'End' };

const MARKER_STYLE: L.CircleMarkerOptions = {
  radius: 8,
  color: '#ff6b35',
  fillColor: '#ff6b35',
  fillOpacity: 0.5,
  weight: 2,
  interactive: false,
};

const POLYGON_STYLE: L.PathOptions = {
  color: '#ff6b35',
  fillColor: '#ff6b35',
  fillOpacity: 0.1,
  weight: 2,
  dashArray: '6 4',
  interactive: false,
};

function addLabel(layer: L.Layer, name: string): void {
  layer.bindTooltip(esc(name), {
    permanent: true,
    direction: 'right',
    offset: L.point ? L.point(MARKER_STYLE.radius! + 2, 0) : undefined,
    className: 'pw-line-label pw-ref-label',
  });
}

/** [lat, lng] vertices of a GeoJSON polygon's outer ring. */
function outerRing(geojson: GeoJSON.Polygon): LatLngTuple[] {
  return geojson.coordinates[0].map((c) => [c[1], c[0]] as LatLngTuple);
}

/** Draw a locked marker (point) or dashed outline (polygon); returns its layer. */
export function addLockedGeometry(map: L.Map, geojson: GeoJSON.Geometry, name?: string): L.Layer | null {
  let layer: L.Layer | null = null;
  if (geojson.type === 'Point') {
    const [lng, lat] = geojson.coordinates as [number, number];
    layer = L.circleMarker([lat, lng], MARKER_STYLE).addTo(map);
  } else if (geojson.type === 'Polygon') {
    layer = L.polygon(outerRing(geojson), POLYGON_STYLE).addTo(map);
  }
  if (layer && name) addLabel(layer, name);
  return layer;
}

function nearestPointOnSegment(
  a: [number, number], b: [number, number], p: [number, number],
): [number, number] {
  const dx = b[0] - a[0], dy = b[1] - a[1];
  if (dx === 0 && dy === 0) return a;
  let t = ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / (dx * dx + dy * dy);
  t = Math.max(0, Math.min(1, t));
  return [a[0] + t * dx, a[1] + t * dy];
}

function nearestPointOnRing(
  ring: [number, number][], point: [number, number],
): [number, number] {
  let bestDist = Infinity, bestPoint: [number, number] = ring[0];
  for (let i = 0; i < ring.length - 1; i++) {
    const nearest = nearestPointOnSegment(ring[i], ring[i + 1], point);
    const dx = nearest[0] - point[0], dy = nearest[1] - point[1];
    const dist = dx * dx + dy * dy;
    if (dist < bestDist) { bestDist = dist; bestPoint = nearest; }
  }
  return bestPoint;
}

function getSnapTarget(geojson: GeoJSON.Geometry, latlng: LatLngTuple): LatLngTuple | null {
  if (geojson.type === 'Point') {
    const [lng, lat] = geojson.coordinates as [number, number];
    return [lat, lng];
  }
  if (geojson.type === 'Polygon') {
    return nearestPointOnRing(outerRing(geojson), latlng);
  }
  return null;
}

function isInsideRing(ring: LatLngTuple[], point: LatLngTuple): boolean {
  let inside = false;
  for (let i = 0, j = ring.length - 1; i < ring.length; j = i++) {
    const [ai, bi] = ring[i], [aj, bj] = ring[j];
    if ((bi > point[1]) !== (bj > point[1]) &&
        point[0] < (aj - ai) * (point[1] - bi) / (bj - bi) + ai) {
      inside = !inside;
    }
  }
  return inside;
}

/**
 * What happens to a line end drawn at `end`, given the anchor of its side.
 *
 * - `move`: it lands on the anchor (a point, or the nearest point of an
 *   outline), as a save would do;
 * - `keep`: it is an indoor end -- reached through a location and drawn
 *   inside the building -- and keeps its place inside the footprint;
 * - `hold`: it is too far from the anchor to be moved there; a save would
 *   refuse it.
 */
export function endFate(anchor: Anchor, end: LatLngTuple, measure: Measure): 'move' | 'keep' | 'hold' {
  const target = getSnapTarget(anchor.geometry, end);
  if (!target) return 'keep';
  if (anchor.geometry.type === 'Polygon' && isInsideRing(outerRing(anchor.geometry), end)) {
    return anchor.via === 'location' ? 'keep' : 'move';
  }
  const { pixels, metres } = measure(end, target);
  return withinCap(pixels, metres) ? 'move' : 'hold';
}

/**
 * Snap a drawn line's ends to their anchors; collapse it when straight.
 *
 * A straight line with both anchors known is the two landings whatever was
 * drawn, like the server rebuilds it. Otherwise each end moves only when
 * endFate() says so.
 */
export function fitPath(
  coords: LatLngTuple[], anchors: Anchors, straight: boolean, measure: Measure,
): LatLngTuple[] {
  const first = coords[0];
  const last = coords[coords.length - 1];
  const { start, end } = anchors;
  if (straight && start && end) {
    const landings = [getSnapTarget(start.geometry, first), getSnapTarget(end.geometry, last)];
    if (landings[0] && landings[1]) return landings as LatLngTuple[];
  }
  const fit = (anchor: Anchor | null | undefined, at: LatLngTuple): LatLngTuple =>
    (anchor && endFate(anchor, at, measure) === 'move' && getSnapTarget(anchor.geometry, at)) || at;
  return [fit(start, first), ...coords.slice(1, -1), fit(end, last)];
}

/** The first ("start") or last ("end") vertex of a line. */
function endOf(coords: LatLngTuple[], side: Side): LatLngTuple {
  return side === 'start' ? coords[0] : coords[coords.length - 1];
}

function formatDistance(metres: number): string {
  return metres < 1000 ? Math.round(metres) + ' m' : (metres / 1000).toFixed(1) + ' km';
}

async function fetchAnchor(query: string, signal: AbortSignal): Promise<AnchorResponse | null> {
  try {
    const response = await fetch(geoApiBase() + 'anchor/?' + query, {
      headers: { 'Accept': 'application/json' },
      signal,
    });
    return response.ok ? await response.json() as AnchorResponse : null;
  } catch {
    // Aborted or network error -- the markers and the pick are best-effort;
    // the server still validates what is saved.
    return null;
  }
}

interface SideState {
  /** What the side's selects name (`kind:pk`), or null when empty. */
  ref: string | null;
  /** Where the end lands; null while unknown or when nothing resolves. */
  anchor: Anchor | null;
  layer: L.Layer | null;
  /** The structure was set by a pick here and not touched by hand since. */
  mapFilled: boolean;
  /** The anchor request in flight for this side, if any. */
  lookup: AbortController | null;
}

/** Wire one LineString widget: markers, select sync, pick and bounded snap. */
export function wireEndpoints(detail: FieldReadyDetail): void {
  const { map, drawnItems, geomType, showInfo } = detail;
  if (geomType.replace(/\s+/g, '').toLowerCase() !== 'linestring') return;

  const container = map.getContainer();
  if (!container.dataset.fieldId) return;
  const fieldId: string = container.dataset.fieldId;

  const injected = readJsonScript<EndpointData>(fieldId + '-endpoints') || {};
  const straight = !!injected.straight;
  const injectedAnchor = (side: Side): Anchor => ({
    geometry: injected[side] as GeoJSON.Geometry,
    name: injected[`${side}_name`],
    via: injected[`${side}_via`],
  });
  const blank = (): SideState => ({ ref: null, anchor: null, layer: null, mapFilled: false, lookup: null });
  const sides: Record<Side, SideState> = { start: blank(), end: blank() };

  // The form may render under a prefix (NetBox's quick-add modal), so its
  // fields are found from this widget's own id, never by a bare id_<name>.
  const field = (name: string): HTMLSelectElement | null =>
    fieldId.endsWith('geometry')
      ? document.getElementById(fieldId.slice(0, -'geometry'.length) + name) as HTMLSelectElement | null
      : null;
  const hasSelects = SIDES.some((side) => KINDS.some((kind) => field(side + '_' + kind)));

  const currentRef = (side: Side): string | null => sideReference({
    structure: field(side + '_structure')?.value,
    location: field(side + '_location')?.value,
    junction: field(side + '_junction')?.value,
  });

  // Notices raised in one pass (both ends, a pick answer) share the status
  // strip, which shows one message at a time.
  let notices: string[] = [];
  function say(message: string): void {
    if (notices.includes(message)) return;
    notices.push(message);
    if (notices.length > 1) return;
    queueMicrotask(() => {
      showInfo?.(notices.join(' '));
      notices = [];
    });
  }

  const measure: Measure = (from, to) => {
    const a = L.latLng(from[0], from[1]), b = L.latLng(to[0], to[1]);
    return {
      pixels: map.latLngToContainerPoint(a).distanceTo(map.latLngToContainerPoint(b)),
      metres: map.distance(a, b),
    };
  };

  function line(): L.Polyline | null {
    const polyline = drawnItems.getLayers()[0] as L.Polyline | undefined;
    if (!polyline?.getLatLngs) return null;
    return (polyline.getLatLngs() as L.LatLng[]).length >= 2 ? polyline : null;
  }

  function lineCoords(polyline: L.Polyline): LatLngTuple[] {
    return (polyline.getLatLngs() as L.LatLng[]).map((ll) => [ll.lat, ll.lng] as LatLngTuple);
  }

  function setAnchor(side: Side, anchor: Anchor | null): void {
    const state = sides[side];
    if (state.layer) map.removeLayer(state.layer);
    state.anchor = anchor;
    state.layer = anchor ? addLockedGeometry(map, anchor.geometry, anchor.name) : null;
  }

  // The nearby-structures layer reads the payload to leave out structures
  // that now carry a locked marker.
  function payload(of: (side: Side) => { anchor: Anchor | null; ref: string | null }): EndpointData {
    const data: EndpointData = straight ? { straight } : {};
    for (const side of SIDES) {
      const { anchor, ref } = of(side);
      if (!anchor) continue;
      data[side] = anchor.geometry;
      data[`${side}_name`] = anchor.name;
      data[`${side}_via`] = anchor.via;
      data[`${side}_ref`] = ref ?? undefined;
    }
    return data;
  }
  // What the server injected is already there to read: a form that loads
  // with the same endpoints announces nothing.
  let published = JSON.stringify(payload((side) => ({
    anchor: injected[side] ? injectedAnchor(side) : null,
    ref: injected[`${side}_ref`] ?? null,
  })));
  // Off until both sides have been read from the form.
  let ready = false;
  function publish(): void {
    if (!ready) return;
    const data = payload((side) => sides[side]);
    const json = JSON.stringify(data);
    if (json === published) return;
    published = json;
    let el = document.getElementById(fieldId + '-endpoints');
    // Nothing was injected and nothing is chosen: there is nothing to tell.
    if (!el && !data.start && !data.end) return;
    if (!el) {
      el = document.createElement('script');
      el.setAttribute('type', 'application/json');
      el.id = fieldId + '-endpoints';
      container.insertAdjacentElement('afterend', el);
    }
    el.textContent = json;
    container.dispatchEvent(new CustomEvent('pathways:endpoints-changed', { bubbles: true }));
  }

  /** Snap the line's ends within the cap; say which ends were left where drawn. */
  function snap(): void {
    const polyline = line();
    if (!polyline) return;
    // An end being picked again is left where it was dragged: its old
    // anchor is about to be replaced, and a straight line must not collapse
    // back onto it before the answer is in.
    const settled = (side: Side): Anchor | null => (sides[side].lookup ? null : sides[side].anchor);
    const anchors: Anchors = { start: settled('start'), end: settled('end') };
    if (!anchors.start && !anchors.end) return;
    const drawn = lineCoords(polyline);
    const fitted = fitPath(drawn, anchors, straight, measure);
    // Rewrite the line only when an end moved, so a geometry nobody touched
    // is submitted exactly as it was loaded.
    if (fitted.length !== drawn.length || fitted.some(([lat, lng], i) => lat !== drawn[i][0] || lng !== drawn[i][1])) {
      polyline.setLatLngs(fitted.map(([lat, lng]) => L.latLng(lat, lng)));
      const input = document.getElementById(fieldId) as HTMLInputElement | null;
      if (input) input.value = JSON.stringify((polyline as any).toGeoJSON().geometry);
    }

    for (const side of SIDES) {
      const anchor = anchors[side];
      const end = endOf(fitted, side);
      if (!anchor || endFate(anchor, end, measure) !== 'hold') continue;
      const target = getSnapTarget(anchor.geometry, end) as LatLngTuple;
      const onto = anchor.via === 'junction' ? 'junction' : 'structure';
      say(
        `${SIDE_LABEL[side]} is ${formatDistance(measure(end, target).metres)} from ` +
        `${anchor.name || 'its ' + onto}; move it onto the ${onto} or change ` +
        `${SIDE_LABEL[side]} ${anchor.via || 'structure'}. The form will not save as drawn.`,
      );
    }
  }

  /** With no line yet, bring the chosen endpoints into view. */
  function showAnchors(): void {
    const points: LatLngTuple[] = [];
    for (const side of SIDES) {
      const geometry = sides[side].anchor?.geometry;
      if (geometry?.type === 'Point') points.push([geometry.coordinates[1], geometry.coordinates[0]]);
      else if (geometry?.type === 'Polygon') points.push(...outerRing(geometry));
    }
    if (points.length === 0) return;
    const bounds = L.latLngBounds(points);
    // fitBounds never zooms out past the widget's minimum zoom.
    if (!map.getBounds().contains(bounds)) map.fitBounds(bounds, { maxZoom: 18, padding: [40, 40] });
  }

  function anchorsChanged(): void {
    publish();
    if (line()) snap();
    else showAnchors();
  }

  /** Make the side's marker match what its selects now name. */
  function resolve(side: Side, ref: string | null): void {
    const state = sides[side];
    state.lookup?.abort();
    state.lookup = null;
    state.ref = ref;
    const known = ref !== null && ref === injected[`${side}_ref`] ? injected[side] : undefined;
    if (ref === null || known) {
      setAnchor(side, known ? injectedAnchor(side) : null);
      anchorsChanged();
      return;
    }
    // The old marker no longer says where this end lands.
    setAnchor(side, null);
    anchorsChanged();
    const lookup = new AbortController();
    state.lookup = lookup;
    const [kind, pk] = ref.split(':');
    void fetchAnchor(kind + '=' + encodeURIComponent(pk), lookup.signal).then((body) => {
      if (state.lookup !== lookup) return;
      state.lookup = null;
      // No anchor (a location no structure encloses, a failed request):
      // the side stays filled, with nothing to show or snap to.
      const found = body?.anchor;
      if (!found) return;
      setAnchor(side, { geometry: found.geometry, name: found.name, via: found.via });
      anchorsChanged();
    });
  }

  // Set while this module writes a structure select, so the change it
  // causes is not mistaken for the user's.
  let writing = false;
  function writeStructure(side: Side, id: string | null, name = ''): void {
    const select = field(side + '_structure');
    if (!select) return;
    writing = true;
    try {
      const tomSelect = (select as any).tomselect;
      if (tomSelect) {
        if (id === null) {
          tomSelect.clear();
        } else {
          tomSelect.addOption({ id, display: name });
          tomSelect.addItem(id);
        }
        return;
      }
      if (id !== null && !Array.from(select.options).some((option) => option.value === id)) {
        select.add(new Option(name, id));
      }
      select.value = id ?? '';
      select.dispatchEvent(new Event('change', { bubbles: true }));
    } finally {
      writing = false;
    }
  }

  /** Ask which structure the line end at `end` sits on, and make it the side's. */
  function pick(side: Side, end: LatLngTuple): void {
    const state = sides[side];
    state.lookup?.abort();
    const lookup = new AbortController();
    state.lookup = lookup;
    const radius = pickRadius(map.getZoom(), end[0]).toFixed(2);
    void fetchAnchor(`near=${end[1]},${end[0]}&radius=${radius}`, lookup.signal).then((body) => {
      if (state.lookup !== lookup) return;
      state.lookup = null;
      const polyline = line();
      const now = polyline && endOf(lineCoords(polyline), side);
      // The line moved on while the answer was on its way.
      if (!body || !now || now[0] !== end[0] || now[1] !== end[1]) {
        snap();
        return;
      }
      const structure = body.anchor?.structure;
      if (body.anchor && structure) {
        state.ref = 'structure:' + structure.id;
        state.mapFilled = true;
        setAnchor(side, { geometry: body.anchor.geometry, name: structure.name, via: 'structure' });
        writeStructure(side, String(structure.id), structure.name);
      } else {
        if (body.ambiguous) {
          say(`Two structures are near the ${side}; choose one in ${SIDE_LABEL[side]} structure.`);
        }
        if (state.mapFilled) {
          // The end left the structure the map had picked for it.
          state.ref = null;
          state.mapFilled = false;
          setAnchor(side, null);
          writeStructure(side, null);
        }
      }
      anchorsChanged();
    });
  }

  let hinted = false;
  /** A line was drawn or edited: pick for the sides that follow the map, then snap. */
  function lineChanged(): void {
    const polyline = line();
    if (!polyline) return;
    const drawn = lineCoords(polyline);
    const parentSet = !!field('parent')?.value;
    const refShown = isRefEnabled();
    const canPick = refShown && map.getZoom() >= MIN_REF_ZOOM;
    for (const side of SIDES) {
      if (!field(side + '_structure')) continue;
      const state = sides[side];
      const end = endOf(drawn, side);
      const action = decideSide({
        filled: state.ref !== null,
        mapFilled: state.mapFilled,
        parentSet,
        canPick,
        beyondCap: !!state.anchor && endFate(state.anchor, end, measure) === 'hold',
      });
      if (action === 'pick') {
        pick(side, end);
      } else if (action === 'unavailable' && !hinted) {
        hinted = true;
        say((refShown ? 'Zoom in' : 'Turn on nearby structures') + ' to set Start/End from the map.');
      }
    }
    snap();
  }

  for (const side of SIDES) {
    for (const kind of KINDS) {
      field(side + '_' + kind)?.addEventListener('change', () => {
        const ref = currentRef(side);
        if (writing || ref === sides[side].ref) return;
        sides[side].mapFilled = false;
        resolve(side, ref);
      });
    }
    // Without the form's selects (the widget used on its own) the injected
    // anchors are all there is.
    resolve(side, hasSelects ? currentRef(side) : injected[`${side}_ref`] ?? null);
  }
  ready = true;
  publish();

  map.on('pm:create', lineChanged);

  // Edits of the loaded geometry and of layers added later
  const arm = (layer: any): void => {
    if (straight) {
      // Hide the midpoint handles (no new vertices) and block vertex removal.
      layer.pm?.setOptions({ hideMiddleMarkers: true, preventMarkerRemoval: true });
    }
    layer.on('pm:edit', lineChanged);
  };
  drawnItems.eachLayer(arm);
  drawnItems.on('layeradd', (evt: any) => arm(evt.layer));
}

document.addEventListener('pathways:field-ready', (e: Event) => {
  const detail = (e as CustomEvent<FieldReadyDetail>).detail;
  if (detail) wireEndpoints(detail);
});
