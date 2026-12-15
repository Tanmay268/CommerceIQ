<script>
	import { countup } from '#lib/countup.js';
	import Sparkline from './Sparkline.svelte';
	import Delta from './Delta.svelte';
	import { money } from '#lib/utils.js';

	/** kind: money | int | pct | rupee (plain ₹ no unit) */
	let { label, value, kind = 'money', spark = [], delta = null, invert = false, hint = '', delay = 0 } = $props();

	const fmt = (v) => {
		if (kind === 'int') return Math.round(v).toLocaleString('en-IN');
		if (kind === 'pct') return v.toFixed(1);
		if (kind === 'x') return v >= 100 ? Math.round(v).toLocaleString('en-IN') : v.toFixed(2);
		if (kind === 'rupee') return Math.round(v).toLocaleString('en-IN');
		return money(v).n;
	};
	const unit = $derived(kind === 'money' ? money(value).unit : kind === 'pct' ? '%' : kind === 'x' ? '×' : '');
	const sym = $derived(kind === 'money' || kind === 'rupee' ? '₹' : '');

	function spot(e) {
		const r = e.currentTarget.getBoundingClientRect();
		e.currentTarget.style.setProperty('--mx', e.clientX - r.left + 'px');
		e.currentTarget.style.setProperty('--my', e.clientY - r.top + 'px');
	}
</script>

<div class="card spotlight group min-w-0 p-3.5 sm:p-4 transition-all duration-300 hover:-translate-y-0.5 hover:shadow-lift animate-fade-up" style="animation-delay:{delay}ms" onmousemove={spot} role="group" title={hint}>
	<div class="flex items-start justify-between">
		<p class="text-[13px] font-medium text-muted">{label}</p>
	</div>
	<div class="mt-2 flex items-end justify-between gap-2">
		<p class="num flex items-baseline gap-0.5 text-[22px] font-semibold leading-none sm:text-[28px] text-ink">
			<span class="text-lg font-medium text-slate-400">{sym}</span><span use:countup={{ value, format: fmt }}>{fmt(0)}</span>
			<span class="ml-0.5 text-sm font-medium text-slate-400">{unit}</span>
		</p>
		<Sparkline data={spark} />
	</div>
	{#if delta != null}<div class="mt-3"><Delta value={delta} {invert} /></div>{/if}
</div>
