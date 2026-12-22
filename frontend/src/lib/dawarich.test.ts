import { describe, expect, it } from 'vitest';
import {
	candidateChoice,
	formatDistance,
	formatDuration,
	formatStopDate,
	formatStopTime,
	visitBadge,
	type DawarichCandidate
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
