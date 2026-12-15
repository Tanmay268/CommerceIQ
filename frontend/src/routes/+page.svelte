<script>
	import { resource, queryString } from '#lib/state.svelte.js';
	import { C, seq, tooltip, axis } from '#lib/charts.js';
	import { moneyStr, int, pct, monthLabel, money } from '#lib/utils.js';
	import PageHeader from '#lib/components/PageHeader.svelte';
	import Card from '#lib/components/Card.svelte';
	import Kpi from '#lib/components/Kpi.svelte';
	import Chart from '#lib/components/Chart.svelte';
	import State from '#lib/components/State.svelte';
	import StateMap from '#lib/components/StateMap.svelte';
	import { Info } from 'lucide-svelte';

	const res = resource(() => '/api/overview' + queryString());
	const d = $derived(res.data && !res.data.empty ? res.data : null);
	let metric = $state('revenue');
	const metrics = { revenue: 'Revenue', profit: 'Profit', orders: 'Orders' };
	const fmtAxis = (v) => (metric === 'orders' ? int(v) : money(v, 0).n + (money(v).unit ? ' ' + money(v).unit : ''));

	const story = $derived.by(() => {
		if (!d) return null;
		const cat = d.by_category[0], k = d.kpis;
		const done = d.monthly.filter((m) => !m.partial);
		const best = done.length ? done.reduce((a, b) => (b.revenue > a.revenue ? b : a)) : null;
		return { cat, k, best };
	});

	const trend = $derived.by(() => {
		if (!d) return {};
		const m = d.monthly, key = metric;
		const fcMap = key === 'revenue' ? Object.fromEntries(d.forecast.map((x) => [x.month, x.revenue])) : {};
		const months = [...new Set([...m.map((x) => x.month), ...Object.keys(fcMap)])].sort();     // forecast shares the axis with real months
		const byMonth = Object.fromEntries(m.map((x) => [x.month, x]));
		const labels = months.map(monthLabel);
		const full = months.map((mo) => (byMonth[mo] && !byMonth[mo].partial ? byMonth[mo][key] : null));
		const partial = months.map((mo, i) => {
			const x = byMonth[mo], prev = byMonth[months[i - 1]], next = byMonth[months[i + 1]];
			return x && (x.partial || prev?.partial || next?.partial) ? x[key] : null;
		});
		const lastFull = months.findLastIndex((mo) => byMonth[mo] && !byMonth[mo].partial);
		const fc = Object.keys(fcMap).length ? months.map((mo, i) => (i === lastFull ? byMonth[mo][key] : fcMap[mo] ?? null)) : [];
		return {
			grid: { left: 8, right: 18, top: 28, bottom: 8, containLabel: true },
			tooltip: { ...tooltip, trigger: 'axis', axisPointer: { type: 'line', lineStyle: { color: C.brand, type: 'dashed' } },
				formatter: (ps) => `<div style="font-weight:600;margin-bottom:4px">${ps[0].axisValue}</div>` + ps.filter((p) => p.value != null).map((p) => `<div style="display:flex;gap:14px;justify-content:space-between"><span>${p.marker}${p.seriesName}</span><b>${metric === 'orders' ? int(p.value) : moneyStr(p.value)}</b></div>`).join('') },
			xAxis: { type: 'category', data: labels, boundaryGap: false, ...axis, splitLine: { show: false } },
			yAxis: { type: 'value', ...axis, axisLabel: { ...axis.axisLabel, formatter: fmtAxis }, splitNumber: 4 },
			series: [
				{ name: metrics[key], type: 'line', data: full, smooth: 0.25, symbol: 'circle', symbolSize: 7, showSymbol: false, lineStyle: { width: 2.6, color: C.brand }, itemStyle: { color: C.brand, borderColor: '#fff', borderWidth: 2 },
					areaStyle: { color: { type: 'linear', x: 0, y: 0, x2: 0, y2: 1, colorStops: [{ offset: 0, color: 'rgba(79,70,229,.22)' }, { offset: 1, color: 'rgba(79,70,229,0)' }] } }, emphasis: { focus: 'series' } },
				{ name: 'Partial month', type: 'line', data: partial, smooth: 0.25, symbol: 'circle', symbolSize: 7, showSymbol: false, lineStyle: { width: 2, color: C.muted, type: 'dotted' }, itemStyle: { color: C.muted } },
				...(fc.length ? [{ name: 'Forecast', type: 'line', data: fc, smooth: 0.25, symbolSize: 6, lineStyle: { width: 2.4, color: C.brand2, type: 'dashed' }, itemStyle: { color: '#fff', borderColor: C.brand2, borderWidth: 2 } }] : [])
			]
		};
	});

	const heat = $derived.by(() => {
		if (!d) return {};
		const months = [...new Set(d.weekday_month.map((x) => x.mo))].sort();
		const days = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'];
		const data = d.weekday_month.map((x) => [months.indexOf(x.mo), x.wd, x.order_id]);
		return {
			grid: { left: 36, right: 8, top: 6, bottom: 30 },
			tooltip: { ...tooltip, formatter: (p) => `${days[p.value[1]]}s in <b>${monthLabel(months[p.value[0]] + '-01')}</b><br/>${p.value[2]} orders` },
			xAxis: { type: 'category', data: months.map((m) => monthLabel(m + '-01')), ...axis, splitArea: { show: false }, axisLabel: { ...axis.axisLabel, interval: 0, fontSize: 10 } },
			yAxis: { type: 'category', data: days, inverse: true, ...axis, axisLine: { show: false } },
			visualMap: { show: false, min: 0, max: Math.max(...data.map((x) => x[2]), 1), inRange: { color: seq } },
			series: [{ type: 'heatmap', data, itemStyle: { borderColor: '#fff', borderWidth: 3, borderRadius: 4 }, emphasis: { itemStyle: { borderColor: C.ink, borderWidth: 1 } } }]
		};
	});

	const bridge = $derived.by(() => {
		if (!d) return {};
		const r = d.kpis.revenue.value, f = d.refunds;
		return {
			grid: { left: 8, right: 8, top: 22, bottom: 4, containLabel: true },
			tooltip: { ...tooltip, trigger: 'item', formatter: (p) => `${p.name}<br/><b>${moneyStr(p.data.real)}</b>` },
			xAxis: { type: 'category', data: ['Gross revenue', 'Refunds', 'Net revenue'], ...axis, axisLabel: { ...axis.axisLabel, color: C.text } },
			yAxis: { type: 'value', show: false, max: r * 1.08 },
			series: [
				{ type: 'bar', stack: 's', silent: true, itemStyle: { color: 'transparent' }, data: [0, r - f, 0] },
				{ type: 'bar', stack: 's', barWidth: '46%', itemStyle: { borderRadius: 6 }, label: { show: true, position: 'top', formatter: (p) => moneyStr(p.data.real), color: C.ink, fontWeight: 600, fontSize: 12 },
					data: [{ value: r, real: r, itemStyle: { color: C.brand } }, { value: f, real: f, itemStyle: { color: C.bad } }, { value: r - f, real: r - f, itemStyle: { color: C.good } }] }
			]
		};
	});
	const catColor = (i) => [C.brand, '#6366F1', '#818CF8', '#A5B4FC', '#C7D2FE', '#E0E7FF'][i] ?? '#E0E7FF';
