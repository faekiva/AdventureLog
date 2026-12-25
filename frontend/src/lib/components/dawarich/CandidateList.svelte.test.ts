import { describe, expect, it } from 'vitest';
import { page } from 'vitest/browser';
import { render } from 'vitest-browser-svelte';
import type { DawarichCandidate } from '#lib/dawarich.js';
import CandidateList from './CandidateList.svelte';

const place = (index: number): DawarichCandidate => ({
	key: `local:${index}`,
	source: 'local',
	id: `${index}`,
	name: `Place number ${index}`,
	latitude: 35.67,
	longitude: 139.76,
	distance_m: index / 10,
	visit_count: 0,
	last_visited_at: null
});
const places = (count: number) => Array.from({ length: count }, (_, i) => place(i));

const list = () => page.getByRole('group').element() as HTMLElement;
const rowCount = () => list().querySelectorAll('button').length;

/** The app's stylesheet is not loaded here; the list needs a height to scroll in. */
function giveHeight() {
	Object.assign(list().style, { position: 'relative', height: '300px', overflowY: 'auto' });
}

function isInView(key: string) {
	const row = list().querySelector(`[data-key="${key}"]`)?.getBoundingClientRect();
	if (!row) return false;
	const box = list().getBoundingClientRect();
	return row.top >= box.top - 1 && row.bottom <= box.bottom + 1;
}

async function scrollToEnd() {
	list().scrollTop = list().scrollHeight;
	await new Promise((resolve) => setTimeout(resolve, 50));
}

describe('the places of a stop in a dense city', () => {
	it('draws the first places, and the others as the user scrolls to them', async () => {
		await render(CandidateList, { candidates: places(250) });
		giveHeight();
		expect(rowCount()).toBeLessThan(250);

		for (let i = 0; i < 5; i++) await scrollToEnd();

		expect(rowCount()).toBe(250);
		expect(isInView('local:249')).toBe(true);
	});

	it('brings a place picked on the map into view however far down it is', async () => {
		const { rerender } = await render(CandidateList, { candidates: places(3000) });
		giveHeight();

		await rerender({ selectedKey: 'local:2500' });

		await expect.poll(() => isInView('local:2500')).toBe(true);
	});

	it('leaves the user where they scrolled when the rest of the places arrive', async () => {
		// Given a first part whose guess is at the top, and a user who scrolled down
		const { rerender } = await render(CandidateList, {
			candidates: places(80),
			selectedKey: 'local:0',
			loadingMore: true
		});
		giveHeight();
		await expect.element(page.getByText('Looking up more places…')).toBeInTheDocument();
		await scrollToEnd();
		const scrolledTo = list().scrollTop;

		// When every place is there
		await rerender({ candidates: places(3000), loadingMore: false });
		await new Promise((resolve) => setTimeout(resolve, 50));

		expect(list().scrollTop).toBe(scrolledTo);
	});

	it('follows the guess when the places around it arrive', async () => {
		// Given only the guess
		const { rerender } = await render(CandidateList, {
			candidates: [place(60)],
			selectedKey: 'local:60'
		});
		giveHeight();

		await rerender({ candidates: places(200) });

		await expect.poll(() => isInView('local:60')).toBe(true);
	});
});
