/**
 * Which kind of place each dataset row is, and which kinds the map's Places layer shows.
 *
 * The tiles carry the source's own `category_group` and `category` (Foursquare, Overture and
 * OpenStreetMap vocabularies, about 2,000 of them). `placeKindRules.json` sorts those into the
 * kinds below: a group has a default kind, and the categories listed under another kind are its
 * exceptions. Its `trip` kinds are on by default; the rest are one tap away.
 *
 * The backend ranks Dawarich candidates by the same rules, from its own copy of that file
 * (`services/places/place_kind_rules.json`): the two images build from separate directories.
 */

import rules from './placeKindRules.json';

export type PlaceKind = {
	id: string;
	label: string;
	hint: string;
	color: string;
};

export const PLACE_KINDS = [
	{
		id: 'food',
		label: 'Food & coffee',
		hint: 'Restaurants, cafés, bakeries, desserts',
		color: '#ea580c'
	},
	{
		id: 'nightlife',
		label: 'Bars & nightlife',
		hint: 'Bars, breweries, live music, karaoke',
		color: '#be185d'
	},
	{
		id: 'sights',
		label: 'Sights & culture',
		hint: 'Museums, landmarks, shrines, theatres',
		color: '#7c3aed'
	},
	{
		id: 'outdoors',
		label: 'Parks & outdoors',
		hint: 'Parks, gardens, trails, beaches, peaks',
		color: '#15803d'
	},
	{
		id: 'activities',
		label: 'Activities',
		hint: 'Arcades, zoos, hot springs, skiing, stadiums',
		color: '#d97706'
	},
	{
		id: 'shops',
		label: 'Shops worth browsing',
		hint: 'Books, records, vintage, gifts, markets',
		color: '#2563eb'
	},
	{
		id: 'stay',
		label: 'Places to stay',
		hint: 'Hotels, hostels, inns, campgrounds',
		color: '#0e7490'
	},
	{
		id: 'errands',
		label: 'Everyday shops & errands',
		hint: 'Groceries, clothes, salons, banks, gyms',
		color: '#64748b'
	},
	{
		id: 'transport',
		label: 'Getting around',
		hint: 'Stations, parking, fuel, public toilets',
		color: '#0891b2'
	},
	{
		id: 'health',
		label: 'Health',
		hint: 'Doctors, dentists, hospitals, vets',
		color: '#0d9488'
	},
	{
		id: 'services',
		label: 'Offices, schools & services',
		hint: 'Companies, contractors, schools, churches, government',
		color: '#78716c'
	},
	{
		id: 'other',
		label: 'Roads, towns & unsorted',
		hint: 'Intersections, buildings, places with no category',
		color: '#475569'
	}
] as const satisfies readonly PlaceKind[];

export type PlaceKindId = (typeof PLACE_KINDS)[number]['id'];

/** Worth going to on a trip, so shown until the user says otherwise. */
export const DEFAULT_PLACE_KINDS = rules.trip as PlaceKindId[];

type GroupRule = { default: PlaceKindId; except?: Partial<Record<PlaceKindId, string[]>> };

const FALLBACK: PlaceKindId = 'other';

const RULES = rules.groups as Record<string, GroupRule>;

function exceptions(rule: GroupRule): [PlaceKindId, string[]][] {
	return Object.entries(rule.except ?? {}) as [PlaceKindId, string[]][];
}

/** A row's kind as a map style expression, so the map can filter and colour without new tiles. */
export function placeKindExpression(): any[] {
	const branches = Object.entries(RULES).flatMap(([group, rule]) => {
		const listed = exceptions(rule).flatMap(([kind, names]) => [names, kind]);
		return [
			group,
			listed.length ? ['match', ['get', 'category'], ...listed, rule.default] : rule.default
		];
	});
	return ['match', ['get', 'category_group'], ...branches, FALLBACK];
}

export function placeFilterExpression(kinds: readonly PlaceKindId[]): any[] {
	return ['all', ['has', 'name'], ['in', placeKindExpression(), ['literal', [...kinds]]]];
}

export function placeColorExpression(): any[] {
	const colors = PLACE_KINDS.flatMap((k) => [k.id, k.color]);
	return ['match', placeKindExpression(), ...colors, '#475569'];
}

export type PlacesLayerChoice = { visible: boolean; kinds: PlaceKindId[] };

const STORAGE_KEY = 'adventurelog:map-places';

type ReadStorage = Pick<Storage, 'getItem'>;
type WriteStorage = Pick<Storage, 'setItem'>;

/** What the user last chose in this browser, or the trip kinds with the layer off. */
export function loadPlacesChoice(storage: ReadStorage): PlacesLayerChoice {
	const fallback = { visible: false, kinds: [...DEFAULT_PLACE_KINDS] };
	try {
		const stored = JSON.parse(storage.getItem(STORAGE_KEY) ?? 'null');
		if (!stored || !Array.isArray(stored.kinds)) return fallback;
		const kinds = PLACE_KINDS.map((k) => k.id).filter((id) => stored.kinds.includes(id));
		return { visible: stored.visible === true, kinds };
	} catch {
		return fallback;
	}
}

export function savePlacesChoice(storage: WriteStorage, choice: PlacesLayerChoice): void {
	try {
		storage.setItem(STORAGE_KEY, JSON.stringify(choice));
	} catch {
		// Storage can be full or blocked; the choice then lasts for this page only.
	}
}
