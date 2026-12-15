<script>
	import { page } from '$app/state';
	import { tick } from 'svelte';
	import { post, get } from '#lib/api.js';
	import { C, tooltip, axis } from '#lib/charts.js';
	import { int, moneyStr } from '#lib/utils.js';
	import PageHeader from '#lib/components/PageHeader.svelte';
	import Card from '#lib/components/Card.svelte';
	import Chart from '#lib/components/Chart.svelte';
	import { Sparkles, ArrowUp, Database, ChevronRight, ShieldAlert, Play, Table2 } from 'lucide-svelte';

	let tab = $state(page.url.searchParams.get('tab') === 'explore' ? 'explore' : 'ask');
	let askOn = $state(true);
	get('/api/health').then((h) => { askOn = h.ask !== false; if (!askOn) tab = 'explore'; }).catch(() => {});
	// ---------------- ask ----------------
	let msgs = $state([]), input = $state(''), busy = $state(false), box = $state();
	const ideas = ['What is our total revenue?', 'Top 5 categories by revenue', 'Which state has the highest return rate?', 'How is CAC defined?', 'Monthly revenue trend'];
	async function send(text = input) {
		text = text.trim(); if (!text || busy) return;
		input = ''; busy = true;
		msgs.push({ role: 'user', text });
		const history = msgs.filter((m) => m.role !== 'error').slice(0, -1).slice(-6).map((m) => ({ role: m.role === 'user' ? 'user' : 'assistant', content: m.text }));
		await tick(); box?.scrollTo({ top: 1e6, behavior: 'smooth' });
		try { const r = await post('/api/ask', { question: text, history }); msgs.push({ role: 'ai', ...r }); }
		catch (e) { msgs.push({ role: 'error', text: e.message }); }
		busy = false; await tick(); box?.scrollTo({ top: 1e6, behavior: 'smooth' });
	}
	const cell = (v) => (typeof v === 'number' ? (Number.isInteger(v) ? v.toLocaleString('en-IN') : v.toLocaleString('en-IN', { maximumFractionDigits: 2 })) : (v ?? '—'));

	// ---------------- explore ----------------
	let catalog = $state([]), base = $state('sales'), picked = $state(['revenue']), groupBy = $state(['category']), limit = $state(10), out = $state(null), err = $state(null), running = $state(false);
	get('/api/catalog').then((c) => (catalog = c)).catch(() => {});
	const cur = $derived(catalog.find((b) => b.base === base));
	function switchBase(b) { base = b; const c = catalog.find((x) => x.base === b); picked = [c.metrics[0].name]; groupBy = [c.dimensions.includes('category') ? 'category' : c.dimensions[0]]; out = null; }
	const toggle = (arr, v) => (arr.includes(v) ? arr.filter((x) => x !== v) : [...arr, v]);
	async function run() {
		running = true; err = null;
		try { out = await post('/api/query', { metrics: picked, group_by: groupBy.slice(0, 3), limit }); } catch (e) { err = e.message; out = null; }
		running = false;
	}
	const exChart = $derived.by(() => {
		if (!out || out.rows.length < 2 || !groupBy.length) return null;
		const ci = groupBy.length, time = ['month', 'week', 'date'].includes(groupBy[0]);
		const rows = time ? [...out.rows].sort((a, b) => (a[0] > b[0] ? 1 : -1)) : out.rows.slice(0, 15);
		const label = (r) => groupBy.map((_, i) => String(r[i]).slice(0, 18)).join(' · ');
		return time ? { grid: { left: 8, right: 16, top: 16, bottom: 6, containLabel: true }, tooltip: { ...tooltip, trigger: 'axis' }, xAxis: { type: 'category', data: rows.map((r) => String(r[0]).slice(0, 10)), ...axis }, yAxis: { type: 'value', ...axis },
			series: [{ type: 'line', smooth: 0.25, data: rows.map((r) => r[ci]), lineStyle: { color: C.brand, width: 2.6 }, itemStyle: { color: C.brand }, areaStyle: { color: 'rgba(79,70,229,.10)' } }] }
			: { grid: { left: 8, right: 36, top: 8, bottom: 6, containLabel: true }, tooltip: { ...tooltip, trigger: 'axis', axisPointer: { type: 'shadow' } }, xAxis: { type: 'value', ...axis, axisLabel: { ...axis.axisLabel, formatter: (v) => (v >= 1e5 ? moneyStr(v, 0).replace('₹', '') : v) } }, yAxis: { type: 'category', inverse: true, data: rows.map(label), ...axis, axisLabel: { ...axis.axisLabel, color: C.text } },
			series: [{ type: 'bar', data: rows.map((r) => r[ci]), barWidth: '58%', itemStyle: { color: C.brand, borderRadius: [0, 5, 5, 0] }, emphasis: { itemStyle: { color: C.brand2 } } }] };
	});
