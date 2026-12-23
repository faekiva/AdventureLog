<script lang="ts">
	import { onMount } from 'svelte';
	import { addToast } from '#lib/toasts.js';
	import { apiErrorMessage } from '#lib/api/index.js';
	import StopMap from '#lib/components/dawarich/StopMap.svelte';
	import {
		candidateChoice,
		formatDistance,
		formatDuration,
		formatStopDate,
		formatStopTime,
		nextSelection,
		stopsNear,
		visitBadge,
		type DawarichCandidate,
		type DawarichStop
	} from '#lib/dawarich.js';

	let stops = $state<DawarichStop[]>([]);
	let loading = $state(true);
	let error = $state('');
	let errorCode = $state('');
	let busyId = $state<string | null>(null);
	let confirmingAll = $state(false);
	let loadingId = $state<string | null>(null);
	let syncing = $state(false);
	let lastSyncedAt = $state<string | null>(null);
	let lastSyncError = $state('');

	let lists = $state<Record<string, DawarichCandidate[]>>({});
	let selected = $state<Record<string, DawarichCandidate | null>>({});
	let radii = $state<Record<string, number>>({});
	let queries = $state<Record<string, string>>({});
	let newNames = $state<Record<string, string>>({});
	let ignoreRadii = $state<Record<string, number>>({});
	let duplicates = $state<Record<string, DuplicateOffer>>({});
	let searchTimers: Record<string, ReturnType<typeof setTimeout>> = {};

	type DuplicateOffer = {
		id: string;
		name: string;
		distance_m: number | null;
	};

	function applyStop(stop: DawarichStop) {
		lists[stop.id] = stop.candidates;
		radii[stop.id] = stop.radius_m || 250;
		queries[stop.id] = '';
		ignoreRadii[stop.id] = 100;
		newNames[stop.id] = '';
		delete duplicates[stop.id];
		selected[stop.id] = stop.candidates.find((c) => c.key === stop.preselected_key) ?? null;
	}

	async function loadStops() {
		loading = true;
		error = '';
		errorCode = '';
		try {
			const res = await fetch('/api/integrations/dawarich/stops/?radius=250');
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
			for (const stop of stops) applyStop(stop);
		} catch {
			error = 'Could not load stops from Dawarich.';
		} finally {
			loading = false;
		}
	}

	async function refreshCandidates(stopId: string) {
		const q = (queries[stopId] || '').trim();
		const radius = radii[stopId] || 250;
		const url = `/api/integrations/dawarich/stops/${stopId}/candidates/?radius=${radius}${
			q ? `&q=${encodeURIComponent(q)}` : ''
		}`;
		loadingId = stopId;
		try {
			const res = await fetch(url);
			const data = await res.json();
			if (!res.ok) {
				addToast('error', apiErrorMessage(data, 'Could not load candidates.'));
				return;
			}
			lists[stopId] = data.candidates ?? [];
			if (!q) {
				selected[stopId] = nextSelection(selected[stopId], lists[stopId], data.preselected_key);
			}
		} catch {
			addToast('error', 'Could not load candidates.');
		} finally {
			loadingId = null;
		}
	}

	function widen(stopId: string) {
		radii[stopId] = 500;
		refreshCandidates(stopId);
	}

	function onQueryInput(stopId: string, value: string) {
		queries[stopId] = value;
		clearTimeout(searchTimers[stopId]);
		searchTimers[stopId] = setTimeout(() => refreshCandidates(stopId), 250);
	}

	function removeStop(stopId: string) {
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
						await refreshCandidates(other.id);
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
				body: JSON.stringify({ radius: 250 })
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
		return `Last synced ${date.toLocaleString()}`;
	}

	onMount(loadStops);
</script>

<svelte:head>
	<title>Dawarich stops · AdventureLog</title>
</svelte:head>

