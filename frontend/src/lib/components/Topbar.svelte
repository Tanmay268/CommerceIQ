<script>
	import { page } from '$app/state';
	import { Search, X, Menu } from 'lucide-svelte';
	import MultiSelect from './MultiSelect.svelte';
	import { filters, setPreset, activeFilterCount, resetFilters } from '#lib/state.svelte.js';
	let { onpalette, onmenu } = $props();
	const presets = [['all', 'All time'], ['6m', '6M'], ['90d', '90D'], ['30d', '30D']];
	const titles = { '/': 'Overview', '/customers': 'Customers', '/products': 'Products', '/marketing': 'Marketing', '/anomalies': 'Anomaly Watch', '/ask': 'Ask CommerceIQ', '/insights': 'Insights' };
	const showFilters = $derived(!['/ask', '/insights', '/anomalies'].includes(page.url.pathname));
</script>

<header class="sticky top-0 z-20 border-b border-line bg-canvas/85 backdrop-blur-md">
	<div class="mx-auto flex min-h-14 max-w-[1320px] flex-wrap items-center gap-x-3 gap-y-2 px-4 py-2 sm:px-5 lg:px-8">
		<button class="grid size-9 place-items-center rounded-lg border border-line bg-white text-slate-600 lg:hidden" aria-label="Open menu" onclick={onmenu}><Menu size={18} /></button>
		<div class="mr-2 hidden text-sm text-muted sm:block">CommerceIQ <span class="mx-1 text-slate-300">/</span> <span class="font-medium text-ink">{titles[page.url.pathname] ?? ''}</span></div>
		<div class="ml-auto flex max-w-full items-center gap-2 overflow-x-auto py-0.5 [scrollbar-width:none] max-sm:order-last max-sm:ml-0 max-sm:w-full">
			{#if showFilters && filters.meta}
				<div class="flex shrink-0 rounded-lg border border-line bg-white p-0.5">
					{#each presets as [k, l]}
						<button class="rounded-md px-2.5 py-1 text-[12px] font-medium transition-colors {filters.preset === k ? 'bg-brand text-white shadow-sm' : 'text-slate-600 hover:text-ink'}" onclick={() => setPreset(k)}>{l}</button>
					{/each}
				</div>
				<MultiSelect label="State" options={filters.meta.states} bind:selected={filters.states} />
				<MultiSelect label="Category" options={filters.meta.categories} bind:selected={filters.categories} />
				{#if activeFilterCount()}<button class="flex items-center gap-1 text-xs text-muted hover:text-ink" onclick={resetFilters}><X size={13} />Reset</button>{/if}
			{/if}
			<button class="ml-auto flex h-9 shrink-0 items-center gap-2 rounded-lg border border-line bg-white pl-2.5 pr-2 text-[13px] text-slate-500 transition-colors hover:border-slate-300" onclick={onpalette}>
				<Search size={14} /> <span class="hidden md:inline">Search or jump to…</span>
				<kbd class="hidden rounded border border-line bg-slate-50 px-1.5 text-[11px] sm:inline">Ctrl K</kbd>
			</button>
		</div>
	</div>
</header>
