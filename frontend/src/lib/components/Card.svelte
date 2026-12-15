<script>
	import { cn } from '#lib/utils.js';
	let { eyebrow = '', title = '', description = '', class: klass = '', delay = 0, children, actions, pad = true } = $props();
</script>

<section class={cn('card animate-fade-up', klass)} style="animation-delay:{delay}ms">
	{#if title}
		<header class="flex items-start justify-between gap-4 px-5 pt-4">
			<div class="min-w-0">
				{#if eyebrow}<p class="mb-0.5 text-[11px] font-semibold uppercase tracking-[0.08em] text-brand">{eyebrow}</p>{/if}
				<h3 class="text-[15px] font-semibold text-ink">{title}</h3>
				{#if description}<p class="mt-0.5 text-[13px] leading-snug text-muted">{description}</p>{/if}
			</div>
			{#if actions}<div class="shrink-0">{@render actions()}</div>{/if}
		</header>
	{/if}
	<div class={pad ? 'p-5 pt-3' : ''}>{@render children?.()}</div>
</section>
