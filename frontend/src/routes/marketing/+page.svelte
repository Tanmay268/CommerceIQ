<script>
	import { resource, queryString } from '#lib/state.svelte.js';
	import { C, tooltip, axis } from '#lib/charts.js';
	import { moneyStr, int, pct, monthLabel } from '#lib/utils.js';
	import PageHeader from '#lib/components/PageHeader.svelte';
	import Card from '#lib/components/Card.svelte';
	import Kpi from '#lib/components/Kpi.svelte';
	import Chart from '#lib/components/Chart.svelte';
	import State from '#lib/components/State.svelte';
	import { Info } from 'lucide-svelte';

	const res = resource(() => '/api/marketing' + queryString());
	const d = $derived(res.data && !res.data.empty ? res.data : null);
	const f = $derived(d?.funnel ?? []);
	const channels = $derived(d ? [...d.channels].sort((a, b) => (b.sessions ?? 0) - (a.sessions ?? 0)) : []);
	const maxCac = $derived(Math.max(...channels.map((c) => c.cac ?? 0), 1)), maxRoas = $derived(Math.max(...channels.map((c) => c.roas ?? 0), 1));
	const bestRoas = $derived(channels.filter((c) => c.roas != null).sort((a, b) => b.roas - a.roas)[0]);

	const trend = $derived.by(() => {
		if (!d) return {};
		const t = d.trend;
		return {
			grid: { left: 8, right: 8, top: 34, bottom: 6, containLabel: true },
			legend: { top: 0, left: 0, icon: 'roundRect', itemWidth: 12, itemHeight: 4, textStyle: { color: C.text, fontSize: 12 } },
			tooltip: { ...tooltip, trigger: 'axis' },
			xAxis: { type: 'category', data: t.map((x) => monthLabel(x.month)), ...axis },
			yAxis: [{ type: 'value', ...axis, splitNumber: 3, axisLabel: { ...axis.axisLabel, formatter: (v) => (v >= 1000 ? v / 1000 + 'k' : v) } }, { type: 'value', ...axis, splitLine: { show: false }, axisLabel: { ...axis.axisLabel, formatter: '{value}%' }, min: 0 }],
			series: [
				{ name: 'Sessions', type: 'bar', barWidth: '50%', data: t.map((x) => x.sessions), itemStyle: { color: C.wash, borderRadius: [5, 5, 0, 0] }, emphasis: { itemStyle: { color: C.soft } } },
				{ name: 'Conversion rate', type: 'line', yAxisIndex: 1, smooth: 0.25, symbolSize: 7, data: t.map((x) => +x.conversion_rate_pct.toFixed(2)), lineStyle: { color: C.brand, width: 2.6 }, itemStyle: { color: C.brand, borderColor: '#fff', borderWidth: 2 } }
			]
		};
	});
</script>

<svelte:head><title>Marketing · CommerceIQ</title></svelte:head>

