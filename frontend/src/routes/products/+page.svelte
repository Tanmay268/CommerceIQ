<script>
	import { resource, queryString } from '#lib/state.svelte.js';
	import { C, tooltip, axis } from '#lib/charts.js';
	import { moneyStr, int, pct, esc } from '#lib/utils.js';
	import PageHeader from '#lib/components/PageHeader.svelte';
	import Card from '#lib/components/Card.svelte';
	import Kpi from '#lib/components/Kpi.svelte';
	import Chart from '#lib/components/Chart.svelte';
	import State from '#lib/components/State.svelte';
	import { Search, ArrowUpDown } from 'lucide-svelte';

	const res = resource(() => '/api/products' + queryString());
	const d = $derived(res.data && !res.data.empty ? res.data : null);
	let q = $state(''), sort = $state({ key: 'revenue', dir: -1 });
	const cats = $derived(d ? [...new Set(d.points.map((p) => p.category))] : []);

	const quad = $derived.by(() => {
		if (!d) return {};
		const mu = d.median_units, mp = d.median_profit;
		return {
			grid: { left: 8, right: 20, top: 40, bottom: 34, containLabel: true },
			legend: { top: 0, left: 0, icon: 'circle', itemWidth: 8, itemHeight: 8, textStyle: { color: C.text, fontSize: 12 } },
			tooltip: { ...tooltip, trigger: 'item', formatter: (p) => `<b>${esc(p.data[2])}</b><br/>${esc(p.seriesName)}<br/>${int(p.data[0])} units · profit ${moneyStr(p.data[1])}<br/>margin ${p.data[3] ?? 'n/a'}%` },
			xAxis: { type: 'value', scale: true, name: 'Units sold  →', nameLocation: 'middle', nameGap: 26, nameTextStyle: { color: C.muted, fontSize: 11 }, ...axis, splitLine: { show: false } },
			yAxis: { type: 'value', ...axis, nameTextStyle: { color: C.muted, fontSize: 11 }, axisLabel: { ...axis.axisLabel, formatter: (v) => moneyStr(v, 0).replace('₹', '') } },
			series: cats.map((c, i) => ({
				name: c, type: 'scatter', symbolSize: (v) => Math.min(22, 6 + Math.sqrt(v[4] || 1) * 0.45), itemStyle: { color: C.series[i % C.series.length], opacity: 0.78, borderColor: '#fff', borderWidth: 1.2 },
				emphasis: { itemStyle: { opacity: 1, borderColor: C.ink, borderWidth: 1.5 } },
				data: d.points.filter((p) => p.category === c).map((p) => [p.units_sold, p.profit, p.product_name, p.margin_pct, p.orders]),
				...(i === 0 ? { markLine: { silent: true, symbol: 'none', lineStyle: { color: C.muted, type: 'dashed' }, label: { color: C.muted, fontSize: 10, position: 'insideEndTop', formatter: (p) => (p.name || '') }, data: [{ xAxis: mu, name: 'median units' }, { yAxis: mp, name: 'median profit' }] } } : {})
			}))
		};
	});

	const rows = $derived.by(() => {
		if (!d) return [];
		const k = sort.key;
		return d.table.filter((r) => (r.product_name + r.category).toLowerCase().includes(q.toLowerCase()))
			.sort((a, b) => ((a[k] ?? -Infinity) > (b[k] ?? -Infinity) ? 1 : -1) * sort.dir);
	});
	const setSort = (k) => (sort = { key: k, dir: sort.key === k ? -sort.dir : -1 });
	const maxMargin = $derived(d ? Math.max(...d.categories.map((c) => c.margin_pct)) : 1);
</script>

<svelte:head><title>Products · CommerceIQ</title></svelte:head>

