import { describe, expect, it } from 'vitest';
import {
	candidateChoice,
	candidateGeoJson,
	dayEntryName,
	dayGapSeconds,
	dayPins,
	distanceM,
	formatDayEntryTime,
	formatDistance,
	formatDuration,
	formatStopDate,
	formatStopTime,
	nextSelection,
	placesInParts,
	queueBounds,
	stopAfter,
	stopBounds,
	stopsNear,
	visitBadge,
	type DawarichCandidate,
	type DawarichCandidatesResponse,
	type DawarichDayEntry,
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
		guess: null,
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

		expect(nextSelection(current, refreshed, refreshed[1])?.key).toBe('location:kept');
	});

	it('falls back to the new best guess when the choice is gone', () => {
		const current = { ...candidate, key: 'location:gone' };
		const guess = { ...candidate, key: 'location:new', visit_count: 1 };
		const refreshed = [guess];

		expect(nextSelection(current, refreshed, guess)?.key).toBe('location:new');
	});

	it('keeps the previous choice when there is no new guess', () => {
		const current = { ...candidate, key: 'location:gone' };

		expect(nextSelection(current, [], null)?.key).toBe('location:gone');
		expect(nextSelection(null, [], null)).toBeNull();
	});
});

describe('loading the places of a stop', () => {
	const server = (total: number) => {
		const asked: (number | undefined)[] = [];
		const load = async (limit?: number): Promise<DawarichCandidatesResponse> => {
			asked.push(limit);
			const count = Math.min(total, limit ?? total);
			const candidates = Array.from({ length: count }, (_, i) => ({ ...candidate, key: `${i}` }));
			return { candidates, guess: null, has_more: count < total, radius_m: 250, query: '' };
		};
		return { asked, load };
	};
	const shownSizes = async (load: (limit?: number) => Promise<DawarichCandidatesResponse>) => {
		const sizes = [];
		for await (const data of placesInParts(load)) sizes.push(data.candidates.length);
		return sizes;
	};

	it('shows the closest places of a dense city first, then every one of them', async () => {
		const { asked, load } = server(5000);

		expect(await shownSizes(load)).toEqual([200, 5000]);
		expect(asked).toEqual([200, undefined]);
	});

	it('asks once where the first part is everything', async () => {
		const { asked, load } = server(64);

		expect(await shownSizes(load)).toEqual([64]);
		expect(asked).toEqual([200]);
	});
});

describe('reviewing one stop at a time', () => {
	const stop = (id: string, latitude = 41.88, longitude = -87.62) =>
		({ id, latitude, longitude }) as DawarichStop;
	const queue = [stop('a'), stop('b'), stop('c')];

	it('moves on to the following stop when one is confirmed', () => {
		expect(stopAfter(queue, 'a')).toBe('b');
		expect(stopAfter(queue, 'b')).toBe('c');
	});

	it('steps back when the last stop is confirmed, and ends with the queue', () => {
		expect(stopAfter(queue, 'c')).toBe('b');
		expect(stopAfter([stop('only')], 'only')).toBeNull();
	});

	it('shows the whole search circle around the stop', () => {
		const [[west, south], [east, north]] = stopBounds(stop('a'), 250);
		const at = (latitude: number, longitude: number) => ({ latitude, longitude });

		expect(distanceM(at(south, -87.62), at(north, -87.62))).toBeCloseTo(500, -1);
		expect(distanceM(at(41.88, west), at(41.88, east))).toBeCloseTo(500, -1);
	});

	it('stretches the view to a selected place outside the circle', () => {
		const far = { ...candidate, latitude: 41.95, longitude: -87.7 };
		const [[west], [east, north]] = stopBounds(stop('a'), 250, far);

		expect(west).toBe(-87.7);
		expect(north).toBe(41.95);
		expect(east).toBeGreaterThan(-87.62);
	});

	it('shows every stop of the queue, and nothing when there are none', () => {
		const [[west, south], [east, north]] = queueBounds([
			stop('chicago', 41.88, -87.62),
			stop('seattle', 47.61, -122.33)
		])!;

		expect(west).toBeLessThan(-122.33);
		expect(east).toBeGreaterThan(-87.62);
		expect(south).toBeLessThan(41.88);
		expect(north).toBeGreaterThan(47.61);
		expect(queueBounds([])).toBeNull();
	});

	it('maps candidates that have a position, own places labelled first', () => {
		const own = { ...candidate, key: 'location:own', distance_m: 200 };
		const local = { ...candidate, key: 'local:near', source: 'local' as const, distance_m: 5 };
		const nowhere = { ...candidate, key: 'location:nowhere', latitude: null, longitude: null };
		const { features } = candidateGeoJson([local, own, nowhere]);

		expect(features.map((f) => f.properties.key)).toEqual(['local:near', 'location:own']);
		expect(features[1].properties.rank).toBeLessThan(features[0].properties.rank);
		expect(features[0].geometry.coordinates).toEqual([-87.6, 41.9]);
	});
});

