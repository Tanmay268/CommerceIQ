<script>
	import { chart } from '#lib/charts.js';
	let { option, height = 300, class: klass = '' } = $props();
</script>

<div use:chart={option} style="height:{height}px" class="w-full {klass}"></div>
