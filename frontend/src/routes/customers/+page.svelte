<script>
	import { resource, queryString } from '#lib/state.svelte.js';
	import { C, seq, tooltip, axis } from '#lib/charts.js';
	import { moneyStr, int, pct, monthLabel } from '#lib/utils.js';
	import PageHeader from '#lib/components/PageHeader.svelte';
	import Card from '#lib/components/Card.svelte';
	import Kpi from '#lib/components/Kpi.svelte';
	import Chart from '#lib/components/Chart.svelte';
	import State from '#lib/components/State.svelte';

	const res = resource(() => '/api/customers' + queryString());
	const d = $derived(res.data && !res.data.empty ? res.data : null);

	const meaning = {
		Champions: 'Bought recently, often, and spend the most', 'Loyal Customers': 'Buy often and recently', 'Potential Loyalists': 'Recent buyers with growing spend',
		'New Customers': 'Just arrived — one or two orders', 'Need Attention': 'Recent but low spend or frequency', 'At Risk': 'Used to buy; have gone quiet', "Can't Lose Them": 'Big spenders who stopped buying — win back first', 'Lost Customers': 'No activity for a long time'
	};
	const riskColor = { Active: C.good, Watch: C.info, 'At Risk': C.warn, Lost: C.bad, 'Never Purchased': C.muted };
	const riskOrder = ['Active', 'Watch', 'At Risk', 'Lost', 'Never Purchased'];

	const grid = $derived.by(() => {
		if (!d) return {};
		const data = d.rfm_grid.map((g) => [g.f_score - 1, g.r_score - 1, g.customers, g.avg_monetary]);
		return {
			grid: { left: 70, right: 14, top: 10, bottom: 44 },
			tooltip: { ...tooltip, formatter: (p) => `<b>${p.value[2]} customers</b><br/>Recency ${p.value[1] + 1}/5 · Frequency ${p.value[0] + 1}/5<br/>Avg. spend ${moneyStr(p.value[3])}` },
			xAxis: { type: 'category', data: ['1', '2', '3', '4', '5'], name: 'Frequency score  (5 = orders most often)', nameLocation: 'middle', nameGap: 28, nameTextStyle: { color: C.muted, fontSize: 11 }, ...axis, splitLine: { show: false } },
			yAxis: { type: 'category', data: ['1', '2', '3', '4', '5'], name: 'Recency (5 = most recent)', nameLocation: 'middle', nameGap: 48, nameTextStyle: { color: C.muted, fontSize: 11 }, ...axis, axisLine: { show: false } },
			visualMap: { show: false, min: 0, max: Math.max(...data.map((x) => x[2]), 1), inRange: { color: ['#F5F7FF', '#E0E7FF', '#C7D2FE', '#A5B4FC', '#818CF8'] } },
			series: [{ type: 'heatmap', data, label: { show: true, color: '#0F172A', fontSize: 11, fontWeight: 600, formatter: (p) => (p.value[2] > 0 ? p.value[2] : '') }, itemStyle: { borderColor: '#fff', borderWidth: 3, borderRadius: 6 } }]
		};
	});

	const gain = $derived.by(() => {
		if (!d) return {};
		return {
			grid: { left: 8, right: 16, top: 16, bottom: 30, containLabel: true },
			tooltip: { ...tooltip, trigger: 'axis', formatter: (ps) => `Top <b>${ps[1].value[0]}%</b> of customers bring<br/><b>${ps[1].value[1].toFixed(0)}%</b> of revenue` },
			xAxis: { type: 'value', min: 0, max: 100, ...axis, axisLabel: { ...axis.axisLabel, formatter: '{value}%' }, name: 'Customers, biggest spenders first', nameLocation: 'middle', nameGap: 26, nameTextStyle: { color: C.muted, fontSize: 11 }, splitLine: { show: false } },
			yAxis: { type: 'value', min: 0, max: 100, ...axis, axisLabel: { ...axis.axisLabel, formatter: '{value}%' } },
			series: [
				{ type: 'line', data: [[0, 0], [100, 100]], symbol: 'none', lineStyle: { color: C.muted, type: 'dashed', width: 1.2 }, silent: true },
				{ name: 'Revenue', type: 'line', smooth: 0.15, symbol: 'none', lineStyle: { color: C.brand, width: 2.8 }, areaStyle: { color: 'rgba(79,70,229,.10)' }, data: d.concentration.map((x) => [x.pct_customers, x.pct_revenue]) }
			]
		};
	});

	const acq = $derived.by(() => {
		if (!d) return {};
		return {
			grid: { left: 8, right: 8, top: 14, bottom: 6, containLabel: true },
			tooltip: { ...tooltip, trigger: 'axis' },
			xAxis: { type: 'category', data: d.acquisition.map((x) => monthLabel(x.month + '-01')), ...axis, axisLabel: { ...axis.axisLabel, interval: 1, fontSize: 10 } },
			yAxis: { type: 'value', ...axis, splitNumber: 3 },
			series: [{ name: 'First-time buyers', type: 'bar', barWidth: '58%', data: d.acquisition.map((x) => x.new_customers), itemStyle: { color: C.soft, borderRadius: [5, 5, 0, 0] }, emphasis: { itemStyle: { color: C.brand } } }]
		};
	});
	const riskTotal = $derived(d ? d.risk.reduce((a, r) => a + r.customers, 0) : 1);
	const riskSorted = $derived(d ? [...d.risk].sort((a, b) => riskOrder.indexOf(a.risk_tier) - riskOrder.indexOf(b.risk_tier)) : []);