describe('the rest of the day around a stop', () => {
	const entry = (changes: Partial<DawarichDayEntry> = {}): DawarichDayEntry => ({
		key: 'visit:1',
		status: 'visited',
		stop_id: null,
		location_id: 'abc',
		name: 'Favorite Cafe',
		start_at: '2026-12-19T15:00:00Z',
		end_at: '2026-12-19T16:00:00Z',
		all_day: false,
		latitude: 41.88,
		longitude: -87.62,
		...changes
	});

	it('names visits by place, pending stops by the pick so far, and says what became of others', () => {
		const pending = entry({ status: 'pending', stop_id: 's1', name: '' });

		expect(dayEntryName(entry())).toBe('Favorite Cafe');
		expect(dayEntryName(pending, { s1: { ...candidate, name: 'Museum' } })).toBe('Museum');
		expect(dayEntryName(pending, { s1: null })).toBe('Unknown place');
		expect(dayEntryName(entry({ status: 'skipped', name: '' }))).toBe('Skipped stop');
		expect(dayEntryName(entry({ status: 'ignored', name: '' }))).toBe('Ignored spot');
	});

	it('shows local times, with the weekday for an end past midnight', () => {
		expect(formatDayEntryTime(entry(), '2026-12-19')).toBe('9:00 AM – 10:00 AM');
		expect(
			formatDayEntryTime(
				entry({ start_at: '2026-12-20T04:00:00Z', end_at: '2026-12-20T14:00:00Z' }),
				'2026-12-19'
			)
		).toBe('10:00 PM – Sun 8:00 AM');
		expect(formatDayEntryTime(entry({ end_at: null }), '2026-12-19')).toBe('9:00 AM');
		expect(formatDayEntryTime(entry({ all_day: true }), '2026-12-19')).toBe('All day');
	});

	it('reports unaccounted time between entries, but not short hops, overlaps or all-day visits', () => {
		const at = (start_at: string) => entry({ start_at });

		expect(dayGapSeconds(entry(), at('2026-12-19T18:30:00Z'))).toBe(9000);
		expect(dayGapSeconds(entry(), at('2026-12-19T16:02:00Z'))).toBe(0);
		expect(dayGapSeconds(entry(), at('2026-12-19T15:30:00Z'))).toBe(0);
		expect(dayGapSeconds(entry({ all_day: true }), at('2026-12-19T18:30:00Z'))).toBe(0);
	});

	it('shares one pin between returns to a place, but keeps stops to review apart', () => {
		const morning = entry({ key: 'home-am' });
		const lunch = entry({ key: 'lunch', latitude: 41.9 });
		const evening = entry({ key: 'home-pm' });
		const pending = entry({ key: 'todo', status: 'pending', stop_id: 's1' });
		const nowhere = entry({ key: 'nowhere', latitude: null, longitude: null });

		expect(
			dayPins([morning, lunch, evening, pending, nowhere]).map((pin) => pin.map((e) => e.key))
		).toEqual([['home-am', 'home-pm'], ['lunch'], ['todo']]);
	});
});