</script>

<svelte:head><title>Overview · CommerceIQ</title></svelte:head>

<PageHeader eyebrow="Overview" title="How the business is doing">
	{#if story}
		Revenue reached <b class="num text-ink">{moneyStr(story.k.revenue.value)}</b> from <b class="num text-ink">{int(story.k.orders.value)}</b> orders.
		<b class="text-brand">{story.cat.category}</b> brings in <b class="num text-ink">{pct(story.cat.share, 0)}</b> of it{#if story.best}, and <b class="text-ink">{monthLabel(story.best.month)}</b> was the strongest full month{/if}.
	{:else}Loading the latest numbers…{/if}
</PageHeader>

<State loading={res.loading && !res.data} error={res.error} empty={res.data?.empty} rows={3}>
	{#if d}
		<div class="grid grid-cols-2 gap-4 lg:grid-cols-3 xl:grid-cols-6 {res.loading ? 'opacity-60 transition-opacity' : ''}">
			<Kpi label="Revenue" value={d.kpis.revenue.value} spark={d.kpis.revenue.spark} delta={d.kpis.revenue.mom_pct} delay={0} hint="Gross revenue of non-cancelled orders" />
			<Kpi label="Profit" value={d.kpis.profit.value} spark={d.kpis.profit.spark} delta={d.kpis.profit.mom_pct} delay={50} />
			<Kpi label="Orders" kind="int" value={d.kpis.orders.value} spark={d.kpis.orders.spark} delta={d.kpis.orders.mom_pct} delay={100} />
			<Kpi label="Customers" kind="int" value={d.kpis.customers.value} spark={d.kpis.customers.spark} delta={d.kpis.customers.mom_pct} delay={150} />
			<Kpi label="Avg. order value" kind="rupee" value={d.kpis.aov.value} spark={d.kpis.aov.spark} delta={d.kpis.aov.mom_pct} delay={200} />
			<Kpi label="Return rate" kind="pct" value={d.kpis.return_rate.value} spark={d.kpis.return_rate.spark} delta={d.kpis.return_rate.mom_pct} invert delay={250} hint="Distinct returned orders ÷ orders" />
		</div>
		<p class="mt-2 flex items-center gap-1.5 text-xs text-muted"><Info size={12} />Changes compare the last full month with the month before. Partial months (data starts and ends mid-month) are never compared.</p>

		<div class="mt-5 grid gap-4 lg:grid-cols-3">
			<Card class="lg:col-span-2" eyebrow="Trend" title="Where revenue is heading" description="Solid line: complete months · dotted: partial months · dashed: 3-month forecast (indicative only)" delay={120}>
				{#snippet actions()}
					<div class="flex rounded-lg border border-line bg-slate-50 p-0.5">
						{#each Object.entries(metrics) as [k, l]}
							<button class="rounded-md px-2.5 py-1 text-xs font-medium transition-all {metric === k ? 'bg-white text-brand shadow-sm' : 'text-slate-500 hover:text-ink'}" onclick={() => (metric = k)}>{l}</button>
						{/each}
					</div>
				{/snippet}
				<Chart option={trend} height={310} />
			</Card>

			<Card eyebrow="Mix" title="Revenue by category" description="Share of total revenue" delay={170}>
				<div class="flex h-3 overflow-hidden rounded-full bg-slate-100">
					{#each d.by_category as c, i}<div class="h-full transition-all duration-700 first:rounded-l-full last:rounded-r-full" style="width:{c.share}%;background:{catColor(i)}" title="{c.category} {c.share.toFixed(1)}%"></div>{/each}
				</div>
				<ul class="mt-4 space-y-2.5">
					{#each d.by_category as c, i}
						<li class="flex items-center gap-2.5 text-sm"><span class="size-2.5 rounded-full" style="background:{catColor(i)}"></span><span class="flex-1 font-medium">{c.category}</span>
							<span class="num text-slate-500">{moneyStr(c.revenue)}</span><span class="num w-12 text-right font-semibold">{c.share.toFixed(1)}%</span></li>
					{/each}
				</ul>
			</Card>
		</div>

		<div class="mt-4 grid gap-4 lg:grid-cols-5">
			<Card class="lg:col-span-2" eyebrow="Regions" title="Where customers buy" description="Each tile is one state, shaded by revenue" delay={200}><StateMap rows={d.by_state} /></Card>
			<Card class="lg:col-span-3" eyebrow="Leaders" title="Top 10 products by revenue" description="Bar length is relative to the best seller" delay={240}>
				{@const top = d.top_products[0].revenue}
				<ol class="space-y-2">
					{#each d.top_products as p, i}
						<li class="group grid grid-cols-[22px_1fr_auto] items-center gap-3">
							<span class="num text-xs font-medium text-slate-400">{i + 1}</span>
							<div class="min-w-0"><div class="flex justify-between text-[13px]"><span class="truncate font-medium">{p.product_name}</span></div>
								<div class="mt-1 h-1.5 overflow-hidden rounded-full bg-slate-100"><div class="h-full rounded-full bg-gradient-to-r from-brand-2 to-brand transition-all duration-700 group-hover:brightness-110" style="width:{(p.revenue / top) * 100}%"></div></div></div>
							<span class="num text-[13px] font-semibold">{moneyStr(p.revenue)}</span>
						</li>
					{/each}
				</ol>
			</Card>
		</div>

		<div class="mt-4 grid gap-4 lg:grid-cols-5">
			<Card class="lg:col-span-3" eyebrow="Rhythm" title="When orders happen" description="Orders per weekday, month by month — darker means busier" delay={260}><Chart option={heat} height={236} /></Card>
			<Card class="lg:col-span-2" eyebrow="Reality check" title="From gross to net revenue" description="{int(d.returned_orders)} returned orders gave back {moneyStr(d.refunds)}" delay={300}><Chart option={bridge} height={236} /></Card>
		</div>
	{/if}
</State>