</script>

<svelte:head><title>Customers · CommerceIQ</title></svelte:head>

<PageHeader eyebrow="Customers" title="Who is buying — and who is slipping away">
	{#if d}<b class="num text-ink">{pct(d.top10_share, 0)}</b> of revenue comes from the top 10% of customers. <b class="num text-ink">{pct(d.kpis.repeat_rate, 0)}</b> of buyers have ordered more than once.{:else}Loading…{/if}
</PageHeader>

<State loading={res.loading && !res.data} error={res.error} empty={res.data?.empty} rows={2}>
	{#if d}
		<div class="grid grid-cols-2 gap-4 lg:grid-cols-4 {res.loading ? 'opacity-60 transition-opacity' : ''}">
			<Kpi label="Customers in view" kind="int" value={d.kpis.customers} delay={0} />
			<Kpi label="Repeat customers" kind="int" value={d.kpis.repeat_customers} delay={50} hint="Customers with more than one order" />
			<Kpi label="Repeat purchase rate" kind="pct" value={d.kpis.repeat_rate} delay={100} />
			<Kpi label="Avg. lifetime value" kind="rupee" value={d.kpis.clv} delay={150} hint="Average total revenue per customer" />
		</div>

		<div class="mt-5 grid gap-4 lg:grid-cols-5">
			<Card class="lg:col-span-3" eyebrow="Segments" title="RFM customer segments" description="Customers grouped by how Recently, how Frequently and how much Money they spend. Bar = share of revenue." delay={100}>
				<ul class="divide-y divide-slate-100">
					{#each d.segments as s}
						<li class="group grid grid-cols-[1fr_auto] gap-x-4 gap-y-1.5 py-2.5">
							<div><p class="text-[14px] font-semibold">{s.rfm_segment} <span class="num ml-1 text-xs font-normal text-muted">{int(s.customers)} customers</span></p><p class="text-xs text-muted">{meaning[s.rfm_segment] ?? ''}</p></div>
							<p class="num text-right text-[14px] font-semibold">{moneyStr(s.revenue)}<span class="block text-xs font-normal text-muted">{s.revenue_share.toFixed(1)}% of revenue</span></p>
							<div class="col-span-2 h-1.5 overflow-hidden rounded-full bg-slate-100"><div class="h-full rounded-full bg-brand transition-all duration-700 group-hover:bg-brand-2" style="width:{s.revenue_share}%"></div></div>
						</li>
					{/each}
				</ul>
			</Card>
			<div class="grid gap-4 lg:col-span-2">
				<Card eyebrow="Health" title="Churn-risk tiers" description="Based on days since last order" delay={140}>
					<div class="flex h-3 overflow-hidden rounded-full">
						{#each riskSorted as r}<div style="width:{(r.customers / riskTotal) * 100}%;background:{riskColor[r.risk_tier]}" title="{r.risk_tier}: {r.customers}" class="transition-all duration-700 hover:brightness-110"></div>{/each}
					</div>
					<ul class="mt-3 grid grid-cols-2 gap-x-4 gap-y-2">
						{#each riskSorted as r}<li class="flex items-center gap-2 text-sm"><span class="size-2.5 rounded-full" style="background:{riskColor[r.risk_tier]}"></span>{r.risk_tier}<span class="num ml-auto font-semibold">{int(r.customers)}</span></li>{/each}
					</ul>
				</Card>
				<Card eyebrow="Growth" title="First-time buyers per month" delay={180}><Chart option={acq} height={150} /></Card>
			</div>
		</div>

		<div class="mt-4 grid gap-4 lg:grid-cols-2">
			<Card eyebrow="Pattern" title="Recency × frequency map" description="Each square counts customers with that score pair. Top-right = your best customers." delay={200}><Chart option={grid} height={300} /></Card>
			<Card eyebrow="Concentration" title="How concentrated is revenue?" description="The further the curve bends from the dashed line, the more revenue depends on few customers." delay={240}>
				<Chart option={gain} height={300} />
			</Card>
		</div>
	{/if}
</State>
