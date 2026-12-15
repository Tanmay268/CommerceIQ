<script>
	import '../app.css';
	import { onMount } from 'svelte';
	import { goto } from '$app/navigation';
	import { fade } from 'svelte/transition';
	import { page } from '$app/state';
	import Sidebar from '#lib/components/Sidebar.svelte';
	import Topbar from '#lib/components/Topbar.svelte';
	import CommandPalette from '#lib/components/CommandPalette.svelte';
	import { get } from '#lib/api.js';
	import { filters } from '#lib/state.svelte.js';

	let { children } = $props();
	let health = $state(null), palette = $state(false), menu = $state(false);

	onMount(() => {
		get('/api/health').then((h) => (health = h)).catch(() => {});
		get('/api/filters').then((m) => (filters.meta = m)).catch(() => {});
	});

	const routes = { 1: '/', 2: '/customers', 3: '/products', 4: '/marketing', 5: '/anomalies', 6: '/insights' };
	function keys(e) {
		if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'k') { e.preventDefault(); palette = !palette; return; }
		const typing = ['INPUT', 'TEXTAREA', 'SELECT'].includes(document.activeElement?.tagName);
		if (!typing && !e.ctrlKey && !e.metaKey && routes[e.key]) goto(routes[e.key]);
	}
</script>

<svelte:window onkeydown={keys} />
<div class="aurora" aria-hidden="true"><i></i><i></i><i></i></div>
<Sidebar {health} bind:open={menu} />
<div class="lg:pl-[232px]">
	<Topbar onpalette={() => (palette = true)} onmenu={() => (menu = true)} />
	{#key page.url.pathname}
		<main class="mx-auto max-w-[1320px] px-4 py-6 sm:px-5 sm:py-8 lg:px-8" in:fade={{ duration: 220 }}>
			{@render children()}
		</main>
	{/key}
</div>
<CommandPalette bind:open={palette} />
