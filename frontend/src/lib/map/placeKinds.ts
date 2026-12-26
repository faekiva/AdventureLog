/**
 * The kinds of place the map can show.
 *
 * The dataset pipeline sorts its source categories into these and writes one tile file per kind;
 * the backend ranks Dawarich candidates by the same rules (`place_kind_rules.json`).
 */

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
export const DEFAULT_PLACE_KINDS: PlaceKindId[] = [
	'food',
	'nightlife',
	'sights',
	'outdoors',
	'activities',
	'shops',
	'stay'
];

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
