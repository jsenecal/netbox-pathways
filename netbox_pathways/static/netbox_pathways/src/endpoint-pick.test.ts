/**
 * Tests for the endpoint pick rules: how far a line end may be from a
 * structure and still pick or snap to it, which reference a side's selects
 * name, and what a finished draw does to each side.
 */

import { describe, it, expect } from 'vitest';
import {
    PICK_MIN_METRES,
    SNAP_MAX_METRES,
    decideSide,
    pickRadius,
    sideReference,
    withinCap,
} from './endpoint-pick';

describe('pickRadius', () => {
    it('is twenty pixels worth of ground at the current zoom', () => {
        // 0.5972 m per pixel at zoom 18 on the equator.
        expect(pickRadius(18, 0)).toBeCloseTo(11.94, 1);
    });

    it('shrinks with latitude like the map scale does', () => {
        expect(pickRadius(18, 60)).toBeCloseTo(pickRadius(18, 0) / 2, 5);
    });

    it('never exceeds the metric cap, however far out the map is', () => {
        expect(pickRadius(13, 45)).toBe(SNAP_MAX_METRES);
    });

    it('never drops below what a save accepts, however far in the map is', () => {
        expect(pickRadius(22, 45)).toBe(PICK_MIN_METRES);
    });
});

describe('withinCap', () => {
    it('needs the end close on screen and on the ground', () => {
        expect(withinCap(10, 5)).toBe(true);
        expect(withinCap(30, 5)).toBe(false);   // zoomed in: near in metres, far on screen
        expect(withinCap(10, 140)).toBe(false); // zoomed out: near on screen, far in metres
    });

    it('always lets through what a save would attach anyway', () => {
        expect(withinCap(60, 0.8)).toBe(true);
    });
});

describe('sideReference', () => {
    it('is empty when no select has a value', () => {
        expect(sideReference({ structure: '', location: '', junction: undefined })).toBeNull();
    });

    it('prefers the structure, then the location, then the junction', () => {
        expect(sideReference({ structure: '12', location: '7', junction: '3' })).toBe('structure:12');
        expect(sideReference({ structure: '', location: '7', junction: '3' })).toBe('location:7');
        expect(sideReference({ junction: '3' })).toBe('junction:3');
    });
});

describe('decideSide', () => {
    const side = { filled: false, mapFilled: false, parentSet: false, canPick: true, beyondCap: false };

    it('picks for an empty side', () => {
        expect(decideSide(side)).toBe('pick');
    });

    it('says why nothing is picked when the nearby structures are off', () => {
        expect(decideSide({ ...side, canPick: false })).toBe('unavailable');
    });

    it('never picks under a parent, whose endpoints the pathway inherits', () => {
        expect(decideSide({ ...side, parentSet: true })).toBe('snap');
        expect(decideSide({ ...side, parentSet: true, filled: true, mapFilled: true, beyondCap: true })).toBe('snap');
    });

    it('leaves a side the user filled alone, wherever the end was drawn', () => {
        expect(decideSide({ ...side, filled: true, beyondCap: true })).toBe('snap');
    });

    it('keeps a map-filled side while its end stays on the structure', () => {
        expect(decideSide({ ...side, filled: true, mapFilled: true })).toBe('snap');
    });

    it('picks again when a map-filled end is moved away', () => {
        expect(decideSide({ ...side, filled: true, mapFilled: true, beyondCap: true })).toBe('pick');
    });

    it('holds a map-filled side that cannot be picked again', () => {
        expect(decideSide({ ...side, filled: true, mapFilled: true, beyondCap: true, canPick: false })).toBe('snap');
    });
});
