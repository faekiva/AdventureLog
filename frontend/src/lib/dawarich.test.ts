import { describe, expect, it } from 'vitest';
import {
	candidateChoice,
	distanceM,
	formatDistance,
	formatDuration,
	formatStopDate,
	formatStopTime,
	nextSelection,
	stopsNear,
	visitBadge,
	type DawarichCandidate,
	type DawarichStop
} from './dawarich';

const candidate: DawarichCandidate = {
	key: 'location:abc',
	source: 'location',
	id: 'abc',
	name: 'Favorite Cafe',
	category: 'Cafe',
	latitude: 41.9,
	longitude: -87.6,
	distance_m: 42,
	visit_count: 3,
	last_visited_at: '2026-12-01T00:00:00Z'
};

describe('Dawarich picker helpers', () => {
	it('formats stop durations', () => {
		expect(formatDuration(2700)).toBe('45m');
		expect(formatDuration(3600)).toBe('1h');
		expect(formatDuration(5400)).toBe('1h 30m');
		expect(formatDuration(0)).toBe('0m');
	});

	it('formats candidate distances in metres and kilometres', () => {
		expect(formatDistance(42)).toBe('42 m');
		expect(formatDistance(250)).toBe('250 m');
		expect(formatDistance(1250)).toBe('1.3 km');
		expect(formatDistance(null)).toBe('');
	});

	it('formats the stop date and Chicago arrival time', () => {
		expect(formatStopDate('2026-12-01')).toBe('Tue, Dec 1, 2026');
		expect(formatStopTime('2026-12-01T20:15:00Z')).toBe('2:15 PM');
	});

	it('shows "visited N times" only for own visited places', () => {
		expect(visitBadge(candidate)).toBe('Visited 3 times');
		expect(visitBadge({ ...candidate, visit_count: 1 })).toBe('Visited 1 time');
		expect(visitBadge({ ...candidate, visit_count: 0 })).toBe('');
		expect(visitBadge({ ...candidate, source: 'local', visit_count: 5 })).toBe('');
	});

	it('turns a candidate into the confirmation choice', () => {
		expect(candidateChoice(candidate)).toEqual({ choice: 'location', location_id: 'abc' });
		expect(candidateChoice({ ...candidate, key: 'local:p1', source: 'local', id: 'p1' })).toEqual({
			choice: 'local',
			place_id: 'p1'
		});
	});
});

describe('refresh after a confirm', () => {
	const stop = (id: string, metersNorth = 0): DawarichStop => ({
		id,
		start_at: '2026-12-01T15:00:00Z',
		end_at: '2026-12-01T16:00:00Z',
		date: '2026-12-01',
		duration_seconds: 3600,
		latitude: 41.8826 + metersNorth / 111320,
		longitude: -87.6226,
		radius_m: 250,
		candidates: [],
		preselected_key: null,
		status: 'pending'
	});

	it('measures the distance between two points', () => {
		const here = { latitude: 41.8826, longitude: -87.6226 };
		expect(distanceM(here, here)).toBeCloseTo(0, 6);
		// 0.001° of latitude at Chicago's latitude is about 111.19 m
		expect(distanceM(here, { latitude: 41.8836, longitude: -87.6226 })).toBeCloseTo(111.19, 1);
	});

	it('picks the stops near a confirmed one, not the confirmed stop itself', () => {
		const confirmed = stop('confirmed');
		const near = stop('near', 100);
		const far = stop('far', 2000);

		expect(stopsNear([confirmed, near, far], confirmed)).toEqual([near]);
	});

	it('keeps a choice that is still offered after the refresh', () => {
		const current = { ...candidate, key: 'location:kept' };
		const refreshed = [current, { ...candidate, key: 'location:new' }];

		expect(nextSelection(current, refreshed, 'location:new')?.key).toBe('location:kept');
	});

	it('falls back to the new preselected guess when the choice is gone', () => {
		const current = { ...candidate, key: 'location:gone' };
		const guess = { ...candidate, key: 'location:new', visit_count: 1 };
		const refreshed = [guess];

		expect(nextSelection(current, refreshed, 'location:new')?.key).toBe('location:new');
	});

	it('keeps the previous choice when there is no new guess', () => {
		const current = { ...candidate, key: 'location:gone' };

		expect(nextSelection(current, [], null)?.key).toBe('location:gone');
		expect(nextSelection(null, [], null)).toBeNull();
	});
});
