<script>
	import { resource } from '#lib/state.svelte.js';
	import { C, tooltip, axis } from '#lib/charts.js';
	import { dayLabel, int } from '#lib/utils.js';
	import PageHeader from '#lib/components/PageHeader.svelte';
	import Card from '#lib/components/Card.svelte';
	import Chart from '#lib/components/Chart.svelte';
	import State from '#lib/components/State.svelte';
	import { ShieldCheck, TrendingDown, TrendingUp } from 'lucide-svelte';

	let z = $state(3.5), metric = $state('orders');
	const res = resource(() => `/api/anomalies?z=${z}`);
	const d = $derived(res.data);
	const sev = { high: 'bg-red-50 text-red-700 ring-red-200', medium: 'bg-amber-50 text-amber-700 ring-amber-200', low: 'bg-blue-50 text-blue-700 ring-blue-200' };
	const unitOf = (m) => (m.endsWith('pct') ? '%' : '');

	const series = $derived(d?.series?.[metric]);
	const flagged = $derived(d ? d.findings.filter((f) => f.metric === metric) : []);
	const option = $derived.by(() => {
		if (!series) return {};
		const p = series.points, u = unitOf(metric);
		return {
			grid: { left: 8, right: 16, top: 24, bottom: 8, containLabel: true },
			tooltip: { ...tooltip, trigger: 'axis', formatter: (ps) => `<b>Week of ${dayLabel(ps[0].axisValue)}</b><br/>${series.label}: <b>${(+ps[0].value).toLocaleString('en-IN', { maximumFractionDigits: 1 })}${u}</b>` },
			xAxis: { type: 'category', data: p.map((x) => x.week), ...axis, axisLabel: { ...axis.axisLabel, formatter: (v) => dayLabel(v), interval: 5 }, splitLine: { show: false } },
			yAxis: { type: 'value', ...axis, splitNumber: 4, scale: true, axisLabel: { ...axis.axisLabel, formatter: (v) => v + u } },
			series: [{
				type: 'line', smooth: 0.2, data: p.map((x) => x.value), showSymbol: false, lineStyle: { width: 2.4, color: C.brand },
				areaStyle: { color: { type: 'linear', x: 0, y: 0, x2: 0, y2: 1, colorStops: [{ offset: 0, color: 'rgba(79,70,229,.16)' }, { offset: 1, color: 'rgba(79,70,229,0)' }] } },
				markPoint: { symbol: 'circle', symbolSize: 16, itemStyle: { color: C.bad, borderColor: '#fff', borderWidth: 3, shadowBlur: 12, shadowColor: 'rgba(239,68,68,.5)' }, label: { show: false },
					data: flagged.map((f) => ({ xAxis: f.week, yAxis: f.value, name: f.week })) }
			}]
		};
	});
	const count = (m) => d.findings.filter((f) => f.metric === m).length;
</script>

<svelte:head><title>Anomaly Watch · CommerceIQ</title></svelte:head>