</script>

<svelte:head><title>Ask · CommerceIQ</title></svelte:head>

<PageHeader eyebrow="Ask" title="Ask your data anything">
	Plain-English questions are answered from real query results — every number is traceable to the SQL behind it. Customer names and personal data are never exposed.
</PageHeader>

<div class="mb-5 inline-flex rounded-lg border border-line bg-white p-0.5">
	{#each [['ask', 'Ask in English', Sparkles], ['explore', 'Explore metrics', Table2]].filter(([k]) => askOn || k !== 'ask') as [k, l, Ic]}
		<button class="flex items-center gap-1.5 rounded-md px-3.5 py-1.5 text-[13px] font-medium transition-all {tab === k ? 'bg-brand text-white shadow-sm' : 'text-slate-600 hover:text-ink'}" onclick={() => (tab = k)}><Ic size={14} />{l}</button>
	{/each}
</div>

{#if tab === 'ask'}
	<div class="card flex h-[calc(100vh-330px)] min-h-[460px] flex-col overflow-hidden animate-fade-up">
		<div bind:this={box} class="flex-1 space-y-5 overflow-auto p-6">
			{#if !msgs.length}
				<div class="mx-auto mt-6 max-w-xl text-center">
					<span class="mx-auto grid size-12 place-items-center rounded-2xl bg-brand-soft text-brand"><Sparkles size={22} /></span>
					<h2 class="mt-4 text-xl font-semibold tracking-[-0.01em]">What would you like to know?</h2>
					<p class="mt-1 text-sm text-muted">Try one of these, or type your own.</p>
					<div class="mt-5 flex flex-wrap justify-center gap-2">{#each ideas as s}<button class="rounded-full border border-line bg-white px-3.5 py-1.5 text-[13px] text-slate-700 transition-all hover:-translate-y-px hover:border-brand/40 hover:bg-brand-soft hover:text-brand" onclick={() => send(s)}>{s}</button>{/each}</div>
				</div>
			{/if}
			{#each msgs as m}
				{#if m.role === 'user'}
					<div class="flex justify-end animate-fade-up" style="animation-duration:.3s"><p class="max-w-[88%] sm:max-w-[75%] rounded-2xl rounded-br-md bg-brand px-4 py-2.5 text-[14.5px] text-white">{m.text}</p></div>
				{:else if m.role === 'error'}
					<div class="flex gap-3 animate-fade-up"><span class="grid size-8 shrink-0 place-items-center rounded-full bg-red-50 text-red-500"><ShieldAlert size={16} /></span><p class="text-sm text-red-700">{m.text}</p></div>
				{:else}
					<div class="flex gap-3 animate-fade-up">
						<span class="grid size-8 shrink-0 place-items-center rounded-full bg-brand-soft text-brand"><Sparkles size={15} /></span>
						<div class="min-w-0 flex-1 space-y-3">
							<p class="text-[15px] leading-relaxed text-ink">{m.text}</p>
							{#if m.error}<p class="rounded-lg bg-amber-50 px-3 py-2 text-xs text-amber-800">The language model isn't reachable ({m.error.split(':')[0]}). Start Ollama, or use <button class="font-semibold underline" onclick={() => (tab = 'explore')}>Explore metrics</button> — it works without an AI model.</p>{/if}
							{#if m.table?.rows?.length}
								<div class="max-h-60 overflow-auto rounded-lg border border-line"><table class="w-full text-[13px]"><thead class="sticky top-0 bg-slate-50 text-left text-xs text-muted"><tr>{#each m.table.columns as c}<th class="px-3 py-2 font-medium">{c}</th>{/each}</tr></thead>
									<tbody>{#each m.table.rows.slice(0, 12) as r}<tr class="border-t border-slate-100">{#each r as v}<td class="num px-3 py-1.5">{cell(v)}</td>{/each}</tr>{/each}</tbody></table></div>
							{/if}
							{#if m.steps?.length}
								<details class="group text-xs"><summary class="flex w-fit cursor-pointer list-none items-center gap-1.5 rounded-md bg-slate-100 px-2 py-1 font-medium text-slate-600 hover:bg-slate-200"><ChevronRight size={12} class="transition-transform group-open:rotate-90" /><Database size={12} />How this was computed · {m.steps.length} step{m.steps.length > 1 ? 's' : ''} · {m.seconds?.toFixed(1)}s</summary>
									<div class="mt-2 space-y-2">{#each m.steps as s}<div class="rounded-lg border border-line bg-slate-50 p-3"><p class="font-semibold {s.ok ? 'text-slate-700' : 'text-red-600'}">{s.tool} {s.ok ? '' : '· rejected'}</p>{#if s.sql}<pre class="mt-1.5 overflow-auto whitespace-pre-wrap font-mono text-[11.5px] leading-relaxed text-slate-600">{s.sql}</pre>{/if}{#if s.error}<p class="mt-1 text-red-600">{s.error}</p>{/if}</div>{/each}
										{#if m.sources?.length}<p class="text-muted">Sources: {m.sources.join(', ')}</p>{/if}</div></details>
							{/if}
						</div>
					</div>
				{/if}
			{/each}
			{#if busy}<div class="flex items-center gap-3"><span class="grid size-8 place-items-center rounded-full bg-brand-soft text-brand"><Sparkles size={15} /></span><span class="flex gap-1">{#each [0, 1, 2] as i}<span class="size-2 animate-bounce rounded-full bg-brand/50" style="animation-delay:{i * 120}ms"></span>{/each}</span><span class="text-xs text-muted">Querying the warehouse…</span></div>{/if}
		</div>
		<form class="border-t border-line bg-slate-50/60 p-3" onsubmit={(e) => { e.preventDefault(); send(); }}>
			<div class="flex items-center gap-2 rounded-xl border border-line bg-white px-3 shadow-sm transition-colors focus-within:border-brand/50 focus-within:ring-4 focus-within:ring-brand/10">
				<input bind:value={input} placeholder="Ask about revenue, customers, returns, marketing…" class="h-12 flex-1 bg-transparent text-[15px] outline-none placeholder:text-slate-400" maxlength="500" />
				<button class="grid size-8 place-items-center rounded-lg bg-brand text-white transition-all hover:bg-brand-2 disabled:bg-slate-200 disabled:text-slate-400" disabled={busy || !input.trim()} aria-label="Send"><ArrowUp size={16} strokeWidth={2.5} /></button>
			</div>
		</form>
	</div>
{:else}
	<div class="grid gap-4 lg:grid-cols-3">
		<Card eyebrow="Builder" title="Pick what to measure" description="Uses the governed metric definitions — the same numbers as everywhere else." delay={0}>
			<div class="mb-4 flex rounded-lg bg-slate-100 p-0.5">{#each catalog as b}<button class="flex-1 rounded-md py-1.5 text-xs font-medium capitalize transition-all {base === b.base ? 'bg-white text-brand shadow-sm' : 'text-slate-500'}" onclick={() => switchBase(b.base)}>{b.base}</button>{/each}</div>
			{#if cur}
				<p class="mb-1.5 text-[11px] font-semibold uppercase tracking-wide text-muted">Metrics</p>
				<div class="mb-4 flex max-h-40 flex-wrap gap-1.5 overflow-auto">{#each cur.metrics as m}<button title={m.description} class="rounded-md border px-2 py-1 text-xs transition-colors {picked.includes(m.name) ? 'border-brand bg-brand-soft font-medium text-brand' : 'border-line text-slate-600 hover:border-slate-300'}" onclick={() => (picked = toggle(picked, m.name))}>{m.name}</button>{/each}</div>
				<p class="mb-1.5 text-[11px] font-semibold uppercase tracking-wide text-muted">Break down by (max 3)</p>
				<div class="mb-4 flex max-h-32 flex-wrap gap-1.5 overflow-auto">{#each cur.dimensions as dm}<button class="rounded-md border px-2 py-1 text-xs transition-colors {groupBy.includes(dm) ? 'border-brand bg-brand-soft font-medium text-brand' : 'border-line text-slate-600 hover:border-slate-300'}" onclick={() => (groupBy = toggle(groupBy, dm))}>{dm}</button>{/each}</div>
				<label class="mb-4 flex items-center justify-between text-sm"><span class="text-slate-600">Rows</span><select bind:value={limit} class="h-8 rounded-md border border-line bg-white px-2 text-sm"><option>5</option><option>10</option><option>25</option><option>50</option></select></label>
				<button class="flex h-10 w-full items-center justify-center gap-2 rounded-lg bg-brand text-sm font-semibold text-white shadow-[0_6px_16px_-6px_rgba(79,70,229,.6)] transition-all hover:bg-brand-2 active:scale-[.98] disabled:opacity-50" disabled={!picked.length || running} onclick={run}><Play size={14} fill="currentColor" />{running ? 'Running…' : 'Run query'}</button>
			{:else}<div class="skeleton h-48"></div>{/if}
		</Card>
		<div class="space-y-4 lg:col-span-2">
			{#if err}<div class="card border-red-200 bg-red-50/50 p-4 text-sm text-red-700">{err}</div>{/if}
			{#if !out && !err}<div class="card grid h-72 place-items-center text-center text-sm text-muted"><div><Table2 size={30} class="mx-auto mb-2 text-slate-300" />Choose metrics and press <b>Run query</b></div></div>{/if}
			{#if out}
				{#if exChart}<Card eyebrow="Result" title="Chart" delay={0}><Chart option={exChart} height={Math.max(220, Math.min(out.rows.length, 15) * 26 + 40)} /></Card>{/if}
				<Card eyebrow="Result" title="{out.rows.length} rows" description="Data set: {out.base}" delay={40} pad={false}>
					<div class="max-h-80 overflow-auto px-5 pb-4"><table class="w-full text-sm"><thead class="sticky top-0 bg-white text-left text-xs text-muted"><tr>{#each out.columns as c}<th class="py-2 pr-4 font-medium">{c}</th>{/each}</tr></thead>
						<tbody>{#each out.rows as r}<tr class="border-t border-slate-100 hover:bg-brand-soft/40">{#each r as v}<td class="num py-2 pr-4">{cell(v)}</td>{/each}</tr>{/each}</tbody></table></div>
					<details class="border-t border-line px-5 py-3 text-xs"><summary class="cursor-pointer font-medium text-slate-600">Show generated SQL</summary><pre class="mt-2 overflow-auto font-mono text-[11.5px] leading-relaxed text-slate-600">{out.sql}</pre></details>
				</Card>
			{/if}
		</div>
	</div>
{/if}
