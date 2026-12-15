<script>
	import { moneyStr, int } from '#lib/utils.js';
	import { filters } from '#lib/state.svelte.js';
	let { rows = [] } = $props();

	// Tile cartogram: every state is one equal tile placed roughly where it sits on the map of India,
	// so size never lies (a tiny state is as visible as a huge one) and colour carries the value.
	const pos = {
		Chandigarh: [2, 0, 'CH'], Haryana: [1, 1, 'HR'], Delhi: [2, 1, 'DL'], Rajasthan: [1, 2, 'RJ'], 'Uttar Pradesh': [3, 2, 'UP'], Bihar: [4, 2, 'BR'],
		Assam: [6, 2, 'AS'], Gujarat: [0, 3, 'GJ'], 'Madhya Pradesh': [2, 3, 'MP'], 'West Bengal': [5, 3, 'WB'], Maharashtra: [1, 4, 'MH'],
		Telangana: [3, 4, 'TS'], Karnataka: [2, 5, 'KA'], Kerala: [2, 6, 'KL'], 'Tamil Nadu': [3, 6, 'TN']
	};
	const max = $derived(Math.max(...rows.map((r) => r.revenue), 1));
	const byName = $derived(Object.fromEntries(rows.map((r) => [r.state, r])));
	let hover = $state(null);
	const shade = (v) => { const t = Math.sqrt(v / max); return { bg: `color-mix(in srgb, #4F46E5 ${Math.round(8 + t * 87)}%, white)`, dark: t > 0.45 }; };
	const toggle = (s) => (filters.states = filters.states.includes(s) ? filters.states.filter((x) => x !== s) : [...filters.states, s]);
</script>

<div class="relative">
	<div class="mx-auto grid max-w-[420px] gap-1.5" style="grid-template-columns:repeat(7,1fr)">
		{#each Object.entries(pos) as [name, [c, r, ab]]}
			{@const d = byName[name]}
			{@const s = d ? shade(d.revenue) : { bg: '#F1F5F9', dark: false }}
			<button
				style="grid-column:{c + 1};grid-row:{r + 1};background:{s.bg}"
				class="aspect-square rounded-lg text-[11px] font-semibold ring-offset-1 transition-all duration-200 hover:z-10 hover:scale-110 hover:shadow-lift {s.dark ? 'text-white' : 'text-slate-700'} {filters.states.includes(name) ? 'ring-2 ring-ink' : ''}"
				onmouseenter={() => (hover = name)} onmouseleave={() => (hover = null)} onclick={() => toggle(name)} aria-label={name}>{ab}</button>
		{/each}
	</div>
	<div class="mt-4 flex h-[46px] items-center justify-between rounded-lg bg-slate-50 px-3 text-sm">
		{#if hover && byName[hover]}
			<span class="font-semibold">{hover}</span>
			<span class="num text-slate-600">{moneyStr(byName[hover].revenue)} · {int(byName[hover].orders)} orders · {int(byName[hover].customers)} customers</span>
		{:else}
			<span class="text-muted">Hover a tile · click to filter the whole dashboard</span>
			<span class="flex items-center gap-1.5 text-[11px] text-muted">low <span class="h-2 w-20 rounded-full" style="background:linear-gradient(90deg,#EEF2FF,#4F46E5)"></span> high</span>
		{/if}
	</div>
</div>
