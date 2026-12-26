import { readFileSync } from 'node:fs';
import { describe, expect, it } from 'vitest';
import {
	DEFAULT_PLACE_KINDS,
	PLACE_KINDS,
	loadPlacesChoice,
	savePlacesChoice
} from './placeKinds.js';

function memoryStorage() {
	const data = new Map<string, string>();
	return {
		getItem: (key: string) => data.get(key) ?? null,
		setItem: (key: string, value: string) => void data.set(key, value)
	};
}

describe('the kinds of place', () => {
	const rules = JSON.parse(
		readFileSync(
			new URL(
				'../../../../backend/server/adventures/services/places/place_kind_rules.json',
				import.meta.url
			),
			'utf8'
		)
	);

	it('are the ones the backend sorts places into, with the same ones on for a trip', () => {
		const used = new Set<string>(['other']);
		for (const rule of Object.values<any>(rules.groups)) {
			used.add(rule.default);
			for (const kind of Object.keys(rule.except ?? {})) used.add(kind);
		}

		expect([...used].sort()).toEqual(PLACE_KINDS.map((k) => k.id as string).sort());
		expect(DEFAULT_PLACE_KINDS).toEqual(rules.trip);
	});
});

describe('remembering the choice', () => {
	it('starts with the trip kinds and the layer off', () => {
		expect(loadPlacesChoice(memoryStorage())).toEqual({
			visible: false,
			kinds: DEFAULT_PLACE_KINDS
		});
	});

	it('comes back as it was left, including nothing chosen', () => {
		const storage = memoryStorage();
		savePlacesChoice(storage, { visible: true, kinds: ['food', 'health'] });
		expect(loadPlacesChoice(storage)).toEqual({ visible: true, kinds: ['food', 'health'] });
		savePlacesChoice(storage, { visible: true, kinds: [] });
		expect(loadPlacesChoice(storage)).toEqual({ visible: true, kinds: [] });
	});

	it('ignores unreadable storage and kinds that no longer exist', () => {
		const storage = memoryStorage();
		storage.setItem('adventurelog:map-places', '{not json');
		expect(loadPlacesChoice(storage).kinds).toEqual(DEFAULT_PLACE_KINDS);
		storage.setItem('adventurelog:map-places', '{"visible":true,"kinds":["food","gone"]}');
		expect(loadPlacesChoice(storage)).toEqual({ visible: true, kinds: ['food'] });
	});
});
