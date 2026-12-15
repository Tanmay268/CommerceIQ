/** Svelte action: animate a number from 0 to `value` once (and between values later). format(v) -> string. */
export function countup(node, { value, format }) {
	let raf, shown = 0;
	const run = (to) => {
		cancelAnimationFrame(raf);
		const from = shown, t0 = performance.now(), dur = 1100;
		const reduce = matchMedia('(prefers-reduced-motion: reduce)').matches;
		const tick = (t) => {
			const k = reduce ? 1 : Math.min(1, (t - t0) / dur);
			const e = 1 - Math.pow(1 - k, 4);                    // ease-out quart: fast start, soft landing
			shown = from + (to - from) * e;
			node.textContent = format(shown);
			if (k < 1) raf = requestAnimationFrame(tick);
		};
		raf = requestAnimationFrame(tick);
	};
	run(value);
	return { update(p) { run(p.value); }, destroy() { cancelAnimationFrame(raf); } };
}
