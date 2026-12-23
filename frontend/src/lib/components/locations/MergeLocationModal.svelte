<script lang="ts">
	import { onMount } from 'svelte';
	import { addToast } from '#lib/toasts.js';
	import { apiErrorMessage } from '#lib/api/index.js';
	import Close from '~icons/mdi/close';
	import CallMerge from '~icons/mdi/call-merge';
	import MapMarker from '~icons/mdi/map-marker';

	type MapPin = {
		id: string;
		name: string;
		latitude: number | null;
		longitude: number | null;
		is_visited: boolean;
	};

	type MergePreview = {
		keep: { id: string; name: string };
		merge: { id: string; name: string };
		visits: number;
		trails: number;
		collections: string[];
		images: number;
		attachments: number;
		itinerary_items: number;
		dawarich_stops: number;
		fills: string[];
	};

	let {
		locationId,
		locationName,
		onClose,
		onMerged
	}: {
		locationId: string;
		locationName: string;
		onClose: () => void;
		onMerged: (keptId: string) => void;
	} = $props();

	let modal: HTMLDialogElement;
	let query = $state('');
	let results = $state<MapPin[]>([]);
	let searching = $state(false);
	let selected = $state<MapPin | null>(null);
	let preview = $state<MergePreview | null>(null);
	let previewLoading = $state(false);
	let merging = $state(false);
	let searchTimer: ReturnType<typeof setTimeout> | undefined;

	let fillLabels: Record<string, string> = {
		address: 'address',
		description: 'description',
		rating: 'rating',
		price: 'price',
		link: 'link',
		tags: 'tags',
		category: 'category',
		coordinates: 'coordinates',
		city: 'city',
		region: 'region',
		country: 'country'
	};

	onMount(() => {
		modal = document.getElementById('merge_location_modal') as HTMLDialogElement;
		modal?.showModal();
		searchPlaces();
		return () => clearTimeout(searchTimer);
	});

	function close() {
		if (merging) return;
		onClose();
		modal?.close();
	}

	async function searchPlaces() {
		searching = true;
		try {
			const params = new URLSearchParams({ limit: '24' });
			const q = query.trim();
			if (q.length >= 2) params.set('q', q);
			const res = await fetch(`/api/locations/suggest/?${params.toString()}`);
			const data = await res.json();
			if (!res.ok) {
				addToast('error', apiErrorMessage(data, 'Could not search your places.'));
				return;
			}
			results = (data.results ?? []).filter((place: MapPin) => place.id !== locationId);
			if (selected && !results.some((place) => place.id === selected?.id)) {
				selectPlace(null);
			}
		} catch {
			addToast('error', 'Could not search your places.');
		} finally {
			searching = false;
		}
	}

	function onQueryInput(value: string) {
		query = value;
		clearTimeout(searchTimer);
		searchTimer = setTimeout(searchPlaces, 250);
	}

	async function selectPlace(place: MapPin | null) {
		selected = place;
		preview = null;
		if (!place) return;
		previewLoading = true;
		try {
			const res = await fetch(
				`/api/locations/${locationId}/merge/preview/?into=${encodeURIComponent(place.id)}`
			);
			const data = await res.json();
			if (!res.ok) {
				addToast('error', apiErrorMessage(data, 'Could not preview this merge.'));
				selected = null;
				return;
			}
			preview = data;
		} catch {
			addToast('error', 'Could not preview this merge.');
			selected = null;
		} finally {
			previewLoading = false;
		}
	}

	async function merge() {
		if (!selected || merging) return;
		merging = true;
		try {
			const res = await fetch(`/api/locations/${locationId}/merge/`, {
				method: 'POST',
				headers: { 'Content-Type': 'application/json' },
				body: JSON.stringify({ into: selected.id })
			});
			const data = await res.json();
			if (!res.ok) {
				addToast('error', apiErrorMessage(data, 'Could not merge this place.'));
				return;
			}
			addToast('success', `Merged “${locationName}” into “${data.name}”`);
			onMerged(data.id);
			modal?.close();
		} catch {
			addToast('error', 'Could not merge this place.');
		} finally {
			merging = false;
		}
	}
</script>

