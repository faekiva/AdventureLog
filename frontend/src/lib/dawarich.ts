/** Pure helpers for the Dawarich stop review page and picker. */

import type { Schemas } from '#lib/api/index.js';
import { circlePolygon } from '#lib/map/circleGeoJson.js';

export type DawarichCandidate = {
	key: string;
	source: 'location' | 'local';
	id: string;
	name: string;
	category?: string;
	category_group?: string;
	address?: string;
	latitude: number | null;
	longitude: number | null;
	distance_m: number | null;
	visit_count: number;
	last_visited_at: string | null;
	/** A kind of place the map hides by default; the backend lists these last. */
	everyday?: boolean;
};

export type DawarichStop = {
	id: string;
	start_at: string;
	end_at: string;
	date: string;
	duration_seconds: number;
	latitude: number;
	longitude: number;
	radius_m: number;
	/** The place to preselect; the stop's other places are loaded when it is opened. */
	guess: DawarichCandidate | null;
	status: string;
};

/** A visit on a day, or a stop on it that never became one. */
export type DawarichDayEntry = Schemas['DawarichDayEntry'];

export type DawarichIntegration = {
	id: string;
	server_url: string;
};

export type DawarichStopsResponse = {
	stops: DawarichStop[];
	scanned_points: number;
	new_stops: number;
};

export type DawarichCandidatesResponse = {
	candidates: DawarichCandidate[];
	guess: DawarichCandidate | null;
	/** The list was limited to the closest places and there are others. */
	has_more: boolean;
	radius_m: number;
	query: string;
};

/** How many places a list starts with, so the thousands around a stop in Tokyo do not hold it up. */
export const FIRST_PLACES = 200;

/** The closest places of a stop as soon as they are known, then all of them if there are more. */
export async function* placesInParts(
	load: (limit?: number) => Promise<DawarichCandidatesResponse>
): AsyncGenerator<DawarichCandidatesResponse> {
	const first = await load(FIRST_PLACES);
	yield first;
	if (first.has_more) yield await load();
}

export function formatDuration(seconds: number): string {
	if (!Number.isFinite(seconds) || seconds <= 0) return '0m';
	const totalMinutes = Math.round(seconds / 60);
	const hours = Math.floor(totalMinutes / 60);
	const minutes = totalMinutes % 60;
	if (hours > 0 && minutes > 0) return `${hours}h ${minutes}m`;
	if (hours > 0) return `${hours}h`;
	return `${totalMinutes}m`;
}

export function formatDistance(distance: number | null | undefined): string {
	if (distance === null || distance === undefined || !Number.isFinite(distance)) return '';
	if (distance < 1000) return `${Math.round(distance)} m`;
	return `${(distance / 1000).toFixed(1)} km`;
}

export function formatStopTime(iso: string, timeZone = 'America/Chicago'): string {
	const date = new Date(iso);
	if (Number.isNaN(date.getTime())) return '';
	return new Intl.DateTimeFormat('en-US', {
		hour: 'numeric',
		minute: '2-digit',
		timeZone
	}).format(date);
}

export function formatStopDate(dateOnly: string): string {
	const [year, month, day] = dateOnly.split('-').map(Number);
	if (!year || !month || !day) return dateOnly;
	const date = new Date(Date.UTC(year, month - 1, day));
	return new Intl.DateTimeFormat('en-US', {
		weekday: 'short',
		month: 'short',
		day: 'numeric',
		year: 'numeric',
		timeZone: 'UTC'
	}).format(date);
}

export function visitBadge(candidate: DawarichCandidate): string {
	if (candidate.source !== 'location' || !candidate.visit_count) return '';
	return `Visited ${candidate.visit_count} ${candidate.visit_count === 1 ? 'time' : 'times'}`;
}

export function candidateChoice(candidate: DawarichCandidate): Record<string, string> {
	if (candidate.source === 'location') {
		return { choice: 'location', location_id: candidate.id };
	}
	return { choice: 'local', place_id: candidate.id };
}

export function distanceM(
	a: { latitude: number; longitude: number },
	b: { latitude: number; longitude: number }
): number {
	const phi1 = (a.latitude * Math.PI) / 180;
	const phi2 = (b.latitude * Math.PI) / 180;
	const dPhi = ((b.latitude - a.latitude) * Math.PI) / 180;
	const dLambda = ((b.longitude - a.longitude) * Math.PI) / 180;
	const h = Math.sin(dPhi / 2) ** 2 + Math.cos(phi1) * Math.cos(phi2) * Math.sin(dLambda / 2) ** 2;
	return 6371000 * 2 * Math.atan2(Math.sqrt(h), Math.sqrt(1 - h));
}

/** The other pending stops a confirm at `stop` could have changed the candidates of. */
export function stopsNear(
	stops: DawarichStop[],
	stop: DawarichStop,
	radiusM = 400
): DawarichStop[] {
	return stops.filter((other) => other.id !== stop.id && distanceM(other, stop) <= radiusM);
}

/**
 * The selection a stop should show after its candidates were refreshed: a choice
 * the user already made is kept when it is still offered, otherwise the new
 * best guess (the place just confirmed elsewhere now counts as visited),
 * otherwise whatever they had picked stays put.
 */
