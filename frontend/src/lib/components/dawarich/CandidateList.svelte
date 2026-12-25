<script lang="ts">
	import { tick, untrack } from 'svelte';
	import { formatDistance, visitBadge, type DawarichCandidate } from '#lib/dawarich.js';

	interface Props {
		candidates: DawarichCandidate[];
		selectedKey?: string | null;
		guessKey?: string | null;
		/** Candidate under the pointer, shared with the map. */
		hoveredKey?: string | null;
		loading?: boolean;
		/** The places shown are only the first of them. */
		loadingMore?: boolean;
		onselect?: (candidate: DawarichCandidate) => void;
	}

	let {
		candidates,
		selectedKey = null,
		guessKey = null,
		hoveredKey = $bindable(null),
		loading = false,
		loadingMore = false,
		onselect
	}: Props = $props();

	// A circle in Tokyo holds thousands of places. Drawing them all at once freezes the page, so
	// rows are added as the end of the list comes near.
	const ROWS_PER_STEP = 100;

	let listEl: HTMLDivElement | undefined = $state();
	let rowCount = $state(ROWS_PER_STEP);
	const rows = $derived(candidates.slice(0, rowCount));

	function addRowsNearEnd() {
		if (!listEl || rowCount >= candidates.length) return;
		const below = listEl.scrollHeight - listEl.scrollTop - listEl.clientHeight;
		if (below < 2 * listEl.clientHeight) rowCount += ROWS_PER_STEP;
	}

	// Nearby places come with the everyday ones last; a name search mixes them, so gets no heading.
	let firstEveryday = $derived(candidates.findIndex((c) => c.everyday));
	let everydayLast = $derived(
		firstEveryday > 0 && candidates.slice(firstEveryday).every((c) => c.everyday)
	);

	// A place picked on the map, or guessed for a new stop, is brought into view in the list, but
	// not again when the rest of the places arrive after the user has scrolled away from it.
	// Only the list scrolls: scrollIntoView would also move the page behind it.
	let shownKey: string | null = null;
	let shownTop = 0;

	$effect(() => {
		const index = candidates.findIndex((c) => c.key === selectedKey);
		if (index === -1) {
			shownKey = null;
			return;
		}
		if (selectedKey === shownKey && listEl && listEl.scrollTop !== shownTop) return;
		if (index >= untrack(() => rowCount)) rowCount = index + ROWS_PER_STEP;
		shownKey = selectedKey;
		tick().then(() => scrollToRow(selectedKey));
	});

	function scrollToRow(key: string | null) {
		const row = key && listEl?.querySelector<HTMLElement>(`[data-key="${CSS.escape(key)}"]`);
		if (!row || !listEl) return;
		const top = row.offsetTop;
		const bottom = top + row.offsetHeight;
		if (top < listEl.scrollTop) listEl.scrollTop = top;
		else if (bottom > listEl.scrollTop + listEl.clientHeight) {
			listEl.scrollTop = bottom - listEl.clientHeight;
		}
		shownTop = listEl.scrollTop;
	}
</script>

<div
	bind:this={listEl}
	class="relative space-y-0.5 overflow-y-auto p-2 transition-opacity {loading ? 'opacity-50' : ''}"
	role="group"
	aria-label="Places near this stop"
	aria-busy={loading || loadingMore}
	onscroll={addRowsNearEnd}
>
	{#if candidates.length === 0}
		<p class="p-3 text-sm text-base-content/70">
			{loading || loadingMore
				? 'Looking up places…'
				: 'No places found. Search by name, widen the circle, or add a new place below.'}
		</p>
	{/if}
	{#each rows as candidate, index (candidate.key)}
		{@const isSelected = selectedKey === candidate.key}
		{@const badge = visitBadge(candidate)}
		{#if everydayLast && index === firstEveryday}
			<p class="px-3 pt-3 pb-1 text-xs font-semibold text-base-content/60">
				Everyday places: offices, clinics, errands
			</p>
		{/if}
		<button
			type="button"
			data-key={candidate.key}
			aria-pressed={isSelected}
			class="flex w-full items-start gap-3 rounded-lg px-3 py-2 text-left {isSelected
				? 'bg-primary/15 ring-1 ring-primary ring-inset'
				: hoveredKey === candidate.key
					? 'bg-base-200'
					: ''}"
			onclick={() => onselect?.(candidate)}
			onmouseenter={() => (hoveredKey = candidate.key)}
			onmouseleave={() => (hoveredKey = null)}
		>
			<span class="min-w-0 flex-1">
				<span class="flex flex-wrap items-center gap-x-2 gap-y-1">
					<span class="font-medium">{candidate.name}</span>
					{#if candidate.key === guessKey}
						<span class="badge badge-success badge-xs">Best guess</span>
					{/if}
					{#if badge}
						<span class="badge badge-info badge-xs">{badge}</span>
					{/if}
				</span>
				<span class="block truncate text-xs text-base-content/70">
					{[candidate.category, candidate.address].filter(Boolean).join(' · ')}
				</span>
			</span>
			<span class="shrink-0 pt-0.5 text-xs text-base-content/70 tabular-nums">
				{formatDistance(candidate.distance_m)}
			</span>
		</button>
	{/each}
	{#if loadingMore && candidates.length > 0}
		<p class="px-3 py-2 text-xs text-base-content/60">Looking up more places…</p>
	{/if}
</div>
