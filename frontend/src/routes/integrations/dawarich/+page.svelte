<script lang="ts">
	import { onMount } from 'svelte';
	import { addToast } from '#lib/toasts.js';
	import { apiErrorMessage } from '#lib/api/index.js';
	import CandidateList from '#lib/components/dawarich/CandidateList.svelte';
	import DayStrip from '#lib/components/dawarich/DayStrip.svelte';
	import StopMap from '#lib/components/dawarich/StopMap.svelte';
	import StopQueue from '#lib/components/dawarich/StopQueue.svelte';
	import {
		candidateChoice,
		formatDistance,
		formatDuration,
		formatStopDate,
		formatStopTime,
		nextSelection,
		placesInParts,
		stopAfter,
		stopsNear,
		type DawarichCandidate,
		type DawarichCandidatesResponse,
		type DawarichDayEntry,
		type DawarichStop
	} from '#lib/dawarich.js';
	import ArrowLeftIcon from '~icons/mdi/chevron-left';
	import ArrowRightIcon from '~icons/mdi/chevron-right';
	import DotsIcon from '~icons/mdi/dots-horizontal';
	import ExpandIcon from '~icons/mdi/arrow-expand-vertical';
	import CollapseIcon from '~icons/mdi/arrow-collapse-vertical';
	import ListIcon from '~icons/mdi/format-list-bulleted';
	import SyncIcon from '~icons/mdi/sync';

	const DEFAULT_RADIUS_M = 250;
	const WIDE_RADIUS_M = 500;

	let stops = $state<DawarichStop[]>([]);
	let loading = $state(true);
	let error = $state('');
	let errorCode = $state('');
	let busyId = $state<string | null>(null);
	let confirmingAll = $state(false);
	let syncing = $state(false);
	let lastSyncedAt = $state<string | null>(null);
	let lastSyncError = $state('');

	/**
	 * Places of the stops opened so far; the queue itself only comes with a guess for each.
	 * Raw, so replaced and never changed in place: tracking thousands of places freezes a phone.
	 */
	let lists = $state.raw<Record<string, DawarichCandidate[]>>({});
	/** Stops waiting for places, and whether the closest ones are already shown. */
	let lookups = $state<Record<string, 'first' | 'rest' | undefined>>({});
	let selected = $state<Record<string, DawarichCandidate | null>>({});
	let guesses = $state<Record<string, DawarichCandidate | null>>({});
	let radii = $state<Record<string, number>>({});
	let queries = $state<Record<string, string>>({});
	let newNames = $state<Record<string, string>>({});
	let ignoreRadii = $state<Record<string, number>>({});
	let duplicates = $state<Record<string, DuplicateOffer>>({});
	let searchTimers: Record<string, ReturnType<typeof setTimeout>> = {};
	let latestLookup: Record<string, number> = {};
	/** Stops whose list holds everything in the circle, not a part of it or a search. */
	let listsWhole: Record<string, boolean> = {};

	// One stop is reviewed at a time; no active stop means the whole queue is shown.
	let activeId = $state<string | null>(null);
	let hoveredKey = $state<string | null>(null);
	/** What else is known per day; a day is read again whenever one of its stops is shown. */
	let days = $state<Record<string, DawarichDayEntry[]>>({});
	let dayFailed = $state(false);
	let latestDayLookup = 0;
	/** An entry of the day the map shows along with the stop, or 'day' for the whole day. */
	let focus = $state<string | null>(null);
	let extra = $state<'new' | 'ignore' | null>(null);
	/** Phones only: the map takes the room of the place list. */
	let mapExpanded = $state(false);

	const activeIndex = $derived(stops.findIndex((s) => s.id === activeId));
	const active = $derived(stops[activeIndex] ?? null);
	const guessCount = $derived(stops.filter((s) => guesses[s.id]).length);

	/** Until its places arrive a stop can already show, and confirm, its guess. */
	function placesOf(stopId: string): DawarichCandidate[] {
		const guess = guesses[stopId];
		return lists[stopId] ?? (guess ? [guess] : []);
	}

	async function loadDay(date: string) {
		const lookup = ++latestDayLookup;
		dayFailed = false;
		try {
			const res = await fetch(`/api/integrations/dawarich/days/${date}`);
			if (!res.ok) throw new Error(`Day request failed: ${res.status}`);
			const data = await res.json();
			if (latestDayLookup === lookup) days[date] = data.entries;
		} catch {
			if (latestDayLookup === lookup) dayFailed = true;
		}
	}

	function openStop(stopId: string | null) {
		const stop = stops.find((s) => s.id === stopId);
		if (stop) loadDay(stop.date);
		// The day can hold a stop queued by a sync since this page loaded.
		else if (stopId) loadStops();
		// Looking at a whole day survives stepping through that day's stops.
		if (focus !== 'day' || stop?.date !== active?.date) focus = null;
		activeId = stopId;
		hoveredKey = null;
		extra = null;
		if (stop) showPlaces(stop.id);
	}

	function step(offset: number) {
		const next = stops[activeIndex + offset];
		if (next) openStop(next.id);
	}

	type DuplicateOffer = {
		id: string;
		name: string;
		distance_m: number | null;
	};

	function applyStop(stop: DawarichStop) {
		// An answer still on its way was asked for before this queue was read.
		latestLookup[stop.id] = (latestLookup[stop.id] ?? 0) + 1;
		delete lookups[stop.id];
		delete listsWhole[stop.id];
		radii[stop.id] = stop.radius_m || DEFAULT_RADIUS_M;
		queries[stop.id] = '';
		ignoreRadii[stop.id] = 100;
		newNames[stop.id] = '';
		delete duplicates[stop.id];
		guesses[stop.id] = stop.guess;
		selected[stop.id] = guesses[stop.id];
	}

	async function loadStops() {
		loading = true;
		error = '';
		errorCode = '';
		try {
			const res = await fetch(`/api/integrations/dawarich/stops?radius=${DEFAULT_RADIUS_M}`);
			const data = await res.json();
			if (!res.ok) {
				error = apiErrorMessage(data, 'Could not load stops from Dawarich.');
				errorCode = data.code || '';
				stops = [];
				return;
			}
			stops = data.stops ?? [];
			lastSyncedAt = data.last_synced_at ?? null;
			lastSyncError = data.last_sync_error ?? '';
			lists = {};
			for (const stop of stops) applyStop(stop);
			if (!stops.some((s) => s.id === activeId)) openStop(stops[0]?.id ?? null);
			else if (active) {
				loadDay(active.date);
				showPlaces(active.id);
			}
		} catch {
			error = 'Could not load stops from Dawarich.';
		} finally {
			loading = false;
		}
	}

	class LookupError extends Error {}

	async function fetchPlaces(
		stopId: string,
		q: string,
		limit?: number
	): Promise<DawarichCandidatesResponse> {
		const params = new URLSearchParams({ radius: String(radii[stopId] || DEFAULT_RADIUS_M) });
		if (q) params.set('q', q);
		if (limit) params.set('limit', String(limit));
		// No slash before the query: SvelteKit would answer with a redirect, one more round trip.
		const res = await fetch(`/api/integrations/dawarich/stops/${stopId}/candidates?${params}`);
		const data = await res.json();
		if (!res.ok) throw new LookupError(apiErrorMessage(data, 'Could not load candidates.'));
		return data;
	}

	function applyGuess(stopId: string, data: DawarichCandidatesResponse) {
		selected[stopId] = nextSelection(selected[stopId], data.candidates, data.guess);
		// "Confirm all" works on the default circle, so the guess shown is that one.
		if (data.radius_m === DEFAULT_RADIUS_M) guesses[stopId] = data.guess;
	}

	async function loadPlaces(stopId: string) {
		// Answers can arrive out of order while typing; only the newest one counts.
		const lookup = (latestLookup[stopId] ?? 0) + 1;
		latestLookup[stopId] = lookup;
		// Read once: a search typed while the second part is on its way is a lookup of its own.
		const q = (queries[stopId] || '').trim();
		const load = (limit?: number) => fetchPlaces(stopId, q, limit);
		// A whole list on screen stays there until its successor is complete.
		const inParts = !q && !listsWhole[stopId];
		lookups[stopId] = 'first';
		try {
			for await (const data of inParts ? placesInParts(load) : [await load()]) {
				if (latestLookup[stopId] !== lookup) return;
				lists = { ...lists, [stopId]: data.candidates };
				listsWhole[stopId] = !q && !data.has_more;
				if (data.has_more) lookups[stopId] = 'rest';
				else if (!q) applyGuess(stopId, data);
			}
		} catch (cause) {
			if (latestLookup[stopId] !== lookup) return;
			addToast(
				'error',
				cause instanceof LookupError ? cause.message : 'Could not load candidates.'
			);
		} finally {
			if (latestLookup[stopId] === lookup) delete lookups[stopId];
		}
	}

	/** Loads the places of a stop being opened, then the next one's so stepping on is instant. */
	async function showPlaces(stopId: string) {
		const missing = (id: string) => !listsWhole[id] && !lookups[id];
		if (missing(stopId)) await loadPlaces(stopId);
		const next = stops[stops.findIndex((s) => s.id === stopId) + 1];
		if (activeId === stopId && next && missing(next.id)) loadPlaces(next.id);
	}

	/** Brings a stop up to date with a place confirmed near it; one not opened yet has only a guess. */
	async function refreshPlaces(stopId: string) {
		if (lists[stopId] || lookups[stopId]) return loadPlaces(stopId);
		try {
			const data = await fetchPlaces(stopId, '', 1);
			// Opened in the meantime: that lookup is newer.
			if (!lists[stopId] && !lookups[stopId]) selected[stopId] = guesses[stopId] = data.guess;
		} catch {
			// The guess made before the confirm is still a fair one.
		}
	}

	function setRadius(stopId: string, radius: number) {
		radii[stopId] = radius;
		loadPlaces(stopId);
	}

	function onQueryInput(stopId: string, value: string) {
		queries[stopId] = value;
		clearTimeout(searchTimers[stopId]);
		searchTimers[stopId] = setTimeout(() => loadPlaces(stopId), 250);
	}

	function removeStop(stopId: string) {
		if (activeId === stopId) openStop(stopAfter(stops, stopId));
		else if (active) loadDay(active.date);
		stops = stops.filter((s) => s.id !== stopId);
	}

	async function postConfirm(
		stop: DawarichStop,
		payload: Record<string, unknown>,
		successMessage: string
	): Promise<boolean> {
		busyId = stop.id;
		try {
			const res = await fetch(`/api/integrations/dawarich/stops/${stop.id}/confirm/`, {
				method: 'POST',
				headers: { 'Content-Type': 'application/json' },
				body: JSON.stringify(payload)
			});
			const data = await res.json();
			if (res.ok) {
				addToast('success', successMessage);
				removeStop(stop.id);
				// A place was just attached to a visit, so the stops near it see a new
				// candidate (and a new visit count). Refresh keeps what the user already
				// typed or picked for those stops.
				if (
					payload.choice === 'location' ||
					payload.choice === 'local' ||
					payload.choice === 'new'
				) {
					for (const other of stopsNear(stops, stop)) {
						await refreshPlaces(other.id);
					}
				}
				return true;
			} else if (res.status === 409 && data.code === 'duplicate_location' && data.duplicate) {
				duplicates[stop.id] = {
					id: data.duplicate.id,
					name: data.duplicate.name,
					distance_m: data.duplicate.distance_m ?? null
				};
			} else {
				addToast('error', apiErrorMessage(data, 'Could not confirm this stop.'));
			}
		} catch {
			addToast('error', 'Could not confirm this stop.');
		} finally {
			busyId = null;
		}
		return false;
	}

	function confirmSelected(stop: DawarichStop) {
		const candidate = selected[stop.id];
		if (!candidate) return;
		postConfirm(stop, candidateChoice(candidate), `Saved visit at ${candidate.name}`);
	}

	function confirmNew(stop: DawarichStop) {
		const name = (newNames[stop.id] || '').trim();
		if (!name) return;
		postConfirm(stop, { choice: 'new', name }, `Created new place “${name}”`);
	}

	function createAnyway(stop: DawarichStop) {
		const name = (newNames[stop.id] || '').trim();
		if (!name) return;
		delete duplicates[stop.id];
		postConfirm(stop, { choice: 'new', name, create_anyway: true }, `Created new place “${name}”`);
	}

	function useDuplicate(stop: DawarichStop, duplicate: DuplicateOffer) {
		delete duplicates[stop.id];
		postConfirm(
			stop,
			{ choice: 'location', location_id: duplicate.id },
			`Saved visit at ${duplicate.name}`
		);
	}

	function skipStop(stop: DawarichStop) {
		postConfirm(stop, { choice: 'skip' }, 'Stop skipped');
	}

	function ignoreSpot(stop: DawarichStop) {
		postConfirm(
			stop,
			{ choice: 'ignore', radius_m: ignoreRadii[stop.id] || 100 },
			'Spot will be ignored from now on'
		);
	}

	async function confirmAll() {
		confirmingAll = true;
		try {
			const res = await fetch('/api/integrations/dawarich/stops/confirm-all/', {
				method: 'POST',
				headers: { 'Content-Type': 'application/json' },
				body: JSON.stringify({ radius: DEFAULT_RADIUS_M })
			});
			const data = await res.json();
			if (res.ok) {
				addToast('success', `Confirmed ${data.confirmed} preselected stop(s)`);
				await loadStops();
			} else {
				addToast('error', apiErrorMessage(data, 'Could not confirm the preselected stops.'));
			}
		} catch {
			addToast('error', 'Could not confirm the preselected stops.');
		} finally {
			confirmingAll = false;
		}
	}

	async function syncNow() {
		syncing = true;
		try {
			const res = await fetch('/api/integrations/dawarich/sync/', {
				method: 'POST',
				headers: { 'Content-Type': 'application/json' },
				body: '{}'
			});
			const data = await res.json();
			if (res.ok) {
				addToast(
					'success',
					`Synced ${data.scanned_points} point(s), ${data.new_stops} new stop(s)`
				);
				await loadStops();
			} else {
				lastSyncError = apiErrorMessage(data, 'Sync failed.');
				addToast('error', lastSyncError);
				await loadStops();
			}
		} catch {
			addToast('error', 'Sync failed.');
		} finally {
			syncing = false;
		}
	}

	function formatSyncTime(value: string | null): string {
		if (!value) return 'Never synced';
		const date = new Date(value);
		if (Number.isNaN(date.getTime())) return 'Never synced';
		const today = date.toDateString() === new Date().toDateString();
		return `Synced ${date.toLocaleString([], {
			...(today ? {} : { month: 'short', day: 'numeric' }),
			hour: 'numeric',
			minute: '2-digit'
		})}`;
	}

	// The navbar's height depends on the screen width; filling exactly what is left under it
	// keeps the page itself from scrolling behind the map.
	let workspaceEl: HTMLDivElement | undefined = $state();
	let workspaceTop = $state(64);

	function measureTop() {
		if (workspaceEl) workspaceTop = workspaceEl.getBoundingClientRect().top + window.scrollY;
	}

	onMount(() => {
		measureTop();
		loadStops();
	});
