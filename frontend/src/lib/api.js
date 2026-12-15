export async function get(path, signal) {
	const r = await fetch(path, { signal });
	if (!r.ok) throw new Error((await r.json().catch(() => ({}))).detail || `Request failed (${r.status})`);
	return r.json();
}
export async function post(path, body) {
	const r = await fetch(path, { method: 'POST', headers: { 'content-type': 'application/json' }, body: JSON.stringify(body) });
	const j = await r.json().catch(() => ({}));
	if (!r.ok) throw new Error(j.detail || `Request failed (${r.status})`);
	return j;
}
