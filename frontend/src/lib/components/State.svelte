<script>
	import { SearchX, TriangleAlert } from 'lucide-svelte';
	let { loading = false, error = null, empty = false, rows = 3, children } = $props();
</script>

{#if error}
	<div class="card flex items-start gap-3 border-red-200 bg-red-50/50 p-5">
		<TriangleAlert class="mt-0.5 text-red-500" size={18} />
		<div><p class="text-sm font-semibold text-ink">Couldn't load this view</p><p class="mt-0.5 text-sm text-slate-600">{error}</p>
			<p class="mt-2 text-xs text-muted">Is the API running? <code class="rounded bg-white px-1 py-0.5">uvicorn api.main:app --port 8000</code></p></div>
	</div>
{:else if loading}
	<div class="grid gap-4">
		<div class="grid grid-cols-2 gap-4 lg:grid-cols-6">{#each Array(6) as _}<div class="skeleton h-[118px]"></div>{/each}</div>
		{#each Array(rows) as _}<div class="skeleton h-72"></div>{/each}
	</div>
{:else if empty}
	<div class="card flex flex-col items-center py-20 text-center"><SearchX class="text-slate-300" size={36} /><p class="mt-3 font-semibold">No data for these filters</p><p class="text-sm text-muted">Widen the date range or clear a filter.</p></div>
{:else}
	{@render children?.()}
{/if}
