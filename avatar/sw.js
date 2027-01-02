// Makes the avatar page a proper web app: it opens at once and works without a connection. Only this website's own files are kept here,
// so that they need not be loaded twice; nothing a visitor makes passes through. Its version is in its address (sw.js?v=...).
const V = new URL(location).searchParams.get('v') || 'x', AT = new URL('./', location).pathname, NEW = `avatar-page-${V}`, RUN = 'avatar-run-1', DEEP = 'avatar-3d-1';
const BIG = /^photo\/run\/|^assets\/.*\.(wasm|bin)$/; // the same in many versions: kept once for all of them
const say = r => { if (!r.ok) throw new Error(r.status); return r; };
/** From the net; an answer that is no good is not believed: asked once more, past the browser's own store. */
const net = async (u, o) => { const r = await fetch(u, o); return r.ok ? r : fetch(u, { ...o, cache: 'reload' }); };
const get = async (c, f) => { if (!await c.match(AT + f)) await c.put(AT + f, say(await net(AT + f))); };
/** The page and its programs, all of them (the list is written when the page is built). */
async function first() {
  const c = await caches.open(NEW), list = say(await fetch(`${AT}files.json?v=${V}`)), { need } = await list.clone().json();
  await c.put(`${AT}files.json`, list);
  await c.put(AT, say(await fetch(AT, { cache: 'no-cache' })));
  await Promise.all(need.map(f => get(c, f)));
}
/** What a face, a voice and an ear need besides the big models, asked for by the page once somebody has made something: then all of it works without a connection. */
async function rest() {
  const { later, run } = await say(await fetch(`${AT}files.json?v=${V}`)).json(), c = await caches.open(NEW), d = await caches.open(RUN);
  for (const f of run) await get(d, f);
  for (const f of later) await get(BIG.test(f) ? d : c, f);
}
/** The 3D part (3d/files.json: its files with their sums) has a store of its own. What is unchanged in a new version is not fetched again. */
let list3;
const deep = () => (list3 ??= (async () => {
  const c = await caches.open(DEEP), at = `${AT}3d/files.json`, old = await c.match(at);
  try { const r = say(await fetch(at, { cache: 'no-cache' })); await c.put(at, r.clone()); return await r.json(); } catch (e) { list3 = undefined; if (old) return old.json(); throw e; }
})());
const sum3 = (f, l) => `${AT}3d/${f}?sum=${l[f][0]}`;
async function solid(f) {
  const l = await deep();
  if (!l[f]) return fetch(`${AT}3d/${f}`);
  const c = await caches.open(DEEP), k = sum3(f, l), old = await c.match(k);
  if (old) return old;
  const r = await net(`${AT}3d/${f}`, { cache: 'no-cache' });
  if (r.status === 200) await c.put(k, r.clone()).catch(() => {});
  return r;
}
/** All of it that the buttons need, for a visitor without a connection; then what an older version left behind goes. */
async function rest3(share) {
  list3 = undefined;
  const l = await deep(), c = await caches.open(DEEP), todo = Object.keys(l).filter(f => l[f][2]), all = todo.reduce((a, f) => a + l[f][1], 0);
  let n = 0;
  await Promise.all([0, 1, 2, 3].map(async () => { for (let f; (f = todo.shift()) !== undefined;) { const k = sum3(f, l); if (!(await c.match(k))) await c.put(k, say(await net(`${AT}3d/${f}`, { cache: 'no-cache' }))); n += l[f][1]; share?.(n / all); } }));
  const now = new Set(Object.keys(l).map(f => new URL(sum3(f, l), location).href));
  for (const k of await c.keys()) if (k.url.includes('?sum=') && !now.has(k.url)) await c.delete(k);
}
addEventListener('message', e => { if (e.data?.solid) e.waitUntil(rest3(p => e.ports[0]?.postMessage(p)).then(() => true, x => (console.warn('3d', x), false)).then(ok => e.ports[0]?.postMessage(ok))); });
addEventListener('message', e => { if (e.data === 'all' || e.data?.all) e.waitUntil(rest().then(() => true, () => false).then(ok => e.ports[0]?.postMessage(ok))); });
addEventListener('install', e => e.waitUntil(first().then(() => skipWaiting())));
// The version before stays until the next one: a page that is still open may need its files.
addEventListener('activate', e => e.waitUntil((async () => { const old = (await caches.keys()).filter(k => k.startsWith('avatar-page-') && k !== NEW); await Promise.all(old.slice(0, -1).map(k => caches.delete(k)));
  try { const { run, later } = await (await (await caches.open(NEW)).match(AT + 'files.json')).json(), now = new Set([...run, ...later].map(f => AT + f)), d = await caches.open(RUN); for (const k of await d.keys()) if (!now.has(new URL(k.url).pathname)) await d.delete(k); } catch { /* Next time. */ }
  await clients.claim(); })()));

/** From the store, else from the net and into the store. The picture of a person is the same whatever version is asked for. */
async function kept(request, name) {
  const c = await caches.open(name), old = await c.match(request, { ignoreSearch: name === NEW });
  if (old) return old;
  const r = await net(request.url, { credentials: 'same-origin' });
  if (r.status === 200) await c.put(request.url, r.clone()).catch(() => {});
  return r;
}
/** A film is asked for in parts, and kept as a whole. */
async function film(request) {
  const r = await kept(request, NEW), want = /^bytes=(\d*)-(\d*)$/.exec(request.headers.get('range') || '');
  if (!r.ok || !want || (!want[1] && !want[2])) return r;
  const b = await r.arrayBuffer(), n = b.byteLength, from = want[1] ? +want[1] : Math.max(0, n - +want[2]), to = want[1] && want[2] ? Math.min(+want[2], n - 1) : n - 1, head = { 'Content-Type': 'video/mp4', 'Accept-Ranges': 'bytes' };
  if (from > to || from >= n) return new Response(null, { status: 416, headers: { ...head, 'Content-Range': `bytes */${n}` } });
  return new Response(b.slice(from, to + 1), { status: 206, headers: { ...head, 'Content-Range': `bytes ${from}-${to}/${n}`, 'Content-Length': String(to - from + 1) } });
}
/** The page itself: the newest one, or the one from last time if there is no connection. */
async function page(request) {
  const c = await caches.open(NEW), old = () => c.match(AT);
  try { const late = new Promise((_, no) => setTimeout(no, 4000)), r = await ((await old()) ? Promise.race([fetch(request), late]) : fetch(request)); return r.ok || r.redirected ? r : await old() || r; } catch (e) { const o = await old(); if (o) return o; throw e; }
}
addEventListener('fetch', e => {
  const { request } = e, u = new URL(request.url), f = u.pathname.slice(AT.length);
  if (request.method !== 'GET' || u.origin !== location.origin || !u.pathname.startsWith(AT)) return; // words of a talk and everything elsewhere: not our business
  if (f.startsWith('3d/')) { if (!request.headers.has('range')) e.respondWith(solid(f.slice(3))); return; }
  if (request.mode === 'navigate') { if (!f || f === 'index.html') e.respondWith(page(request)); return; }
  if (/^people\/[\w-]+\.mp4$/.test(f)) e.respondWith(film(request));
  else if (request.headers.has('range')) return;
  else if (BIG.test(f)) e.respondWith(kept(request, RUN));
  else if (/^(assets|people|say|photo\/py)\/|^(words\.txt|app\.webmanifest|icon-[\w-]+\.png)$/.test(f)) e.respondWith(kept(request, NEW)); // the big models keep themselves (photo/files.ts, speech/*.ts)
});
