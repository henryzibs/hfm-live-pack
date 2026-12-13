/* Henry Football Manager 1.8.0 – live data pack for NEW careers only.
   A small JSON "pack" (managers, which club each player is at, extra/main positions where open sources list them,
   and a few brand-new players) is merged onto the installed database when a new career starts.
   - Order: hosted pack (only if FM.LIVE_URL is set – nothing is hosted yet) and the pack bundled in the app (data/live-pack.json)
     are both checked; the newer valid one wins, then the plain installed database. Any download or check failure falls back
     to the next step (fail closed). The phone never calls a football API – it only fetches one static JSON file.
   - The download starts when the New career screen opens (not at app launch), so it is usually finished before a club is chosen.
   - Ratings, attributes, wages, values and contracts of existing players always stay as installed.
   - Existing saves are never touched (the merge only feeds FM.newGame).
   - The New career sheet shows one line: which data date is used and where it came from (downloaded / built into the app / installed data). */
(function (G) {
  'use strict';
  const FM = G.FM, UI = G.UI;
  // LIVE UPDATE ADDRESS – deliberately EMPTY: no host exists yet and none must be invented.
  // When a pack is hosted (see HOSTING.md), put its full https address here, e.g. 'https://<account>.github.io/<repo>/live-pack.json'
  // and make one new install. While this is '' the app uses only the pack built into the app.
  FM.LIVE_URL = FM.LIVE_URL || '';
  const BUNDLED = 'data/live-pack.json';
  const ONLINE_MS = 12000;      // whole download (connect + ~0.5-1 MB) on a slow mobile connection
  const LOCAL_MS = 15000;       // the file inside the app
  const MAX_BYTES = 8e6;        // a pack larger than this is not a pack
  const FRESH_MS = 10 * 60 * 1000; // a result older than this is fetched again when a new career is about to start
  const clone = o => JSON.parse(JSON.stringify(o));
  const POS = new Set(['GK', 'CB', 'LB', 'RB', 'DM', 'CM', 'AM', 'LM', 'RM', 'LW', 'RW', 'ST']);
  const MON = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
  const dstr = iso => { const m = /^(\d{4})-(\d{2})-(\d{2})/.exec(iso || ''); return m ? (+m[3]) + ' ' + MON[+m[2] - 1] + ' ' + m[1] : (iso || 'unknown date'); };
  const normName = s => String(s || '').normalize('NFKD').replace(/[\u0300-\u036f]/g, '').toLowerCase().replace(/[^a-z0-9]+/g, ' ').trim();

  // Fetch one JSON file. Online files get a cache-busting query + no-store, a size cap and a hard timeout.
  async function getJSON(url, ms, bust) {
    const ctl = typeof AbortController !== 'undefined' ? new AbortController() : null; const t = ctl ? setTimeout(() => ctl.abort(), ms) : 0;
    try {
      const u = bust ? url + (url.indexOf('?') < 0 ? '?' : '&') + 'cb=' + Date.now() : url;
      const r = await fetch(u, ctl ? { signal: ctl.signal, cache: 'no-store' } : { cache: 'no-store' });
      if (!r.ok) throw new Error('HTTP ' + r.status);
      const len = +r.headers.get('content-length'); if (len > MAX_BYTES) throw new Error('file too large');
      const txt = await r.text(); if (txt.length > MAX_BYTES) throw new Error('file too large');
      return JSON.parse(txt);
    } catch (e) { if (e && e.name === 'AbortError') throw new Error('timed out'); throw e; }
    finally { if (t) clearTimeout(t); }
  }
  // Which installed-database builds a pack may be used with.
  //  - pack.minDb (builder writes it from scripts/live_pack_compat.json): any installed database built on or after it is accepted,
  //    including newer ones (leagues added later). Records for clubs the installed database does not have are dropped, but only
  //    clubs the pack itself lists in pack.clubIds may be dropped; an id nobody knows is garbage and rejects the pack.
  //  - no minDb (older packs): the installed database must be exactly the one the pack was built for.
  // returns an error string or null
  function check(pack, db) {
    if (!pack || pack.kind !== 'hfm-live-pack' || pack.v !== 1) return 'not a live pack';
    if (!pack.dataAsOf || !/^\d{4}-\d{2}-\d{2}/.test(pack.dataAsOf)) return 'no date';
    const built = db.meta && db.meta.built;
    if (built && pack.dataAsOf < built) return 'older than the installed database';
    if (built && pack.minDb) { if (!/^\d{4}-\d{2}-\d{2}/.test(pack.minDb)) return 'bad compatibility range'; if (built < pack.minDb) return 'needs a newer installed database (' + pack.minDb + ' or later)'; }
    else if (built && pack.baseDb && pack.baseDb !== built) return 'built for a different database (' + pack.baseDb + ')';
    for (const k of ['moves', 'pos', 'newp']) if (pack[k] && !Array.isArray(pack[k])) return 'bad ' + k;
    if (pack.mgr && (typeof pack.mgr !== 'object' || Array.isArray(pack.mgr))) return 'bad managers';
    const clubs = new Set(db.clubs.map(c => c.id));
    let known = null;
    if (pack.clubIds) {
      if (!Array.isArray(pack.clubIds) || pack.clubIds.some(x => !Number.isInteger(x))) return 'bad club list';
      known = new Set(pack.clubIds);
      const shared = db.clubs.filter(c => known.has(c.id)).length; if (shared < db.clubs.length * 0.9) return 'club list does not match the installed database';
    }
    const okClub = c => clubs.has(c) || (known && known.has(c)); // unknown-to-app but known-to-pack = a league added later: dropped at merge
    if ((pack.moves || []).some(m => !m || !Number.isInteger(m.id) || !okClub(m.c))) return 'move to an unknown club';
    if ((pack.newp || []).some(p => !p || !okClub(p.c) || !POS.has(p.pos) || !(p.ovr >= 40 && p.ovr <= 99) || !p.a || !p.n)) return 'bad new player';
    if ((pack.pos || []).some(r => !r || (r.pos && !POS.has(r.pos)) || (r.add || []).some(x => !POS.has(x)))) return 'bad position';
    const inPack = known ? db.clubs.filter(c => known.has(c.id)) : db.clubs;
    const withMgr = inPack.filter(c => pack.mgr && pack.mgr[c.id]).length;
    if (withMgr < inPack.length * 0.5) return 'too few managers';
    return null;
  }
  // merge onto a copy of the installed db; returns { db, mgr, stats } or throws
  function merge(pack, db0) {
    const db = clone(db0); const byId = new Map(db.players.map(p => [p.id, p])); const st = { moves: 0, pos: 0, alt: 0, newp: 0, mgr: 0, skipped: 0, guard: 0, dropped: 0 };
    const moved = [];
    const cset = new Set(db.clubs.map(c => c.id)); const exact = !pack.minDb || pack.baseDb === (db0.meta && db0.meta.built); // exact = pack was built for this very database
    for (const m of pack.moves || []) { const p = byId.get(m.id); if (!cset.has(m.c)) { st.dropped++; continue; } // club of a league this install does not have
      if (!p || (m.tm && p.tm && m.tm !== p.tm) || p.c === m.c || (!exact && m.f != null && p.c !== m.f)) { st.skipped++; continue; } moved.push([p, p.c]); p.c = m.c; p.num = null; p.nsrc = null; p.live = 1; st.moves++; }
    // guard: no club may be left thin by the pack (min 18 players, 2 keepers); undo moves out of such a club
    const cnt = () => { const n = {}, g = {}; for (const p of db.players) { n[p.c] = (n[p.c] || 0) + 1; if (p.pos === 'GK') g[p.c] = (g[p.c] || 0) + 1; } return [n, g]; };
    for (let it = 0; it < 3; it++) { const [n, g] = cnt(); const thin = new Set(db.clubs.filter(c => (n[c.id] || 0) < 18 || (g[c.id] || 0) < 2).map(c => c.id)); if (!thin.size) break;
      for (const x of moved) if (thin.has(x[1]) && x[0].c !== x[1]) { x[0].c = x[1]; st.moves--; st.guard++; } }
    for (const r of pack.pos || []) { const p = byId.get(r.id); if (!p || (r.tm && p.tm && r.tm !== p.tm)) { st.skipped++; continue; }
      const alt = (p.alt || []).slice();
      if (r.pos && r.pos !== p.pos) { if (!alt.includes(p.pos)) alt.unshift(p.pos); p.pos = r.pos; st.pos++; }
      for (const x of r.add || []) if (x !== p.pos && !alt.includes(x)) { alt.push(x); st.alt++; }
      p.alt = alt.filter(x => x !== p.pos); }
    let nid = Math.max(...db.players.map(p => p.id)) + 1; const fcs = new Set(db.players.map(p => p.fc).filter(Boolean));
    const seen = new Set(db.players.map(p => normName(p.n) + '|' + p.dob));
    for (const p0 of pack.newp || []) { if (!cset.has(p0.c)) { st.dropped++; continue; } if ((p0.fc && fcs.has(p0.fc)) || seen.has(normName(p0.n) + '|' + p0.dob)) { st.skipped++; continue; } const p = clone(p0); delete p.wp; p.id = nid++; p.live = 1; db.players.push(p); fcs.add(p.fc); seen.add(normName(p.n) + '|' + p.dob); st.newp++; }
    const mgr = Object.assign({}, FM.REAL_MGR || {});
    for (const id in pack.mgr || {}) { const m = pack.mgr[id]; const n = m && (m.n || m); if (typeof n === 'string' && n.length >= 3 && n.length <= 40 && db.clubs.some(c => c.id === +id)) { if (mgr[id] !== n) st.mgr++; mgr[id] = n; } }
    db.meta = Object.assign({}, db.meta, { live: { asOf: pack.dataAsOf, built: pack.built, src: 'pack' } });
    return { db, mgr, stats: st };
  }
  FM.live180Check = check; FM.live180Merge = merge;
  // fetch + check + merge; never throws; resolves to { ok, from, asOf, stats, errs, db, mgr, onlineTried }
  // Both the hosted pack (if FM.LIVE_URL is a valid https address) and the pack inside the app are loaded and checked; the newer valid one is used.
  FM.live180Prepare = function (db, force) {
    if (FM._live180P && !force) return FM._live180P;
    const url = typeof FM.LIVE_URL === 'string' && /^https:\/\/[^\s]+$/i.test(FM.LIVE_URL) ? FM.LIVE_URL : '';
    FM._live180Res = null; FM._live180State = 'checking';
    const P = (async () => { const errs = []; const cands = [];
      const grab = async (from, u, ms, bust) => { try { const pack = await getJSON(u, ms, bust); const e = check(pack, db); if (e) errs.push(from + ': ' + e); else cands.push({ from, pack }); } catch (e) { errs.push(from + ': ' + (e && e.message || e)); } };
      const jobs = [grab('bundled', BUNDLED, LOCAL_MS, false)];
      if (url) { if (typeof navigator !== 'undefined' && navigator.onLine === false) errs.push('online: no internet connection'); else jobs.push(grab('online', url, ONLINE_MS, true)); }
      else if (FM.LIVE_URL) errs.push('online: update address is not a valid https address');
      await Promise.all(jobs);
      cands.sort((x, y) => (y.pack.dataAsOf > x.pack.dataAsOf ? 1 : y.pack.dataAsOf < x.pack.dataAsOf ? -1 : (y.from === 'online') - (x.from === 'online'))); // newest date first; a tie prefers the downloaded one
      for (const c of cands) { try { const r = merge(c.pack, db); return Object.assign({ ok: true, from: c.from, asOf: c.pack.dataAsOf, errs, onlineTried: !!url }, r); } catch (e) { errs.push(c.from + ': merge failed ' + (e && e.message || e)); } }
      return { ok: false, from: 'installed', errs, onlineTried: !!url };
    })().then(r => { r.t = Date.now(); if (FM._live180P === P) { FM._live180Res = r; FM._live180State = 'done'; } return r; }, () => { const r = { ok: false, from: 'installed', errs: ['unexpected error'], t: Date.now() }; if (FM._live180P === P) { FM._live180Res = r; FM._live180State = 'done'; } return r; });
    FM._live180P = P; return P;
  };
  // true when the last result should be fetched again before a career starts (old, or an update address is set but was not reached)
  const stale = () => { const r = FM._live180Res; if (!FM._live180P) return true; if (FM._live180State === 'checking') return false; return !r || Date.now() - (r.t || 0) > FRESH_MS || (!!FM.LIVE_URL && r.from !== 'online'); };
  // one line for the player: which data date is used and where it came from
  FM.live180Line = function () {
    const r = FM._live180Res; const inst = (UI.DB && UI.DB.meta && UI.DB.meta.built) || null;
    if (!r) return 'Squad data: checking for an update…';
    if (r.ok && r.from === 'online') return 'Squad data: ' + dstr(r.asOf) + ' · downloaded online just now';
    if (r.ok) return 'Squad data: ' + dstr(r.asOf) + ' · built into the app' + (r.onlineTried ? ' (online update not used)' : '');
    return 'Squad data: ' + dstr(inst) + ' · installed database (no update used)';
  };
  // NEW careers: use the merged db and managers while the world is built, then put the globals back
  const ng = FM.newGame;
  FM.newGame = function (db, cid, opts) {
    const L = FM._live180Use; const keep = FM.REAL_MGR; let S;
    if (L && L.ok && L.db) { db = L.db; FM.REAL_MGR = L.mgr; }
    try { S = ng.call(this, db, cid, opts); } finally { FM.REAL_MGR = keep; }
    S.data180 = L && L.ok ? { from: L.from, asOf: L.asOf, moves: L.stats.moves, mgr: L.stats.mgr, newp: L.stats.newp, pos: L.stats.pos + L.stats.alt, dropped: L.stats.dropped || 0 } : { from: 'installed', asOf: (UI.DB && UI.DB.meta && UI.DB.meta.built) || null, why: L && L.errs ? L.errs.join('; ') : null };
    if (L && L.ok) { S.mgrReal180 = L.mgr; // the save keeps its own copy of the managers it started with
      FM.mail(S, 'Squads updated', `This career starts with squads and managers checked against open sources on ${FM.fmtDate ? FM.fmtDate(FM.dayOf(+L.asOf.slice(0, 4), +L.asOf.slice(5, 7), +L.asOf.slice(8, 10)), true) : L.asOf} (${L.from === 'online' ? 'downloaded update' : 'update included in the app'}): ${L.stats.moves} players at a different club, ${L.stats.mgr} managers changed, ${L.stats.newp} new players, ${L.stats.pos + L.stats.alt} position updates. Ratings, wages and values are unchanged. New players have estimated ratings.`, { cat: 'board' }); }
    else if (L && !L.ok && FM.mail) FM.mail(S, 'Squad update not used', `This career starts with the squads and managers installed with the app (database of ${dstr(UI.DB && UI.DB.meta && UI.DB.meta.built)}). ${L.onlineTried ? 'The online update could not be used' : 'No update could be used'}${L.errs && L.errs.length ? ' (' + L.errs.slice(0, 2).join('; ') + ')' : ''}. Nothing else is affected.`, { cat: 'board' });
    return S;
  };
  // managers for clubs in a pack-started career keep coming from the save's own copy (never the global list)
  const mn = FM.mgrName; FM.mgrName = function (S, cid) { if (S && S.mgrReal180 && !(S.clubs[cid] && S.clubs[cid].mgr) && !(cid === S.user && !S.jobless) && !(S.vac || []).some(v => v.c === cid) && S.mgrReal180[cid]) return S.mgrReal180[cid]; return mn.apply(this, arguments); };
  // The download starts when the New career screen opens, so it is normally done before a club is picked.
  const warm = () => { try { if (UI.DB && stale()) FM.live180Prepare(UI.DB, !!FM._live180P); } catch (e) { } };
  const nc = UI.A.newCareer;
  UI.A.newCareer = function () { warm(); return nc.apply(this, arguments); };
  // the club sheet gets one small line about the data in use; it updates by itself when the check finishes
  const ncc = UI.A.ncClub;
  UI.A.ncClub = function () {
    warm(); const r = ncc.apply(this, arguments); const L = UI.top && UI.top();
    if (L && L.kind === 'sheet' && typeof L.render === 'function' && !L._d180) {
      L._d180 = 1; const rn = L.render;
      L.render = function () { const h = rn.apply(this, arguments);
        const line = `<div class="muted small" id="d180line" style="margin:0 0 10px">${(FM.live180Line() || '').replace(/&/g, '&amp;').replace(/</g, '&lt;')}</div>`;
        return typeof h === 'string' ? h.replace(/(<button class="big" data-a="startCareer")/, line + '$1') : h; };
      UI.reSheet(L);
      const P = FM._live180P; if (P) P.then(() => { const el = document.getElementById('d180line'); if (el && L.el && L.el.contains(el)) el.textContent = FM.live180Line(); });
    }
    return r;
  };
  // start career waits for the check (with a cap), then hands the result to FM.newGame
  const sc = UI.A.startCareer;
  UI.A.startCareer = function () { const args = arguments, self = this; const db = UI.DB;
    UI.busy(true, 'Checking for a squad update…');
    if (stale()) FM.live180Prepare(db, !!FM._live180P);
    const cap = new Promise(res => setTimeout(() => res({ ok: false, from: 'installed', errs: ['timed out'] }), 26000));
    Promise.race([FM.live180Prepare(db), cap]).then(L => { FM._live180Use = L; }).catch(() => { FM._live180Use = null; }).then(() => {
      UI.busy(false); try { sc.apply(self, args); } finally { setTimeout(() => { FM._live180Use = null; }, 5000); } });
  };
})(window);
