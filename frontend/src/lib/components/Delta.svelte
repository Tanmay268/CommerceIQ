<script>
	import { TrendingUp, TrendingDown, Minus } from 'lucide-svelte';
	let { value = null, invert = false, suffix = ' vs prev. month' } = $props();
	const good = $derived(value == null ? null : invert ? value < 0 : value > 0);
</script>

{#if value == null}
	<span class="text-xs text-muted">—</span>
{:else}
	<span class="inline-flex items-center gap-1 text-xs font-medium num">
		<span class="inline-flex items-center gap-0.5 rounded-md px-1.5 py-0.5 {Math.abs(value) < 0.05 ? 'bg-slate-100 text-slate-600' : good ? 'bg-emerald-50 text-emerald-700' : 'bg-red-50 text-red-700'}">
			{#if Math.abs(value) < 0.05}<Minus size={12} />{:else if value > 0}<TrendingUp size={12} />{:else}<TrendingDown size={12} />{/if}
			{Math.abs(value).toFixed(1)}%
		</span>
		<span class="font-normal text-muted">{suffix}</span>
	</span>
{/if}