<PageHeader eyebrow="Anomaly Watch" title="Is anything behaving unusually?">
	Every week is compared with the previous 12. When something moves further than normal noise explains, it is flagged — and traced to the product category, state or channel that moved. Detection is statistical; no AI guesses.
	{#snippet actions()}
		<div class="card flex w-64 flex-col gap-1.5 px-4 py-3">
			<div class="flex justify-between text-xs"><span class="font-medium text-slate-600">Sensitivity</span><span class="num font-semibold text-brand">|z| ≥ {z}</span></div>
			<input type="range" min="2.5" max="5" step="0.5" bind:value={z} class="accent-brand" />
			<div class="flex justify-between text-[10px] text-muted"><span>more alerts</span><span>fewer alerts</span></div>
		</div>
	{/snippet}
</PageHeader>

<State loading={res.loading && !res.data} error={res.error} rows={2}>
	{#if d}
		<div class="grid gap-4 lg:grid-cols-3 {res.loading ? 'opacity-60 transition-opacity' : ''}">
			<Card class="lg:col-span-2" eyebrow="Weekly signal" title={series?.label ?? ''} description="Red dots are weeks flagged as abnormal" delay={50}>
				{#snippet actions()}
					<div class="flex flex-wrap justify-end gap-1 rounded-lg border border-line bg-slate-50 p-0.5">
						{#each Object.entries(d.series) as [k, s]}
							<button class="relative rounded-md px-2.5 py-1 text-xs font-medium transition-all {metric === k ? 'bg-white text-brand shadow-sm' : 'text-slate-500 hover:text-ink'}" onclick={() => (metric = k)}>{s.label}{#if count(k)}<span class="absolute -right-0.5 -top-0.5 size-2 rounded-full bg-red-500 ring-2 ring-white"></span>{/if}</button>
						{/each}
					</div>
				{/snippet}
				<Chart {option} height={290} />
			</Card>

			<Card eyebrow="Status" title="Scan summary" delay={90}>
				<div class="flex items-center gap-3 rounded-xl p-3 {d.findings.length ? 'bg-amber-50' : 'bg-emerald-50'}">
					<span class="grid size-10 place-items-center rounded-full bg-white shadow-sm {d.findings.length ? 'text-amber-600' : 'text-emerald-600'}"><ShieldCheck size={20} /></span>
					<div><p class="text-sm font-semibold">{d.findings.length ? `${d.findings.length} unusual ${d.findings.length > 1 ? 'weeks' : 'week'} found` : 'All quiet'}</p><p class="text-xs text-slate-600">{d.findings.length ? 'Details below' : 'Nothing outside normal variation'}</p></div>
				</div>
				<dl class="mt-4 space-y-2.5 text-sm">
					<div class="flex justify-between"><dt class="text-muted">Weeks scanned</dt><dd class="num font-semibold">{int(d.weeks_scanned)}</dd></div>
					<div class="flex justify-between"><dt class="text-muted">Baseline window</dt><dd class="num font-semibold">{d.lookback} weeks</dd></div>
					<div class="flex justify-between"><dt class="text-muted">Metrics watched</dt><dd class="num font-semibold">{Object.keys(d.series).length}</dd></div>
				</dl>
				<p class="mt-4 text-xs leading-relaxed text-muted">Tuned to stay quiet: on this dataset's clean history it raises zero false alarms. Lower the sensitivity threshold to see how noisy it gets.</p>
			</Card>
		</div>

		{#if d.findings.length}
			<h2 class="mb-3 mt-8 text-[15px] font-semibold">Findings</h2>
			<div class="grid gap-4 lg:grid-cols-2">
				{#each d.findings as f, i}
					<div class="card animate-fade-up p-5" style="animation-delay:{i * 70}ms">
						<div class="flex items-center gap-2">
							<span class="rounded-full px-2 py-0.5 text-[11px] font-semibold capitalize ring-1 {sev[f.severity]}">{f.severity}</span>
							<span class="text-sm font-semibold">{f.label}</span>
							<span class="ml-auto flex items-center gap-1 text-xs text-muted">{#if f.direction === 'up'}<TrendingUp size={13} class="text-emerald-600" />{:else}<TrendingDown size={13} class="text-red-600" />{/if}week of {dayLabel(f.week)}</span>
						</div>
						<p class="mt-2.5 text-[14px] leading-relaxed text-slate-700">{f.summary}</p>
						{#if f.drivers.length}
							<p class="mb-1.5 mt-3 text-[11px] font-semibold uppercase tracking-wide text-muted">Where it came from</p>
							<div class="flex flex-wrap gap-1.5">{#each f.drivers as dr}<span class="rounded-md bg-brand-soft px-2 py-1 text-xs font-medium text-brand">{dr.dimension}: {dr.value}{#if dr.share_of_change_pct != null} · {dr.share_of_change_pct.toFixed(0)}%{/if}</span>{/each}</div>
						{/if}
					</div>
				{/each}
			</div>
		{/if}
	{/if}
</State>
