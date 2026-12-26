import { addMessages, init } from 'svelte-i18n';
import { afterEach, beforeAll, describe, expect, it, vi } from 'vitest';
import { page } from 'vitest/browser';
import { render } from 'vitest-browser-svelte';
import en from '../../../locales/en.json';
import '../../../app.css';
import MapSearchBar from './MapSearchBar.svelte';

type Answer = { results: { name: string; display_name: string }[]; next_step: number | null };

const place = (name: string, i = 0) => ({
	name,
	display_name: `${i} N Clark St, Chicago, IL`,
	lat: 41.94 + i / 1000,
	lon: -87.65
});

/** A server that answers each request when told to, in any order. */
function fakeServer(answers: Record<string, Answer | Promise<Answer>>) {
	const asked: string[] = [];
	vi.stubGlobal('fetch', async (input: string) => {
		const url = new URL(input, 'http://x');
		const key = url.pathname.includes('search-outward')
			? `${url.searchParams.get('q')}#${url.searchParams.get('step')}`
			: `providers:${url.searchParams.get('q')}`;
		asked.push(key);
		return { ok: true, json: async () => answers[key] };
	});
	return asked;
}

async function search(text: string) {
	await page.getByRole('textbox').fill(text);
}

function names() {
	return [...document.querySelectorAll('[role=listbox] .font-medium')].map((n) => n.textContent);
}

function mount() {
	return render(MapSearchBar, {
		mode: 'places',
		near: { lat: 41.94, lng: -87.65 },
		getView: () => [-87.66, 41.93, -87.64, 41.95]
	});
}

beforeAll(async () => {
	addMessages('en', en as never);
	await init({ fallbackLocale: 'en', initialLocale: 'en' });
});
afterEach(() => vi.unstubAllGlobals());

describe('searching places from the map', () => {
	it('shows what is in view at once and adds farther places below it', async () => {
		// Given a second area that takes its time
		let answerFar!: (answer: Answer) => void;
		fakeServer({
			'escape#0': { results: [place('The Quandary Escape Rooms')], next_step: 1 },
			'escape#1': new Promise<Answer>((resolve) => (answerFar = resolve))
		});
		mount();

		// When "escape" is typed, then the one in view is already there while the rest is searched
		await search('escape');
		await expect.poll(names).toEqual(['The Quandary Escape Rooms']);

		// And the farther one lands under it
		answerFar({ results: [place('Escape', 1)], next_step: null });
		await expect.poll(names).toEqual(['The Quandary Escape Rooms', 'Escape']);
	});

	it('is one list that only scrolls up and down', async () => {
		fakeServer({
			'escape#0': {
				results: Array.from({ length: 20 }, (_, i) =>
					place(`Escape Room Number ${i} `.repeat(4), i)
				),
				next_step: null
			}
		});
		mount();
		await search('escape');
		await expect.poll(() => names().length).toBe(20);

		const list = page.getByRole('listbox').element();
		expect(list.scrollHeight).toBeGreaterThan(list.clientHeight);
		expect(list.scrollWidth).toBe(list.clientWidth);
		const lefts = [...list.children].map((row) => row.getBoundingClientRect().left);
		expect(new Set(lefts).size).toBe(1);
	});

	it('never lets a slow answer replace a newer one', async () => {
		let answerOld!: (answer: Answer) => void;
		fakeServer({
			'esc#0': new Promise<Answer>((resolve) => (answerOld = resolve)),
			'coffee#0': { results: [place('Coffee Lab')], next_step: null }
		});
		mount();
		await search('esc');
		await new Promise((r) => setTimeout(r, 300));
		await search('coffee');
		await expect.poll(names).toEqual(['Coffee Lab']);

		answerOld({ results: [place('Escape')], next_step: null });
		await new Promise((r) => setTimeout(r, 50));

		expect(names()).toEqual(['Coffee Lab']);
	});

	it('stops at a full list and goes farther when asked', async () => {
		const asked = fakeServer({
			'coffee#0': {
				results: Array.from({ length: 20 }, (_, i) => place(`Near ${i}`, i)),
				next_step: 1
			},
			'coffee#1': { results: [place('Farther', 99)], next_step: null }
		});
		mount();
		await search('coffee');
		await expect.poll(() => names().length).toBe(20);
		expect(asked).toEqual(['coffee#0']);

		await page.getByRole('button', { name: 'Search farther away' }).click();

		await expect.poll(() => names().at(-1)).toBe('Farther');
	});

	it('asks the map providers when the dataset has nothing', async () => {
		fakeServer({
			'eiffel#0': { results: [], next_step: null },
			'providers:eiffel': { results: [place('Tour Eiffel')], next_step: null }
		});
		mount();
		await search('eiffel');

		await expect.poll(names).toEqual(['Tour Eiffel']);
	});
});