export function nextSelection(
	current: DawarichCandidate | null,
	candidates: DawarichCandidate[],
	guess: DawarichCandidate | null
): DawarichCandidate | null {
	if (current && candidates.some((c) => c.key === current.key)) return current;
	return guess ?? current;
}

/** The stop to show once `leavingId` is gone: the one after it, else the one before it. */
export function stopAfter(stops: DawarichStop[], leavingId: string): string | null {
	const index = stops.findIndex((s) => s.id === leavingId);
	if (index === -1) return stops[0]?.id ?? null;
	return (stops[index + 1] ?? stops[index - 1])?.id ?? null;
}

export type LngLatBounds = [[number, number], [number, number]];

type LatLng = { latitude: number; longitude: number };

function boundsOf(points: [number, number][]): LngLatBounds {
	const lngs = points.map(([lng]) => lng);
	const lats = points.map(([, lat]) => lat);
	return [
		[Math.min(...lngs), Math.min(...lats)],
		[Math.max(...lngs), Math.max(...lats)]
	];
}

/**
 * What the map should show for the stop under review: the whole search circle, stretched
 * to reach the selected place when a name search found it outside the circle.
 */
export function stopBounds(
	stop: LatLng,
	radiusM: number,
	selected: DawarichCandidate | null = null
): LngLatBounds {
	const points = circlePolygon(stop.longitude, stop.latitude, radiusM).geometry.coordinates[0];
	if (selected && selected.latitude !== null && selected.longitude !== null) {
		return boundsOf([...points, [selected.longitude, selected.latitude]]);
	}
	return boundsOf(points);
}

/** What the map should show for the whole queue: every stop, with some room around each. */
export function queueBounds(stops: LatLng[], marginM = 250): LngLatBounds | null {
	if (stops.length === 0) return null;
	return boundsOf(
		stops.flatMap((s) => circlePolygon(s.longitude, s.latitude, marginM, 8).geometry.coordinates[0])
	);
}

/** Candidates as map points, nearest first so its label wins when labels collide. */
export function candidateGeoJson(candidates: DawarichCandidate[]) {
	return {
		type: 'FeatureCollection' as const,
		features: candidates
			.filter((c) => c.latitude !== null && c.longitude !== null)
			.map((c) => ({
				type: 'Feature' as const,
				geometry: {
					type: 'Point' as const,
					coordinates: [c.longitude, c.latitude] as [number, number]
				},
				properties: {
					key: c.key,
					name: c.name,
					own: c.source === 'location',
					// Own places outrank any dataset row; the rest go by distance.
					rank: (c.source === 'location' ? 0 : 1e6) + (c.distance_m ?? 1e6)
				}
			}))
	};
}

/** What to call a day's entry: its place, the pick so far for a stop, or what became of it. */
export function dayEntryName(
	entry: DawarichDayEntry,
	picks: Record<string, DawarichCandidate | null> = {}
): string {
	if (entry.status === 'skipped') return 'Skipped stop';
	if (entry.status === 'ignored') return 'Ignored spot';
	if (entry.status === 'pending') {
		return (entry.stop_id && picks[entry.stop_id]?.name) || 'Unknown place';
	}
	return entry.name;
}

/** When an entry was, naming the weekday for an end that falls outside the day shown. */
export function formatDayEntryTime(
	entry: DawarichDayEntry,
	day: string,
	timeZone = 'America/Chicago'
): string {
	if (entry.all_day) return 'All day';
	const time = (iso: string) => {
		const date = new Date(iso);
		const localDay = new Intl.DateTimeFormat('en-CA', { timeZone }).format(date);
		if (localDay === day) return formatStopTime(iso, timeZone);
		const weekday = new Intl.DateTimeFormat('en-US', { weekday: 'short', timeZone }).format(date);
		return `${weekday} ${formatStopTime(iso, timeZone)}`;
	};
	if (!entry.end_at || entry.end_at === entry.start_at) return time(entry.start_at);
	return `${time(entry.start_at)} – ${time(entry.end_at)}`;
}

/** Time nobody accounted for between two entries; short hops and overlaps are not worth a mention. */
export function dayGapSeconds(
	before: DawarichDayEntry,
	after: DawarichDayEntry,
	minimum = 300
): number {
	if (before.all_day || after.all_day) return 0;
	const seconds =
		(Date.parse(after.start_at) - Date.parse(before.end_at ?? before.start_at)) / 1000;
	return seconds >= minimum ? seconds : 0;
}

type PlacedDayEntry = DawarichDayEntry & LatLng;

/** A day's entries that have a position. */
export function placedEntries(entries: DawarichDayEntry[]): PlacedDayEntry[] {
	return entries.filter((e): e is PlacedDayEntry => e.latitude !== null && e.longitude !== null);
}

/** A day's entries as map pins: returning to a place on the same day shares its pin. */
export function dayPins(entries: DawarichDayEntry[], sameSpotM = 60): PlacedDayEntry[][] {
	const pins: PlacedDayEntry[][] = [];
	for (const entry of placedEntries(entries)) {
		const pin = pins.find(([first]) => distanceM(first, entry) <= sameSpotM);
		// A stop still to review keeps a pin of its own, so it can be opened.
		if (pin && entry.status !== 'pending' && pin[0].status !== 'pending') pin.push(entry);
		else pins.push([entry]);
	}
	return pins;
}