<PageHeader eyebrow="Marketing" title="What it costs to win a customer">
	{#if d}<b class="num text-ink">{moneyStr(d.kpis.spend)}</b> spent. {#if bestRoas}<b class="text-brand">{bestRoas.channel}</b> returns the most per rupee (ROAS <b class="num text-ink">{Math.round(bestRoas.roas).toLocaleString('en-IN')}×</b>).{/if}{:else}Loading…{/if}
</PageHeader>

<State loading={res.loading && !res.data} error={res.error} empty={res.data?.empty} rows={2}>
	{#if d}
		<div class="grid grid-cols-2 gap-4 lg:grid-cols-5 {res.loading ? 'opacity-60 transition-opacity' : ''}">
			<Kpi label="Marketing spend" value={d.kpis.spend} delay={0} />
			<Kpi label="Cost to acquire (CAC)" kind="rupee" value={d.kpis.cac} delay={50} hint="Spend ÷ conversions" />
			<Kpi label="Return on ad spend" kind="x" value={d.kpis.roas} delay={100} hint="Conversions × avg order value ÷ spend" />
			<Kpi label="Click-through rate" kind="pct" value={d.kpis.ctr} delay={150} />
			<Kpi label="Session conversion" kind="pct" value={d.kpis.session_conv_rate} delay={200} />
		</div>

		<div class="mt-5 grid gap-4 lg:grid-cols-5">
			<Card class="lg:col-span-3" eyebrow="Funnel" title="From visit to purchase" description="How many sessions survive each step" delay={100}>
				<div class="space-y-2.5 py-1">
					{#each f as s, i}
						{@const w = (s.value / f[0].value) * 100}
						<div class="grid grid-cols-[84px_1fr_auto] sm:grid-cols-[130px_1fr_auto] items-center gap-3">
							<span class="text-[13px] font-medium text-slate-600">{s.stage}</span>
							<div class="relative flex h-9 items-center rounded-lg bg-slate-50">
								<div class="flex h-full items-center rounded-lg bg-gradient-to-r from-brand to-brand-2 pl-3 text-[13px] font-semibold text-white shadow-[0_6px_16px_-6px_rgba(79,70,229,.55)] transition-[width] duration-1000 ease-out" style="width:{Math.max(w, 3)}%;opacity:{1 - i * 0.14}">{#if w >= 28}{int(s.value)}{/if}</div>
								{#if w < 28}<span class="num ml-2 text-[13px] font-semibold text-ink">{int(s.value)}</span>{/if}
							</div>
							<span class="num w-24 text-right text-xs text-muted">{#if i}<b class="text-sm text-ink">{((s.value / f[i - 1].value) * 100).toFixed(0)}%</b> of prev.{:else}100%{/if}</span>
						</div>
					{/each}
				</div>
			</Card>
			<Card class="lg:col-span-2" eyebrow="Devices" title="Conversion by device" delay={140}>
				<ul class="space-y-4 pt-1">
					{#each [...d.devices].sort((a, b) => b.sessions - a.sessions) as dv}
						<li><div class="flex justify-between text-sm"><span class="font-medium">{dv.device}</span><span class="num text-slate-500">{int(dv.sessions)} sessions · <b class="text-ink">{dv.conversion_rate_pct.toFixed(1)}%</b></span></div>
							<div class="mt-1.5 h-2 overflow-hidden rounded-full bg-slate-100"><div class="h-full rounded-full bg-brand transition-all duration-700" style="width:{Math.min(100, dv.conversion_rate_pct * 5)}%"></div></div></li>
					{/each}
				</ul>
			</Card>
		</div>

		<Card class="mt-4" eyebrow="Channels" title="Channel scorecard" description="Lower CAC is better · higher ROAS is better" delay={180}>
			<div class="overflow-x-auto"><table class="w-full min-w-[640px] text-sm">
				<thead><tr class="text-left text-xs text-muted"><th class="pb-2 font-medium">Channel</th><th class="pb-2 text-right font-medium">Sessions</th><th class="pb-2 text-right font-medium">Conv. rate</th><th class="pb-2 text-right font-medium">Spend</th><th class="w-[22%] pb-2 pl-6 font-medium">CAC</th><th class="w-[22%] pb-2 pl-6 font-medium">ROAS</th></tr></thead>
				<tbody>
					{#each channels as c}
						<tr class="border-t border-slate-100 transition-colors hover:bg-brand-soft/40"><td class="py-3 font-medium">{c.channel}</td><td class="num text-right">{int(c.sessions)}</td><td class="num text-right">{c.conversion_rate_pct == null ? 'n/a' : c.conversion_rate_pct.toFixed(1) + '%'}</td>
							<td class="num text-right">{c.spend == null ? '—' : moneyStr(c.spend)}</td>
							<td class="pl-6">{#if c.cac != null && c.spend > 0}<div class="flex items-center gap-2"><div class="h-1.5 flex-1 overflow-hidden rounded-full bg-slate-100"><div class="h-full rounded-full bg-slate-400" style="width:{(c.cac / maxCac) * 100}%"></div></div><span class="num w-16 text-right text-xs font-medium">{moneyStr(c.cac, 0)}</span></div>{:else}<span class="text-xs text-muted">no paid spend</span>{/if}</td>
							<td class="pl-6">{#if c.roas != null}<div class="flex items-center gap-2"><div class="h-1.5 flex-1 overflow-hidden rounded-full bg-slate-100"><div class="h-full rounded-full bg-brand" style="width:{(c.roas / maxRoas) * 100}%"></div></div><span class="num w-16 text-right text-xs font-semibold">{c.roas >= 100 ? Math.round(c.roas).toLocaleString('en-IN') : c.roas.toFixed(1)}×</span></div>{:else}<span class="text-xs text-muted">n/a</span>{/if}</td></tr>
					{/each}
				</tbody>
			</table></div>
			<p class="mt-3 flex items-start gap-1.5 text-xs text-muted"><Info size={13} class="mt-px shrink-0" />Orders don't carry a marketing channel, so ROAS values each conversion at the average order value — a documented proxy, not attributed revenue.</p>
		</Card>

		<Card class="mt-4" eyebrow="Traffic" title="Sessions and conversion over time" delay={220}><Chart option={trend} height={260} /></Card>
	{/if}
</State>
