/**
 * Rules for setting a pathway's Start/End from the map edit widget.
 *
 * Pure decisions, no Leaflet and no DOM: how far a line end may be from a
 * structure and still pick it or snap to it, which reference a side's
 * selects name, and what a finished draw does to each side.
 * endpoint-markers.ts applies them.
 */

export type Side = 'start' | 'end';

/** A line end snaps (and picks) within this many screen pixels... */
export const SNAP_PIXELS = 20;
/** ...and never from farther than this on the ground, however far out the map is. */
export const SNAP_MAX_METRES = 25;
/** The distance within which a save attaches an end anyway. */
export const PICK_MIN_METRES = 1;

/** Ground metres per screen pixel at the equator, zoom 0, 256 px tiles. */
const EQUATOR_METRES_PER_PIXEL = 156543.03392804097;

/** Radius, in metres, within which a line end picks a structure at this zoom. */
export function pickRadius(zoom: number, lat: number): number {
    const metresPerPixel = EQUATOR_METRES_PER_PIXEL * Math.cos(lat * Math.PI / 180) / Math.pow(2, zoom);
    return Math.min(SNAP_MAX_METRES, Math.max(PICK_MIN_METRES, SNAP_PIXELS * metresPerPixel));
}

/**
 * Whether an end this far from its anchor may be moved onto it.
 *
 * Both limits apply: pixels alone would drag an end across a street at low
 * zoom, metres alone would grab everything on screen at high zoom. An end a
 * save would attach anyway always moves, so the editor never shows less
 * than what will be stored.
 */
export function withinCap(pixels: number, metres: number): boolean {
    return metres <= PICK_MIN_METRES || (pixels <= SNAP_PIXELS && metres <= SNAP_MAX_METRES);
}

export interface SideValues {
    structure?: string;
    location?: string;
    junction?: string;
}

/**
 * What a side's selects name, as `kind:pk`, or null for an empty side.
 * Structure first, then location, then junction: the order a save resolves
 * them in.
 */
export function sideReference(values: SideValues): string | null {
    for (const kind of ['structure', 'location', 'junction'] as const) {
        const value = values[kind];
        if (value) return kind + ':' + value;
    }
    return null;
}

export interface SideSituation {
    /** A structure, location or junction is selected on this side. */
    filled: boolean;
    /** The structure was set by a pick on this map and not touched since. */
    mapFilled: boolean;
    /** A parent pathway is selected; its endpoints are inherited on save. */
    parentSet: boolean;
    /** The nearby structures are shown, so the user can see what a pick grabs. */
    canPick: boolean;
    /** The line end is too far from the side's anchor to snap to it. */
    beyondCap: boolean;
}

/**
 * What a finished draw or edit does to one side.
 *
 * - `pick`: look up the structure under the line end;
 * - `unavailable`: a pick would apply but the nearby structures are hidden;
 * - `snap`: keep the selection and only snap the end to it.
 */
export type SideAction = 'pick' | 'unavailable' | 'snap';

export function decideSide(side: SideSituation): SideAction {
    if (side.parentSet) return 'snap';
    if (!side.filled) return side.canPick ? 'pick' : 'unavailable';
    // Only a selection the map made follows the line; one made by hand
    // never changes on its own.
    if (side.mapFilled && side.beyondCap && side.canPick) return 'pick';
    return 'snap';
}
