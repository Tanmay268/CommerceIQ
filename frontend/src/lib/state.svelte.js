/** Global filter state shared by every page. Pages read it inside $effect, so they refetch when it changes. */
export const filters = $state({ preset: 'all', from: null, to: null, states: [], categories: [], meta: null });

export function queryString(extra = {}) {
	const p = new URLSearchParams();
	if (filters.from && filters.to) { p.set('date_from', filters.from); p.set('date_to', filters.to); }
	filters.states.forEach((s) => p.append('state', s));
	filters.categories.forEach((c) => p.append('category', c));
	Object.entries(extra).forEach(([k, v]) => p.set(k, v));
	const s = p.toString();
	return s ? '?' + s : '';
}

export function setPreset(preset) {
	const m = filters.meta;
	filters.preset = preset;
	if (!m || preset === 'all') { filters.from = filters.to = null; return; }
	const end = new Date(m.max_date + 'T00:00:00');
	const days = { '30d': 30, '90d': 90, '6m': 182 }[preset];
	const start = new Date(end); start.setDate(start.getDate() - days + 1);
	filters.from = start.toISOString().slice(0, 10);
	filters.to = m.max_date;
}
export const activeFilterCount = () => filters.states.length + filters.categories.length + (filters.preset !== 'all' ? 1 : 0);
export function resetFilters() { filters.preset = 'all'; filters.from = filters.to = null; filters.states = []; filters.categories = []; }

import { get } from './api.js';
/** Reactive fetch: refetches whenever anything read inside `path()` changes; keeps the old data on screen while refreshing. */
export function resource(path) {
	const r = $state({ data: null, loading: true, error: null });
	$effect(() => {
		const url = path();
		const ac = new AbortController();
		r.loading = true;
		get(url, ac.signal)
			.then((d) => { r.data = d; r.error = null; })
			.catch((e) => { if (e.name !== 'AbortError') r.error = e.message; })
			.finally(() => { if (!ac.signal.aborted) r.loading = false; });
		return () => ac.abort();
	});
	return r;
}
