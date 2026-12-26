import { describe, expect, it } from 'vitest';
import { loadPlaceTiles, placeTilesFor } from './placesLayers.js';

const MANIFEST = {
	version: 2,
	generated_at: '2027-01-03T10:12:00+00:00',
	kinds: { activities: 'places-activities.pmtiles', food: 'places-food.pmtiles' },
	regions: []
};

describe('the place tiles', () => {
	it('are one file per kind, under an address that changes with each publish', () => {
		const first = placeTilesFor(MANIFEST);
		const next = placeTilesFor({ ...MANIFEST, generated_at: '2027-01-10T10:12:00+00:00' });

		expect(Object.keys(first)).toEqual(['activities', 'food']);
		expect(first.activities).toMatch(/^\/tiles\/places-activities\.pmtiles\?v=/);
		expect(first.activities).not.toBe(next.activities);
		// A raw "+" in a query would be read as a space
		expect(first.activities).not.toContain('+');
	});

	it.each([
		['is missing', async () => ({ ok: false, json: async () => null })],
		['is from before the split', async () => ({ ok: true, json: async () => ({ version: 1 }) })],
		['cannot be read', () => Promise.reject(new Error('offline'))]
	])('are none when the manifest %s', async (_, respond) => {
		expect(await loadPlaceTiles(respond)).toEqual({});
	});
});
