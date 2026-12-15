<script>
	import { goto } from '$app/navigation';
	import { Search, CornerDownLeft, LayoutDashboard, Users, Package, Megaphone, Radar, Sparkles, Lightbulb } from 'lucide-svelte';
	let { open = $bindable(false) } = $props();
	let q = $state(''), idx = $state(0), input = $state();
	const all = [
		{ label: 'Overview', hint: 'Revenue, orders, forecast, regions', href: '/', icon: LayoutDashboard },
		{ label: 'Customers', hint: 'RFM segments, risk, concentration', href: '/customers', icon: Users },
		{ label: 'Products', hint: 'Profit quadrant, margins, returns', href: '/products', icon: Package },
		{ label: 'Marketing', hint: 'Funnel, CAC, ROAS, channels', href: '/marketing', icon: Megaphone },
		{ label: 'Anomaly Watch', hint: 'Unusual weeks and their root cause', href: '/anomalies', icon: Radar },
		{ label: 'Insights & recommendations', hint: 'What to do next', href: '/insights', icon: Lightbulb },
		{ label: 'Ask CommerceIQ', hint: 'Ask a question in plain English', href: '/ask', icon: Sparkles },
		{ label: 'Explore metrics', hint: 'Build a query without the AI', href: '/ask?tab=explore', icon: Search }
	];
	const results = $derived(all.filter((a) => (a.label + a.hint).toLowerCase().includes(q.toLowerCase())));
	$effect(() => { if (open) { q = ''; idx = 0; queueMicrotask(() => input?.focus()); } });
	const go = (r) => { open = false; if (r) goto(r.href); };
	function key(e) {
		if (e.key === 'ArrowDown') { idx = Math.min(idx + 1, results.length - 1); e.preventDefault(); }
		else if (e.key === 'ArrowUp') { idx = Math.max(idx - 1, 0); e.preventDefault(); }
		else if (e.key === 'Enter') go(results[idx]);
	}
</script>

{#if open}
	<div class="fixed inset-0 z-50 grid place-items-start justify-center bg-slate-900/20 pt-[16vh] backdrop-blur-[2px]" onclick={() => (open = false)} role="presentation">
		<div class="w-[min(560px,92vw)] overflow-hidden rounded-2xl border border-line bg-white shadow-[0_24px_64px_-12px_rgba(15,23,42,.28)] animate-fade-up" style="animation-duration:.25s" onclick={(e) => e.stopPropagation()} role="dialog" tabindex="-1" onkeydown={key}>
			<div class="flex items-center gap-3 border-b border-line px-4">
				<Search size={16} class="text-slate-400" />
				<input bind:this={input} bind:value={q} oninput={() => (idx = 0)} placeholder="Jump to a page or action…" class="h-12 flex-1 bg-transparent text-[15px] outline-none placeholder:text-slate-400" />
				<kbd class="rounded border border-line px-1.5 text-[11px] text-slate-400">Esc</kbd>
			</div>
			<ul class="max-h-80 overflow-auto p-1.5">
				{#each results as r, i}
					<li><button class="flex w-full items-center gap-3 rounded-lg px-3 py-2.5 text-left {i === idx ? 'bg-brand-soft' : ''}" onmouseenter={() => (idx = i)} onclick={() => go(r)}>
						<span class="grid size-8 place-items-center rounded-lg border border-line bg-white {i === idx ? 'text-brand' : 'text-slate-500'}"><r.icon size={15} /></span>
						<span><span class="block text-sm font-medium">{r.label}</span><span class="block text-xs text-muted">{r.hint}</span></span>
						{#if i === idx}<CornerDownLeft size={14} class="ml-auto text-brand" />{/if}
					</button></li>
				{:else}
					<li class="px-3 py-8 text-center text-sm text-muted">Nothing matches “{q}”</li>
				{/each}
			</ul>
		</div>
	</div>
{/if}