<dialog id="merge_location_modal" class="modal backdrop-blur-xs" onclose={close}>
	<div class="modal-box w-11/12 max-w-xl p-4 sm:p-6 space-y-4">
		<div class="flex items-center justify-between border-b border-base-300 pb-4">
			<div class="flex items-center gap-3">
				<div class="p-2 bg-primary/10 rounded-xl">
					<CallMerge class="w-6 h-6 text-primary" />
				</div>
				<div>
					<h3 class="text-xl font-bold text-primary">Merge “{locationName}”</h3>
					<p class="text-sm text-base-content/60">
						Pick the place to keep — everything from “{locationName}” moves into it.
					</p>
				</div>
			</div>
			<button
				class="btn btn-ghost btn-sm btn-square"
				onclick={close}
				aria-label="Close"
				disabled={merging}
			>
				<Close class="h-5 w-5" />
			</button>
		</div>

		<div class="space-y-3">
			<input
				type="search"
				class="input input-bordered w-full"
				placeholder="Search your places…"
				value={query}
				oninput={(event) => onQueryInput(event.currentTarget.value)}
			/>

			<div class="max-h-64 space-y-1 overflow-y-auto rounded-xl border border-base-200 p-1">
				{#if searching && results.length === 0}
					<div class="p-3 text-sm text-base-content/70">Searching…</div>
				{:else if results.length === 0}
					<div class="p-3 text-sm text-base-content/70">No other places found.</div>
				{:else}
					{#each results as place (place.id)}
						<button
							type="button"
							class="flex w-full items-center gap-3 rounded-lg p-2 text-left transition-colors {selected?.id ===
							place.id
								? 'bg-primary/15 ring-1 ring-primary'
								: 'hover:bg-base-200'}"
							onclick={() => (selected?.id === place.id ? selectPlace(null) : selectPlace(place))}
						>
							<MapMarker class="h-4 w-4 shrink-0 text-base-content/60" />
							<span class="min-w-0 flex-1">
								<span class="font-medium">{place.name}</span>
								{#if place.is_visited}
									<span class="ml-2 badge badge-success badge-xs">Visited</span>
								{/if}
							</span>
						</button>
					{/each}
				{/if}
			</div>

			{#if previewLoading}
				<div class="flex items-center gap-2 text-sm text-base-content/70">
					<span class="loading loading-spinner loading-sm"></span>
					Loading what moves…
				</div>
			{/if}

			{#if preview}
				<div class="rounded-xl border border-base-300 bg-base-200/50 p-3 text-sm space-y-2">
					<p>
						<span class="font-medium">{preview.visits}</span>
						{preview.visits === 1 ? 'visit' : 'visits'} (activities included),
						<span class="font-medium">{preview.trails}</span>
						{preview.trails === 1 ? 'trail' : 'trails'},
						<span class="font-medium">{preview.images}</span>
						{preview.images === 1 ? 'image' : 'images'} and
						<span class="font-medium">{preview.attachments}</span>
						{preview.attachments === 1 ? 'attachment' : 'attachments'} move.
					</p>
					{#if preview.collections.length > 0}
						<p>
							“{preview.keep.name}” joins {preview.collections.join(', ')}.
						</p>
					{/if}
					{#if preview.itinerary_items > 0 || preview.dawarich_stops > 0}
						<p>
							<span class="font-medium">{preview.itinerary_items}</span> trip
							{preview.itinerary_items === 1 ? 'item' : 'items'} and
							<span class="font-medium">{preview.dawarich_stops}</span> Dawarich
							{preview.dawarich_stops === 1 ? 'stop' : 'stops'} move too.
						</p>
					{/if}
					{#if preview.fills.length > 0}
						<p>
							Empty {preview.fills.map((fill) => fillLabels[fill] ?? fill).join(', ')} of “{preview
								.keep.name}” fill from “{preview.merge.name}”; everything it already has stays.
						</p>
					{:else}
						<p>“{preview.keep.name}” keeps all its own details.</p>
					{/if}
					<p class="text-warning">
						“{preview.merge.name}” is deleted once everything has moved. This cannot be undone.
					</p>
				</div>
			{/if}
		</div>

		<div class="modal-action border-t border-base-300 pt-4">
			<button type="button" class="btn btn-ghost" onclick={close} disabled={merging}>Cancel</button>
			<button
				type="button"
				class="btn btn-primary"
				onclick={merge}
				disabled={!selected || !preview || previewLoading || merging}
			>
				{merging ? 'Merging…' : `Merge into “${selected?.name ?? '…'}”`}
			</button>
		</div>
	</div>
</dialog>
