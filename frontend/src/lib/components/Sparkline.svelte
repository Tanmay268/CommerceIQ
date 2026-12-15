<script>
	let { data = [], width = 120, height = 36, color = '#4F46E5', partialLast = false } = $props();
	const id = 'g' + Math.random().toString(36).slice(2, 8);
	const geo = $derived.by(() => {
		if (data.length < 2) return null;
		const min = Math.min(...data), max = Math.max(...data), span = max - min || 1, pad = 3;
		const pts = data.map((v, i) => [pad + (i / (data.length - 1)) * (width - pad * 2), height - pad - ((v - min) / span) * (height - pad * 2)]);
		const line = pts.map((p, i) => (i ? 'L' : 'M') + p[0].toFixed(1) + ' ' + p[1].toFixed(1)).join(' ');
		return { line, area: line + ` L${pts.at(-1)[0]} ${height} L${pts[0][0]} ${height} Z`, last: pts.at(-1) };
	});
</script>

{#if geo}
	<svg {width} {height} viewBox="0 0 {width} {height}" class="overflow-visible" aria-hidden="true">
		<defs>
			<linearGradient id={id} x1="0" y1="0" x2="0" y2="1">
				<stop offset="0" stop-color={color} stop-opacity="0.22" />
				<stop offset="1" stop-color={color} stop-opacity="0" />
			</linearGradient>
		</defs>
		<path d={geo.area} fill="url(#{id})" />
		<path d={geo.line} fill="none" stroke={color} stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" pathLength="1" style="stroke-dasharray:1;stroke-dashoffset:1;animation:draw 1.2s .2s cubic-bezier(.22,1,.36,1) forwards" />
		<circle cx={geo.last[0]} cy={geo.last[1]} r="2.6" fill="#fff" stroke={color} stroke-width="1.6" />
	</svg>
{/if}

<style>
	@keyframes draw { to { stroke-dashoffset: 0; } }
</style>
