<script lang="ts">
	import {
		dayEntryName,
		dayGapSeconds,
		formatDayEntryTime,
		formatDuration,
		type DawarichCandidate,
		type DawarichDayEntry
	} from '#lib/dawarich.js';
	import CheckIcon from '~icons/mdi/check-circle';
	import PendingIcon from '~icons/mdi/help-circle';
	import SkippedIcon from '~icons/mdi/minus-circle-outline';
	import MapIcon from '~icons/mdi/map-marker-path';

	interface Props {
		date: string;
		/** Undefined until the day has loaded. */
		entries: DawarichDayEntry[] | undefined;
		currentStopId: string;
		/** What is picked for each stop still to review, so those cards can carry a name. */
		picks: Record<string, DawarichCandidate | null>;
		failed?: boolean;
		/** The entry the map is showing next to the stop, or 'day' for all of them. */
		focus?: string | null;
		/** Entry under the pointer, shared with the map. */
		hoveredKey?: string | null;
		onopenstop?: (stopId: string) => void;
	}

	let {
		date,
		entries,
		currentStopId,
		picks,
		failed = false,
		focus = $bindable(null),
		hoveredKey = $bindable(null),
		onopenstop
	}: Props = $props();

	let stripEl: HTMLOListElement | undefined = $state();

	// Keep the stop under review in the middle, with what came before and after on either side.
	$effect(() => {
		void entries;
		const card = stripEl?.querySelector<HTMLElement>(`[data-stop="${CSS.escape(currentStopId)}"]`);
		if (!stripEl || !card) return;
		stripEl.scrollLeft = card.offsetLeft - (stripEl.clientWidth - card.offsetWidth) / 2;
	});

	function choose(entry: DawarichDayEntry) {
		if (entry.stop_id === currentStopId) focus = null;
		else if (entry.status === 'pending' && entry.stop_id) onopenstop?.(entry.stop_id);
		else if (entry.latitude !== null) focus = focus === entry.key ? null : entry.key;
	}
</script>

<div class="flex h-15 items-stretch border-t border-base-300 bg-base-100">
	{#if entries && entries.length > 1}
		<button
			type="button"
			class="flex shrink-0 cursor-pointer flex-col items-center justify-center gap-0.5 border-r border-base-300 px-3 text-xs font-semibold {focus ===
			'day'
				? 'bg-primary text-primary-content'
				: 'hover:bg-base-200'}"
			aria-pressed={focus === 'day'}
			onclick={() => (focus = focus === 'day' ? null : 'day')}
		>
			<MapIcon class="h-5 w-5" />
			Whole day
		</button>
	{/if}
	{#if !entries}
		<p class="self-center px-4 text-sm text-base-content/70">
			{failed ? 'Could not load the rest of this day.' : 'Loading the rest of this day…'}
		</p>
	{:else}
		<ol
			bind:this={stripEl}
			class="relative flex min-w-0 flex-1 items-center overflow-x-auto px-2 [scrollbar-width:thin]"
			aria-label="What is known about this day"
		>
			{#each entries as entry, index (entry.key)}
				{@const current = entry.stop_id === currentStopId}
				{@const gap = index > 0 ? dayGapSeconds(entries[index - 1], entry) : 0}
				{#if gap > 0}
					<li class="shrink-0 px-1.5 text-[11px] text-base-content/60 tabular-nums">
						<span class="sr-only">Gap of</span>
						{formatDuration(gap)}
					</li>
				{/if}
				<li class="shrink-0 px-0.5" data-stop={entry.stop_id}>
					<button
						type="button"
						class="flex max-w-56 cursor-pointer items-center gap-2 rounded-lg px-2.5 py-1 text-left {current
							? 'bg-primary/15 ring-1 ring-primary ring-inset'
							: focus === entry.key || hoveredKey === entry.key
								? 'bg-base-200'
								: ''}"
						aria-current={current ? 'step' : undefined}
						onclick={() => choose(entry)}
						onmouseenter={() => (hoveredKey = entry.key)}
						onmouseleave={() => (hoveredKey = null)}
					>
						{#if entry.status === 'visited'}
							<CheckIcon class="h-4 w-4 shrink-0 text-primary" />
						{:else if entry.status === 'pending'}
							<PendingIcon class="h-4 w-4 shrink-0 text-red-500" />
						{:else}
							<SkippedIcon class="h-4 w-4 shrink-0 text-base-content/50" />
						{/if}
						<span class="min-w-0">
							<span
								class="block truncate text-sm font-medium {entry.status === 'skipped' ||
								entry.status === 'ignored'
									? 'text-base-content/70'
									: ''}"
							>
								{dayEntryName(entry, picks)}
								{#if entry.status === 'pending'}<span class="sr-only">, to review</span>{/if}
							</span>
							<span class="block truncate text-xs text-base-content/70 tabular-nums">
								{formatDayEntryTime(entry, date)}
							</span>
						</span>
					</button>
				</li>
			{/each}
			{#if entries.length === 1}
				<li class="shrink-0 px-3 text-sm text-base-content/70">Nothing else known on this day</li>
			{/if}
		</ol>
	{/if}
</div>