<PageHeader eyebrow="Products" title="What sells, what earns, what comes back">
	{#if d}Blended margin is <b class="num text-ink">{pct(d.kpis.blended_margin)}</b> across <b class="num text-ink">{int(d.kpis.units_sold)}</b> units. Products in the top-right of the map are your stars; bottom-right sells a lot but earns little.{:else}Loading…{/if}
</PageHeader>

<State loading={res.loading && !res.data} error={res.error} empty={res.data?.empty} rows={2}>
	{#if d}
		<div class="grid grid-cols-2 gap-4 lg:grid-cols-4 {res.loading ? 'opacity-60 transition-opacity' : ''}">
			<Kpi label="Revenue" value={d.kpis.revenue} delay={0} /><Kpi label="Profit" value={d.kpis.profit} delay={50} />
			<Kpi label="Blended margin" kind="pct" value={d.kpis.blended_margin} delay={100} /><Kpi label="Units sold" kind="int" value={d.kpis.units_sold} delay={150} />
		</div>

		<Card class="mt-5" eyebrow="Product map" title="Volume vs. profit" description="Each bubble is a product (size = number of orders). Dashed lines mark the median, splitting stars from laggards." delay={100}>
			<Chart option={quad} height={400} />
		</Card>

		<div class="mt-4 grid gap-4 lg:grid-cols-5">
			<Card class="lg:col-span-3" eyebrow="Categories" title="Profit and margin by category" delay={140}>
				<div class="overflow-x-auto"><table class="w-full min-w-[420px] text-sm">
					<thead><tr class="text-left text-xs text-muted"><th class="pb-2 font-medium">Category</th><th class="pb-2 text-right font-medium">Revenue</th><th class="pb-2 text-right font-medium">Profit</th><th class="w-[38%] pb-2 pl-6 font-medium">Margin</th></tr></thead>
					<tbody>
						{#each d.categories as c}
							<tr class="border-t border-slate-100"><td class="py-2.5 font-medium">{c.category}</td><td class="num py-2.5 text-right text-slate-600">{moneyStr(c.revenue)}</td><td class="num py-2.5 text-right font-semibold">{moneyStr(c.profit)}</td>
								<td class="py-2.5 pl-6"><div class="flex items-center gap-2"><div class="h-1.5 flex-1 overflow-hidden rounded-full bg-slate-100"><div class="h-full rounded-full bg-brand transition-all duration-700" style="width:{(c.margin_pct / maxMargin) * 100}%"></div></div><span class="num w-12 text-right text-xs font-medium">{c.margin_pct.toFixed(1)}%</span></div></td></tr>
						{/each}
					</tbody>
				</table></div>
			</Card>
			<Card class="lg:col-span-2" eyebrow="Watch list" title="Highest return rates" description="Products with at least 5 orders" delay={180}>
				<ul class="space-y-3">
					{#each d.high_returns as r}
						<li class="flex items-center gap-3"><div class="min-w-0 flex-1"><p class="truncate text-[13px] font-medium">{r.product_name}</p><p class="text-xs text-muted">{r.category} · {r.orders} orders</p></div>
							<span class="num rounded-md px-2 py-0.5 text-xs font-semibold {r.return_rate_pct >= 25 ? 'bg-red-50 text-red-700' : r.return_rate_pct >= 12 ? 'bg-amber-50 text-amber-700' : 'bg-slate-100 text-slate-600'}">{r.return_rate_pct.toFixed(1)}%</span></li>
					{/each}
				</ul>
			</Card>
		</div>

		<Card class="mt-4" eyebrow="Catalogue" title="All products" description="Top 60 by revenue · click a column to sort" delay={220} pad={false}>
			{#snippet actions()}
				<label class="relative"><Search size={14} class="absolute left-2.5 top-1/2 -translate-y-1/2 text-slate-400" /><input bind:value={q} placeholder="Filter products…" class="h-9 w-56 rounded-lg border border-line bg-white pl-8 pr-3 text-sm outline-none transition-colors placeholder:text-slate-400 focus:border-brand" /></label>
			{/snippet}
			<div class="max-h-[420px] overflow-auto px-3 pb-4 sm:px-5">
				<table class="w-full min-w-[640px] text-sm">
					<thead class="sticky top-0 bg-white"><tr class="text-left text-xs text-muted">
						{#each [['product_name', 'Product'], ['category', 'Category'], ['units_sold', 'Units'], ['revenue', 'Revenue'], ['profit', 'Profit'], ['margin_pct', 'Margin'], ['return_rate_pct', 'Returns']] as [k, l]}
							<th class="cursor-pointer select-none whitespace-nowrap py-2.5 font-medium hover:text-ink {k !== 'product_name' && k !== 'category' ? 'text-right' : ''}" onclick={() => setSort(k)}>{l}<ArrowUpDown size={11} class="ml-1 inline {sort.key === k ? 'text-brand' : 'opacity-30'}" /></th>
						{/each}</tr></thead>
					<tbody>
						{#each rows as r}
							<tr class="border-t border-slate-100 transition-colors hover:bg-brand-soft/40"><td class="max-w-[260px] truncate py-2 font-medium">{r.product_name}</td><td class="text-slate-500">{r.category}</td>
								<td class="num text-right">{int(r.units_sold)}</td><td class="num text-right">{moneyStr(r.revenue)}</td><td class="num text-right font-semibold">{moneyStr(r.profit)}</td>
								<td class="num text-right">{r.margin_pct == null ? 'n/a' : r.margin_pct.toFixed(1) + '%'}</td><td class="num text-right {r.return_rate_pct >= 25 ? 'font-semibold text-red-600' : ''}">{r.return_rate_pct.toFixed(1)}%</td></tr>
						{:else}<tr><td colspan="7" class="py-10 text-center text-muted">No products match “{q}”</td></tr>{/each}
					</tbody>
				</table>
			</div>
		</Card>
	{/if}
</State>
