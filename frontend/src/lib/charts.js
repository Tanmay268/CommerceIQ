// Modular ECharts (only what we use) + one consistent visual system for every chart.
import * as echarts from 'echarts/core';
import { LineChart, BarChart, ScatterChart, HeatmapChart, CustomChart } from 'echarts/charts';
import { GridComponent, TooltipComponent, LegendComponent, MarkLineComponent, MarkAreaComponent, MarkPointComponent, VisualMapComponent } from 'echarts/components';
import { CanvasRenderer } from 'echarts/renderers';
import { LegacyGridContainLabel } from 'echarts/features';

echarts.use([LineChart, BarChart, ScatterChart, HeatmapChart, CustomChart, GridComponent, TooltipComponent, LegendComponent, MarkLineComponent, MarkAreaComponent, MarkPointComponent, VisualMapComponent, CanvasRenderer, LegacyGridContainLabel]);

// Chart colour system: indigo is the voice, slate is the supporting cast. Emerald/red/amber only ever mean good/bad/warn.
export const C = {
	brand: '#4F46E5', brand2: '#6366F1', soft: '#C7D2FE', wash: '#EEF2FF',
	ink: '#0F172A', text: '#475569', muted: '#94A3B8', line: '#E2E8F0', grid: '#F1F5F9',
	good: '#10B981', bad: '#EF4444', warn: '#F59E0B', info: '#3B82F6',
	series: ['#4F46E5', '#0EA5E9', '#14B8A6', '#94A3B8', '#A5B4FC', '#CBD5E1']
};
export const seq = ['#EEF2FF', '#C7D2FE', '#A5B4FC', '#818CF8', '#6366F1', '#4F46E5', '#3730A3'];

export const tooltip = {
	backgroundColor: '#fff', borderColor: C.line, borderWidth: 1, padding: [10, 12], extraCssText: 'box-shadow:0 12px 32px -8px rgba(15,23,42,.18);border-radius:10px;',
	textStyle: { color: C.ink, fontSize: 12, fontFamily: 'Inter Variable, sans-serif' }, confine: true
};
export const axis = {
	axisLine: { lineStyle: { color: C.line } }, axisTick: { show: false },
	axisLabel: { color: C.muted, fontSize: 11, fontFamily: 'Inter Variable, sans-serif' }, splitLine: { lineStyle: { color: C.grid } }
};
export const base = { animationDuration: 900, animationEasing: 'cubicOut', textStyle: { fontFamily: 'Inter Variable, sans-serif' } };

/** Svelte action: <div use:chart={option}> - initialises, updates on change, resizes, disposes. */
export function chart(node, option) {
	const inst = echarts.init(node, null, { renderer: 'canvas' });
	inst.setOption({ ...base, ...option });
	const ro = new ResizeObserver(() => inst.resize());
	ro.observe(node);
	return {
		update(o) { inst.setOption({ ...base, ...o }, true); },
		destroy() { ro.disconnect(); inst.dispose(); }
	};
}
