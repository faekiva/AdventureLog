import { readFileSync } from 'node:fs';
import { describe, expect, it } from 'vitest';
import {
	DEFAULT_PLACE_KINDS,
	PLACE_KINDS,
	loadPlacesChoice,
	placeFilterExpression,
	savePlacesChoice,
	type PlaceKindId
} from './placeKinds.js';

type Row = { name?: string; category_group?: string; category?: string };

/** The few style operators the filter uses, with MapLibre's meaning. */
function evaluate(expr: any, row: Row): any {
	if (!Array.isArray(expr)) return expr;
	const [op, ...args] = expr;
	if (op === 'literal') return args[0];
	if (op === 'get') return row[args[0] as keyof Row] ?? null;
	if (op === 'has') return args[0] in row;
	if (op === 'all') return args.every((a: any) => evaluate(a, row));
	if (op === 'in') return evaluate(args[1], row).includes(evaluate(args[0], row));
	if (op === 'match') {
		const input = evaluate(args[0], row);
		for (let i = 1; i < args.length - 1; i += 2) {
			if ([args[i]].flat().includes(input)) return evaluate(args[i + 1], row);
		}
		return evaluate(args.at(-1), row);
	}
	throw new Error(`unexpected operator ${op}`);
}

function shown(kinds: readonly PlaceKindId[], category_group: string, category: string) {
	return evaluate(placeFilterExpression(kinds), { name: 'x', category_group, category });
}

function memoryStorage() {
	const data = new Map<string, string>();
	return {
		getItem: (key: string) => data.get(key) ?? null,
		setItem: (key: string, value: string) => void data.set(key, value)
	};
}

describe('the default places view', () => {
	it.each([
		['Dining and Drinking', 'Ramen Restaurant'],
		['Dining and Drinking', 'Sake Bar'],
		['Overture restaurant', 'japanese_restaurant'],
		['OSM amenity', 'cafe'],
		['Community and Government', 'Shrine'],
		['Landmarks and Outdoors', 'Historic and Protected Site'],
		['Landmarks and Outdoors', 'Hot Spring'],
		['OSM leisure', 'park'],
		['OSM tourism', 'museum'],
		['Retail', 'Bookstore'],
		['Travel and Transportation', 'Hotel']
	])('shows somewhere to go on a trip: %s / %s', (group, category) => {
		expect(shown(DEFAULT_PLACE_KINDS, group, category)).toBe(true);
	});

	it.each([
		['Health and Medicine', "Doctor's Office"],
		['Health and Medicine', 'Dentist'],
		['OSM healthcare', 'clinic'],
		['OSM amenity', 'dentist'],
		['Business and Professional Services', 'Office'],
		['OSM office', 'company'],
		['Retail', 'Convenience Store'],
		['Travel and Transportation', 'Bus Stop'],
		['Travel and Transportation', 'Intersection'],
		['Community and Government', 'Elementary School'],
		['<NA>', '<NA>'],
		['a group the dataset adds later', 'anything']
	])('leaves out the everyday: %s / %s', (group, category) => {
		expect(shown(DEFAULT_PLACE_KINDS, group, category)).toBe(false);
	});
});

describe('the rules file', () => {
	it('is the same one the backend ranks Dawarich candidates by', () => {
		const read = (path: string) => readFileSync(new URL(path, import.meta.url), 'utf8');
		const backend = '../../../../backend/server/adventures/services/places/place_kind_rules.json';
		expect(read(backend)).toBe(read('./placeKindRules.json'));
	});
});

describe('choosing kinds of place', () => {
	it('shows a hidden kind once it is chosen, and only that', () => {
		// Given only Health is chosen
		// Then a dentist is drawn and a restaurant is not
		expect(shown(['health'], 'Health and Medicine', 'Dentist')).toBe(true);
		expect(shown(['health'], 'Dining and Drinking', 'Restaurant')).toBe(false);
	});

	it('leaves nothing unreachable: every row is in some kind', () => {
		const all = PLACE_KINDS.map((k) => k.id);
		expect(shown(all, 'Health and Medicine', 'Dentist')).toBe(true);
		expect(shown(all, '<NA>', '<NA>')).toBe(true);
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
