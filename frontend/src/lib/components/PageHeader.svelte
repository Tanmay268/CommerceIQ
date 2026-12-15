<script>
	let { eyebrow = '', title, children, actions } = $props();
</script>

<div class="relative mb-6">
	<div class="relative flex flex-wrap items-end justify-between gap-4 animate-fade-up">
		<div>
			{#if eyebrow}<p class="mb-1.5 text-[12px] font-semibold uppercase tracking-[0.1em] text-brand">{eyebrow}</p>{/if}
			<h1 class="text-[24px] sm:text-[30px] font-semibold leading-tight tracking-[-0.02em] text-ink">{title}</h1>
			{#if children}<div class="mt-1.5 max-w-3xl text-[14px] leading-relaxed sm:text-[15px] text-slate-600">{@render children()}</div>{/if}
		</div>
		{#if actions}<div>{@render actions()}</div>{/if}
	</div>
</div>
