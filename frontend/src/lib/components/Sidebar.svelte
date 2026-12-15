<script>
	import { page } from '$app/state';
	import { LayoutDashboard, Users, Package, Megaphone, Radar, Sparkles, Lightbulb } from 'lucide-svelte';

	const nav = [
		{ href: '/', label: 'Overview', icon: LayoutDashboard, key: '1' },
		{ href: '/customers', label: 'Customers', icon: Users, key: '2' },
		{ href: '/products', label: 'Products', icon: Package, key: '3' },
		{ href: '/marketing', label: 'Marketing', icon: Megaphone, key: '4' },
		{ href: '/anomalies', label: 'Anomaly Watch', icon: Radar, key: '5' },
		{ href: '/insights', label: 'Insights', icon: Lightbulb, key: '6' }
	];
	let { health = null, open = $bindable(false) } = $props();
	$effect(() => { page.url.pathname; open = false; });
	const active = (h) => (h === '/' ? page.url.pathname === '/' : page.url.pathname.startsWith(h));
</script>

{#if open}<button aria-label="Close menu" class="fixed inset-0 z-30 bg-slate-900/30 backdrop-blur-[2px] lg:hidden" onclick={() => (open = false)}></button>{/if}
<aside class="fixed inset-y-0 left-0 z-40 flex w-[264px] flex-col border-r border-line bg-white transition-transform duration-300 ease-out lg:z-30 lg:w-[232px] lg:translate-x-0 {open ? 'translate-x-0 shadow-2xl' : '-translate-x-full'}">
	<a href="/" class="flex items-center gap-2.5 px-5 pb-4 pt-5">
		<span class="grid size-8 place-items-center rounded-[10px] bg-brand shadow-[0_4px_12px_-2px_rgba(79,70,229,.5)]">
			<svg viewBox="0 0 32 32" class="size-5"><path d="M7 21l6-7 4 3.5 8-10" fill="none" stroke="#fff" stroke-width="3" stroke-linecap="round" stroke-linejoin="round" /></svg>
		</span>
		<span class="text-[17px] font-semibold tracking-[-0.02em]">Commerce<span class="text-brand">IQ</span></span>
	</a>

	<nav class="mt-2 flex-1 space-y-0.5 px-3">
		<p class="px-2 pb-1.5 text-[11px] font-semibold uppercase tracking-[0.08em] text-slate-400">Analytics</p>
		{#each nav as n}
			{@const on = active(n.href)}
			<a href={n.href} class="group relative flex items-center gap-2.5 rounded-lg px-2.5 py-2 text-[14px] font-medium transition-colors {on ? 'bg-brand-soft text-brand' : 'text-slate-600 hover:bg-slate-50 hover:text-ink'}">
				{#if on}<span class="absolute -left-3 top-1/2 h-5 w-[3px] -translate-y-1/2 rounded-r-full bg-brand"></span>{/if}
				<n.icon size={17} strokeWidth={on ? 2.2 : 1.8} />
				{n.label}
				<kbd class="ml-auto hidden rounded border border-line px-1 text-[10px] font-normal text-slate-400 group-hover:inline">{n.key}</kbd>
			</a>
		{/each}
		<p class="px-2 pb-1.5 pt-5 text-[11px] font-semibold uppercase tracking-[0.08em] text-slate-400">Ask</p>
		<a href="/ask" class="relative flex items-center gap-2.5 rounded-lg px-2.5 py-2 text-[14px] font-medium transition-colors {active('/ask') ? 'bg-brand-soft text-brand' : 'text-slate-600 hover:bg-slate-50 hover:text-ink'}">
			<Sparkles size={17} strokeWidth={1.9} /> Ask CommerceIQ
			<span class="ml-auto rounded-full bg-brand px-1.5 py-px text-[10px] font-semibold text-white">AI</span>
		</a>
	</nav>

	<div class="m-3 rounded-xl border border-line bg-slate-50/70 p-3">
		<div class="flex items-center gap-2 text-xs font-medium text-slate-700">
			<span class="relative flex size-2 rounded-full {health ? 'bg-emerald-500 animate-pulse-ring' : 'bg-slate-300'}"></span>
			{health ? 'Live · database connected' : 'Connecting…'}
		</div>
		{#if health}<p class="mt-1 text-[11px] leading-relaxed text-muted">{health.orders.toLocaleString('en-IN')} orders · {health.sessions.toLocaleString('en-IN')} sessions</p>{/if}
	</div>
</aside>
