<script>
	import { ChevronDown, Check } from 'lucide-svelte';
	let { label, options = [], selected = $bindable([]) } = $props();
	let open = $state(false);
	const toggle = (o) => (selected = selected.includes(o) ? selected.filter((x) => x !== o) : [...selected, o]);
</script>

<svelte:window onclick={() => (open = false)} onkeydown={(e) => e.key === 'Escape' && (open = false)} />

<div class="relative" onclick={(e) => e.stopPropagation()} role="presentation">
	<button class="flex h-9 items-center gap-1.5 rounded-lg border bg-white px-3 text-[13px] font-medium transition-colors hover:border-slate-300 {selected.length ? 'border-brand/40 text-brand' : 'border-line text-slate-700'}" onclick={() => (open = !open)} aria-expanded={open}>
		{label}
		{#if selected.length}<span class="rounded-full bg-brand px-1.5 text-[11px] text-white">{selected.length}</span>{/if}
		<ChevronDown size={14} class="text-slate-400 transition-transform {open ? 'rotate-180' : ''}" />
	</button>
	{#if open}
		<div class="absolute left-0 top-11 z-40 max-h-72 w-52 overflow-auto rounded-xl border border-line bg-white p-1 shadow-lift animate-fade-up" style="animation-duration:.2s">
			{#each options as o}
				<button class="flex w-full items-center gap-2 rounded-md px-2.5 py-1.5 text-left text-[13px] hover:bg-slate-50" onclick={() => toggle(o)}>
					<span class="grid size-4 place-items-center rounded border {selected.includes(o) ? 'border-brand bg-brand text-white' : 'border-slate-300'}">{#if selected.includes(o)}<Check size={11} strokeWidth={3} />{/if}</span>
					{o}
				</button>
			{/each}
			{#if selected.length}<button class="mt-1 w-full border-t border-line px-2.5 py-1.5 text-left text-xs text-muted hover:text-ink" onclick={() => (selected = [])}>Clear</button>{/if}
		</div>
	{/if}
</div>