</script>

<svelte:head>
	<title>Dawarich stops · AdventureLog</title>
</svelte:head>

<svelte:window onresize={measureTop} />

<div
	bind:this={workspaceEl}
	class="flex min-h-[26rem] w-full flex-col md:flex-row"
	style:height="calc(100dvh - {workspaceTop}px)"
>
	{#if stops.length > 0}
		<div
			class="flex min-h-0 min-w-0 flex-col md:order-2 md:h-full md:flex-1 {mapExpanded
				? 'flex-1'
				: active
					? 'h-[46%] shrink-0'
					: 'h-[42%] shrink-0'}"
		>
			<div class="relative min-h-0 flex-1">
				<StopMap
					{stops}
					stop={active}
					candidates={active ? placesOf(active.id) : []}
					selected={active ? selected[active.id] : null}
					radiusM={active ? radii[active.id] : DEFAULT_RADIUS_M}
					dayEntries={active ? (days[active.date] ?? []) : []}
					{focus}
					bind:hoveredKey
					sizeKey={[mapExpanded, active !== null]}
					onselect={(candidate) => active && (selected[active.id] = candidate)}
					onopenstop={openStop}
				/>
				<button
					type="button"
					class="btn btn-sm absolute top-3 left-3 z-20 shadow-md md:hidden"
					onclick={() => (mapExpanded = !mapExpanded)}
				>
					{#if mapExpanded}
						<CollapseIcon class="h-4 w-4" /> Show list
					{:else}
						<ExpandIcon class="h-4 w-4" /> Bigger map
					{/if}
				</button>
			</div>
			{#if active}
				<DayStrip
					date={active.date}
					entries={days[active.date]}
					currentStopId={active.id}
					picks={selected}
					failed={dayFailed}
					bind:focus
					bind:hoveredKey
					onopenstop={openStop}
				/>
			{/if}
		</div>
	{/if}

	<section
		class={[
			'flex min-h-0 flex-col overflow-y-auto border-base-300 bg-base-100',
			stops.length === 0
				? 'flex-1'
				: 'md:w-80 md:shrink-0 md:flex-none md:border-r lg:w-96 xl:w-[26rem]',
			stops.length > 0 && (mapExpanded ? 'shrink-0' : 'flex-1')
		]}
	>
		<header class="flex items-center gap-2 border-b border-base-300 px-4 py-2">
			<div class="min-w-0 flex-1">
				<h1 class="truncate font-bold">Dawarich stops</h1>
				<p class="truncate text-xs text-base-content/70">
					{stops.length > 0 ? `${stops.length} to review · ` : ''}{formatSyncTime(lastSyncedAt)}
				</p>
			</div>
			{#if active}
				<button type="button" class="btn btn-ghost btn-sm" onclick={() => openStop(null)}>
					<ListIcon class="h-4 w-4" /> All stops
				</button>
			{/if}
			<div class="dropdown dropdown-end">
				<button type="button" class="btn btn-ghost btn-sm btn-square" aria-label="More actions">
					{#if syncing}
						<span class="loading loading-spinner loading-xs"></span>
					{:else}
						<DotsIcon class="h-5 w-5" />
					{/if}
				</button>
				<ul
					class="menu dropdown-content z-30 mt-1 w-52 rounded-box border border-base-300 bg-base-100 p-2 shadow-lg"
				>
					<li>
						<button type="button" onclick={syncNow} disabled={syncing || loading}>
							{syncing ? 'Syncing…' : 'Sync now'}
						</button>
					</li>
					<li><button type="button" onclick={loadStops} disabled={loading}>Refresh</button></li>
					<li><a href="/settings">Settings</a></li>
				</ul>
			</div>
		</header>

		{#if lastSyncError}
			<p class="px-4 py-2 text-sm text-error">Last sync error: {lastSyncError}</p>
		{/if}
		{#if error}
			<div class="alert alert-error m-4">
				<span>{error}</span>
				{#if errorCode === 'dawarich.not_connected'}
					<a href="/settings" class="btn btn-sm">Connect Dawarich in Settings</a>
				{/if}
			</div>
		{/if}

		{#if stops.length === 0}
			{#if loading}
				<div class="flex flex-1 items-center justify-center gap-3 p-6">
					<span class="loading loading-spinner loading-md"></span>
					<span>Loading stops…</span>
				</div>
			{:else if !error}
				<div class="flex flex-1 flex-col items-center justify-center gap-4 p-6 text-center">
					<div>
						<p class="text-lg font-medium">No stops to review</p>
						<p class="text-base-content/70">
							New stops will appear here after Dawarich records more points.
						</p>
					</div>
					<button type="button" class="btn btn-primary btn-sm" onclick={syncNow} disabled={syncing}>
						<SyncIcon class="h-4 w-4" />
						{syncing ? 'Syncing…' : 'Sync now'}
					</button>
				</div>
			{/if}
		{:else if active}
			{@const stop = active}
			{@const busy = busyId === stop.id}
			{@const duplicate = duplicates[stop.id]}
			<div class="flex items-center gap-1 px-2 py-2">
				<button
					type="button"
					class="btn btn-ghost btn-sm btn-square"
					aria-label="Previous stop"
					onclick={() => step(-1)}
					disabled={activeIndex === 0}
				>
					<ArrowLeftIcon class="h-6 w-6" />
				</button>
				<div class="min-w-0 flex-1 text-center" aria-live="polite">
					<h2 class="leading-tight font-semibold">{formatStopDate(stop.date)}</h2>
					<p class="text-sm text-base-content/70">
						{formatStopTime(stop.start_at)} – {formatStopTime(stop.end_at)} · {formatDuration(
							stop.duration_seconds
						)}
						<span class="sr-only">, stop {activeIndex + 1} of {stops.length}</span>
					</p>
				</div>
				<button
					type="button"
					class="btn btn-ghost btn-sm btn-square"
					aria-label="Next stop"
					onclick={() => step(1)}
					disabled={activeIndex === stops.length - 1}
				>
					<ArrowRightIcon class="h-6 w-6" />
				</button>
			</div>

			<div class="flex items-center gap-2 px-4 pb-2 {mapExpanded ? 'max-md:hidden' : ''}">
				<input
					type="search"
					class="input input-sm min-w-0 flex-1"
					placeholder="Search any place by name…"
					aria-label="Search any place by name"
					value={queries[stop.id] || ''}
					oninput={(event) => onQueryInput(stop.id, event.currentTarget.value)}
				/>
				<div class="join shrink-0" role="group" aria-label="How far around the stop to look">
					{#each [DEFAULT_RADIUS_M, WIDE_RADIUS_M] as radius (radius)}
						<button
							type="button"
							class="btn btn-sm join-item px-2 {radii[stop.id] === radius
								? 'btn-primary btn-soft'
								: ''}"
							aria-pressed={radii[stop.id] === radius}
							onclick={() => setRadius(stop.id, radius)}
						>
							{radius} m
						</button>
					{/each}
				</div>
			</div>

			<div
				class="flex min-h-32 flex-1 flex-col border-y border-base-300 {mapExpanded
					? 'max-md:hidden'
					: ''}"
			>
				{#key stop.id}
					<CandidateList
						candidates={placesOf(stop.id)}
						selectedKey={selected[stop.id]?.key ?? null}
						guessKey={guesses[stop.id]?.key ?? null}
						loading={lookups[stop.id] === 'first' && lists[stop.id] !== undefined}
						loadingMore={lookups[stop.id] === 'rest' || (!lists[stop.id] && !!lookups[stop.id])}
						bind:hoveredKey
						onselect={(candidate) => (selected[stop.id] = candidate)}
					/>
				{/key}
			</div>

			<footer class="space-y-2 px-4 py-3">
				{#if duplicate}
					<div class="rounded-xl border border-warning/40 bg-warning/10 p-3 text-sm">
						<p>
							You already have <span class="font-medium">{duplicate.name}</span>
							{#if duplicate.distance_m !== null}· {formatDistance(duplicate.distance_m)} away{/if}
						</p>
						<div class="mt-2 flex flex-wrap gap-2">
							<button
								type="button"
								class="btn btn-primary btn-sm"
								onclick={() => useDuplicate(stop, duplicate)}
								disabled={busy}
							>
								Use this place
							</button>
							<button
								type="button"
								class="btn btn-ghost btn-sm"
								onclick={() => createAnyway(stop)}
								disabled={busy}
							>
								Create a new one anyway
							</button>
						</div>
					</div>
				{:else if extra === 'new'}
					<form
						class="flex items-center gap-2"
						onsubmit={(event) => {
							event.preventDefault();
							confirmNew(stop);
						}}
					>
						<!-- svelte-ignore a11y_autofocus -->
						<input
							type="text"
							class="input input-sm min-w-0 flex-1"
							placeholder="Name of the new place"
							aria-label="Name of the new place"
							autofocus
							bind:value={newNames[stop.id]}
						/>
						<button
							type="submit"
							class="btn btn-primary btn-sm"
							disabled={!(newNames[stop.id] || '').trim() || busy}
						>
							Create & confirm
						</button>
					</form>
				{:else if extra === 'ignore'}
					<form
						class="flex flex-wrap items-center gap-2 text-sm"
						onsubmit={(event) => {
							event.preventDefault();
							ignoreSpot(stop);
						}}
					>
						<label class="flex items-center gap-2">
							Never ask within
							<input
								type="number"
								min="25"
								max="2000"
								step="25"
								class="input input-sm w-20"
								bind:value={ignoreRadii[stop.id]}
							/>
							m
						</label>
						<button type="submit" class="btn btn-warning btn-sm ml-auto" disabled={busy}>
							Ignore this spot
						</button>
					</form>
				{/if}

				<div class="flex gap-2">
					<button
						type="button"
						class="btn btn-primary min-w-0 flex-1"
						onclick={() => confirmSelected(stop)}
						disabled={!selected[stop.id] || busy}
					>
						<span class="truncate">
							{busy
								? 'Saving…'
								: selected[stop.id]
									? `Confirm ${selected[stop.id]?.name}`
									: 'Pick a place to confirm'}
						</span>
					</button>
					<button type="button" class="btn" onclick={() => skipStop(stop)} disabled={busy}>
						Skip
					</button>
				</div>
				<div class="flex justify-between">
					<button
						type="button"
						class="btn btn-ghost btn-xs"
						aria-expanded={extra === 'new'}
						onclick={() => (extra = extra === 'new' ? null : 'new')}
					>
						New place here…
					</button>
					<button
						type="button"
						class="btn btn-ghost btn-xs"
						aria-expanded={extra === 'ignore'}
						onclick={() => (extra = extra === 'ignore' ? null : 'ignore')}
					>
						Always ignore this spot…
					</button>
				</div>
			</footer>
		{:else}
			<div class="flex min-h-32 flex-1 flex-col {mapExpanded ? 'max-md:hidden' : ''}">
				<StopQueue {stops} {guesses} bind:hoveredKey onopenstop={openStop} />
			</div>
			{#if guessCount > 0}
				<footer class="border-t border-base-300 px-4 py-3">
					<button
						type="button"
						class="btn btn-primary w-full"
						onclick={confirmAll}
						disabled={confirmingAll || loading}
					>
						{confirmingAll
							? 'Confirming…'
							: guessCount === 1
								? 'Confirm the best guess'
								: `Confirm all ${guessCount} best guesses`}
					</button>
				</footer>
			{/if}
		{/if}
	</section>
</div>