<div class="mx-auto max-w-5xl space-y-6 p-4 sm:p-6">
	<div class="flex flex-wrap items-start justify-between gap-4">
		<div>
			<h1 class="text-2xl font-bold">Dawarich stops</h1>
			<p class="text-base-content/70">
				Pick the place for each detected stop. Your choice becomes an AdventureLog visit.
			</p>
		</div>
		<div class="flex flex-wrap gap-2">
			<a href="/settings" class="btn btn-ghost btn-sm">Settings</a>
			<button type="button" class="btn btn-outline btn-sm" onclick={loadStops} disabled={loading}>
				Refresh
			</button>
			<button
				type="button"
				class="btn btn-secondary btn-sm"
				onclick={syncNow}
				disabled={syncing || loading}
			>
				{syncing ? 'Syncing…' : 'Sync now'}
			</button>
			{#if stops.length > 0}
				<button
					type="button"
					class="btn btn-primary btn-sm"
					onclick={confirmAll}
					disabled={confirmingAll || loading}
				>
					{confirmingAll ? 'Confirming…' : 'Confirm all preselected'}
				</button>
			{/if}
		</div>
	</div>

	<div class="flex flex-wrap items-center gap-3 text-sm text-base-content/70">
		<span>{formatSyncTime(lastSyncedAt)}</span>
		{#if lastSyncError}
			<span class="text-error">Last sync error: {lastSyncError}</span>
		{/if}
	</div>

	{#if error}
		<div class="alert alert-error">
			<span>{error}</span>
			{#if errorCode === 'dawarich.not_connected'}
				<a href="/settings" class="btn btn-sm">Connect Dawarich in Settings</a>
			{/if}
		</div>
	{/if}

	{#if loading}
		<div class="flex items-center gap-3 py-10">
			<span class="loading loading-spinner loading-md"></span>
			<span>Reading points from Dawarich and detecting stops…</span>
		</div>
	{:else if !error && stops.length === 0}
		<div class="rounded-2xl border border-base-300 bg-base-100 p-8 text-center">
			<p class="text-lg font-medium">No stops to review</p>
			<p class="text-base-content/70">
				New stops will appear here after Dawarich records more points.
			</p>
		</div>
	{/if}

	<div class="space-y-4">
		{#each stops as stop (stop.id)}
			{@const candidates = lists[stop.id] ?? stop.candidates}
			<article class="rounded-2xl border border-base-300 bg-base-100 p-4 shadow-sm">
				<header
					class="flex flex-wrap items-baseline justify-between gap-2 border-b border-base-200 pb-3"
				>
					<div>
						<h2 class="text-lg font-semibold">{formatStopDate(stop.date)}</h2>
						<p class="text-sm text-base-content/70">
							Arrived {formatStopTime(stop.start_at)} · left {formatStopTime(stop.end_at)} · stayed {formatDuration(
								stop.duration_seconds
							)}
						</p>
					</div>
					<span class="text-xs text-base-content/60">
						{stop.latitude.toFixed(5)}, {stop.longitude.toFixed(5)}
					</span>
				</header>

				<div class="mt-4 grid gap-4 md:grid-cols-[minmax(0,1fr)_190px]">
					<div class="min-w-0 space-y-3">
						<!-- Picker -->
						<div class="flex flex-wrap items-center gap-2">
							<input
								type="search"
								class="input input-bordered input-sm flex-1 min-w-40"
								placeholder="Search any place by name…"
								value={queries[stop.id] || ''}
								oninput={(event) => onQueryInput(stop.id, event.currentTarget.value)}
							/>
							{#if (radii[stop.id] || 250) === 250}
								<button type="button" class="btn btn-ghost btn-sm" onclick={() => widen(stop.id)}>
									Widen to 500 m
								</button>
							{:else}
								<button
									type="button"
									class="btn btn-ghost btn-sm"
									onclick={() => {
										radii[stop.id] = 250;
										refreshCandidates(stop.id);
									}}
								>
									Show 250 m
								</button>
							{/if}
						</div>

						<div class="max-h-72 space-y-1 overflow-y-auto rounded-xl border border-base-200 p-1">
							{#if loadingId === stop.id}
								<div class="p-3 text-sm text-base-content/70">Looking up places…</div>
							{:else if candidates.length === 0}
								<div class="p-3 text-sm text-base-content/70">
									No places found nearby. Search by name or create a new place below.
								</div>
							{:else}
								{#each candidates as candidate (candidate.key)}
									{@const isSelected = selected[stop.id]?.key === candidate.key}
									<button
										type="button"
										class="flex w-full items-start gap-3 rounded-lg p-2 text-left transition-colors {isSelected
											? 'bg-primary/15 ring-1 ring-primary'
											: 'hover:bg-base-200'}"
										onclick={() => (selected[stop.id] = candidate)}
									>
										<span
											class="mt-1 grid h-4 w-4 shrink-0 place-items-center rounded-full border {isSelected
												? 'border-primary bg-primary text-primary-content'
												: 'border-base-300'}"
										>
											{#if isSelected}<span class="text-[9px]">✓</span>{/if}
										</span>
										<span class="min-w-0 flex-1">
											<span class="flex flex-wrap items-center gap-2">
												<span class="font-medium">{candidate.name}</span>
												{#if candidate.key === stop.preselected_key}
													<span class="badge badge-success badge-xs">Best guess</span>
												{/if}
												{#if visitBadge(candidate)}
													<span class="badge badge-info badge-xs">{visitBadge(candidate)}</span>
												{/if}
											</span>
											<span
												class="mt-0.5 flex flex-wrap items-center gap-2 text-xs text-base-content/70"
											>
												<span>{formatDistance(candidate.distance_m)}</span>
												{#if candidate.category}<span>· {candidate.category}</span>{/if}
												{#if candidate.address}<span class="truncate">· {candidate.address}</span
													>{/if}
											</span>
										</span>
									</button>
								{/each}
							{/if}
						</div>

						<!-- Confirm / skip / new place / ignore -->
						<div class="flex flex-wrap items-center gap-2">
							<button
								type="button"
								class="btn btn-primary btn-sm"
								onclick={() => confirmSelected(stop)}
								disabled={!selected[stop.id] || busyId === stop.id}
							>
								{busyId === stop.id
									? 'Saving…'
									: `Confirm ${selected[stop.id]?.name ?? 'selection'}`}
							</button>
							<button
								type="button"
								class="btn btn-ghost btn-sm"
								onclick={() => skipStop(stop)}
								disabled={busyId === stop.id}
							>
								Skip
							</button>
						</div>

						<div class="divider my-1 text-xs text-base-content/50">or</div>

						<div class="flex flex-wrap items-center gap-2">
							<input
								type="text"
								class="input input-bordered input-sm min-w-44 flex-1"
								placeholder="New place name at this stop"
								bind:value={newNames[stop.id]}
							/>
							<button
								type="button"
								class="btn btn-outline btn-sm"
								onclick={() => confirmNew(stop)}
								disabled={!(newNames[stop.id] || '').trim() || busyId === stop.id}
							>
								Create & confirm
							</button>
						</div>

						{#if duplicates[stop.id]}
							{@const duplicate = duplicates[stop.id]}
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
										disabled={busyId === stop.id}
									>
										Use this place
									</button>
									<button
										type="button"
										class="btn btn-ghost btn-sm"
										onclick={() => createAnyway(stop)}
										disabled={busyId === stop.id}
									>
										Create a new one anyway
									</button>
								</div>
							</div>
						{/if}

						<div class="flex flex-wrap items-center gap-2 text-sm">
							<span class="text-base-content/70">Always ignore this spot within</span>
							<input
								type="number"
								min="25"
								max="2000"
								step="25"
								class="input input-bordered input-sm w-24"
								bind:value={ignoreRadii[stop.id]}
							/>
							<span class="text-base-content/70">m</span>
							<button
								type="button"
								class="btn btn-ghost btn-sm text-warning"
								onclick={() => ignoreSpot(stop)}
								disabled={busyId === stop.id}
							>
								Always ignore this spot
							</button>
						</div>
					</div>

					<div>
						<StopMap
							latitude={stop.latitude}
							longitude={stop.longitude}
							{candidates}
							selectedKey={selected[stop.id]?.key ?? null}
						/>
					</div>
				</div>
			</article>
		{/each}
	</div>
</div>
