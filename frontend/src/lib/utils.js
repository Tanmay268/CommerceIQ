import { clsx } from 'clsx';
import { twMerge } from 'tailwind-merge';

export const cn = (...a) => twMerge(clsx(a));

/** Data strings (product names, categories...) must be escaped before going into tooltip or {@html} markup. */
export const esc = (v) => (v == null ? '' : String(v).replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c]));

/** Indian-style compact money: 71434202 -> {sym:'₹', n:'7.14', unit:'Cr'} */
export function money(v, digits = 2) {
	if (v == null) return { sym: '', n: 'n/a', unit: '' };
	const a = Math.abs(v), s = v < 0 ? '-' : '';
	if (a >= 1e7) return { sym: '₹', n: s + (a / 1e7).toFixed(digits), unit: 'Cr' };
	if (a >= 1e5) return { sym: '₹', n: s + (a / 1e5).toFixed(digits), unit: 'L' };
	if (a >= 1e3) return { sym: '₹', n: s + (a / 1e3).toFixed(1), unit: 'K' };
	return { sym: '₹', n: s + a.toFixed(0), unit: '' };
}
export const moneyStr = (v, d = 2) => { const m = money(v, d); return m.n === 'n/a' ? 'n/a' : `${m.sym}${m.n}${m.unit ? ' ' + m.unit : ''}`; };
export const int = (v) => (v == null ? 'n/a' : Math.round(v).toLocaleString('en-IN'));
export const pct = (v, d = 1) => (v == null ? 'n/a' : `${v.toFixed(d)}%`);
export const monthLabel = (iso) => new Date(iso + 'T00:00:00').toLocaleDateString('en-US', { month: 'short', year: '2-digit' });
export const dayLabel = (iso) => new Date(iso + 'T00:00:00').toLocaleDateString('en-US', { day: 'numeric', month: 'short' });
