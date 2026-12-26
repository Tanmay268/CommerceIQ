<script>
	import { resource } from '#lib/state.svelte.js';
	import { esc } from '#lib/utils.js';
	import PageHeader from '#lib/components/PageHeader.svelte';
	import State from '#lib/components/State.svelte';
	import { ArrowRight } from 'lucide-svelte';
	const res = resource(() => '/api/insights');
	const items = $derived(res.data?.items ?? []);
	const md = (t) => esc(t).replace(/\*\*(.+?)\*\*/g, '<b class="text-ink">$1</b>').replace(/`(.+?)`/g, '<code class="rounded bg-slate-100 px-1">$1</code>');
</script>

<svelte:head><title>Insights · CommerceIQ</title></svelte:head>
<PageHeader eyebrow="Insights" title="What the data says to do next">
	Findings and recommendations computed directly from the database. A recommendation only appears when the evidence supports it.
</PageHeader>

<State loading={res.loading && !res.data} error={res.error} empty={!res.loading && !items.length} rows={2}>
	<div class="grid gap-4 lg:grid-cols-2">
		{#each items as it, i}
			<article class="card group animate-fade-up flex flex-col p-6 transition-all hover:-translate-y-0.5 hover:shadow-lift" style="animation-delay:{i * 70}ms">
				<span class="num text-[12px] font-semibold tracking-wide text-brand">{it.id.toUpperCase()}</span>
				<h3 class="mt-1 text-[17px] font-semibold tracking-[-0.01em]">{it.title}</h3>
				<p class="mt-2 text-[14px] leading-relaxed text-slate-600">{@html md(it.text)}</p>
				{#if it.recommendation}
					<div class="mt-auto pt-4"><div class="flex gap-2.5 rounded-xl bg-brand-soft p-3.5">
						<ArrowRight size={16} class="mt-0.5 shrink-0 text-brand transition-transform group-hover:translate-x-0.5" />
						<p class="text-[13.5px] leading-relaxed text-ink"><span class="font-semibold text-brand">Recommended · </span>{@html md(it.recommendation)}</p></div></div>
				{/if}
			</article>
		{/each}
	</div>
</State>
