/* DEMO: sostituisce le chiamate /api con risposte registrate dall'app vera su dati SINTETICI.
   Reali: COT (CFTC) e calendario economico. Simulati: prezzi, candele, segnali, statistiche, backtest. */
(function () {
  const realFetch = window.fetch.bind(window);
  let D = null, DELTA = 0;
  const ready = realFetch('demo-data.json').then(r => r.json()).then(j => { D = j; DELTA = Date.now() - new Date(j.build_now).getTime(); init(); });
  const ISO = /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}/;
  const shift = o => { if (typeof o === 'string') { if (ISO.test(o) && o.length >= 19) { const t = Date.parse(o); if (!isNaN(t)) return new Date(t + DELTA).toISOString(); } return o; } if (Array.isArray(o)) return o.map(shift); if (o && typeof o === 'object') { const r = {}; for (const k in o) r[k] = shift(o[k]); return r; } return o; };
  const clone = o => JSON.parse(JSON.stringify(o));
  const res = (body, status = 200) => new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } });
  const ACTIVE = ['pending', 'open', 'tp1', 'tp2'];
  const st = { signals: [], mode: 'paper', settings: null, notify: null, news: null, runs: [], px: 0, ref: 0, wfAt: 0 };
  function init() {
    const R = D.responses;
    st.signals = clone(R['/signals?limit=100'].signals); st.settings = clone(R['/settings']); st.notify = clone(R['/settings'].notify);
    st.news = clone(R['/news/upcoming?hours=96']); const s = R['/summary']; st.px = s.price.mid; st.ref = s.change ? s.change.reference : s.price.mid;
  }
  /** Radar della demo: riflette le impostazioni modificate dall'utente (stesse regole dell'app vera, dati registrati). */
  function radarView(r) {
    const S = st.settings, rd = S.radar, m = r.modules;
    r.params = { ...r.params, ...rd }; r.enabled = rd.enabled;
    m.A.enabled = { tokyo: rd.sess_tokyo, london: rd.sess_london, newyork: rd.sess_newyork }; m.A.filter_on = rd.session_filter; m.A.post_kz_penalty = rd.post_kz_penalty; m.A.post_kz_minutes = rd.post_kz_minutes;
    m.A.time_decay = { active: true, validity_bars: S.strategy.validity_bars, tp1_before_entry: S.decay.tp1_before_entry, liquidity_check: S.decay.liquidity_check };
    m.F.risk.tp_split = S.risk.tp_split; m.F.costs.tp_split = S.risk.tp_split; m.F.costs.breakeven_after_tp1 = S.risk.breakeven_after_tp1; m.F.costs.breakeven_net = S.risk.breakeven_net;
    if (Date.now() - st.wfAt < 3000) m.G.walkforward = { state: 'running', message: 'Walk-Forward in corso', validated: false, gate: m.G.walkforward.gate };
    return r;
  }
  function pick(path) {
    const R = D.responses, u = new URL(path, 'http://x'), p = u.pathname;
    if (R[path]) return R[path];
    if (p === '/analysis/smc/chart') { u.searchParams.delete('until'); const k = p + '?' + u.searchParams.toString(); if (R[k]) return R[k]; }
    return R[p] || null;
  }
  async function handle(path, o) {
    const m = (o.method || 'GET').toUpperCase(), u = new URL(path, 'http://x'), p = u.pathname, R = D.responses;
    let body = {}; try { body = o.body ? JSON.parse(o.body) : {}; } catch (e) { /* vuoto */ }
    if (p === '/auth/me') return res({ authenticated: true, auth_required: false });
    if (m === 'GET') {
      if (p === '/summary') {
        const s = shift(clone(R['/summary'])); st.px = +(st.px + (Math.random() - 0.5) * 0.5).toFixed(2); const now = new Date(Date.now() - 3000).toISOString();
        s.provider = 'demo (dati sintetici)'; s.mode = st.mode; s.price.mid = st.px; s.price.last_update = now; s.feed.provider = 'demo'; if (s.feed.tick) { s.feed.tick.mid = String(st.px); s.feed.tick.received_at = now; }
        s.change = { abs: st.px - st.ref, pct: 100 * (st.px - st.ref) / st.ref, reference: st.ref, since: now, basis: "dall'apertura della sessione di trading (17:00 New York) · DEMO" };
        s.active_signals = st.signals.filter(x => ACTIVE.includes(x.status)).map(shift); return res(s);
      }
      if (p === '/radar') return res(radarView(shift(clone(R['/radar']))));
      if (p === '/radar/walkforward') { const w = shift(clone(R['/radar/walkforward'])); return res(Date.now() - st.wfAt < 3000 ? { state: 'running', message: 'Walk-Forward in corso' } : w); }
      if (p === '/radar/excursions' && !u.search) return res(clone(R['/radar'].modules.H));
      if (p === '/analysis/sessions') {
        const t0 = u.searchParams.get('t_from'); if (!t0) return res(shift(clone(R['/analysis/sessions'])));
        const orig = Date.parse(t0) - DELTA;
        for (const k of Object.keys(R)) { if (!k.startsWith('sessions|')) continue; const [, tf, lim] = k.split('|'), ch = R['/analysis/smc/chart?timeframe=' + tf + '&limit=' + lim]; if (ch && ch.candles.length && Math.abs(Date.parse(ch.candles[0].t) - orig) < 1000) return res(shift(clone(R[k]))); }
        return res({ detail: 'intervallo non disponibile nella demo' }, 404);
      }
      if (p === '/signals') { const stt = u.searchParams.get('status'); let l = st.signals; if (stt === 'active') l = l.filter(x => ACTIVE.includes(x.status)); else if (stt) l = l.filter(x => x.status === stt); return res({ signals: shift(clone(l)) }); }
      const sm = p.match(/^\/signals\/(\d+)$/); if (sm) { const x = R[p]; if (!x) return res({ detail: 'segnale non trovato' }, 404); const cur = st.signals.find(y => y.id === +sm[1]); const d = shift(clone(x)); if (cur) d.status = cur.status; return res(d); }
      if (p === '/journal') { const j = shift(clone(R['/journal?limit=200'])); j.journal.forEach(e => { const c = st.signals.find(y => y.id === e.id); if (c) e.status = c.status; }); return res(j); }
      if (p === '/settings') { const s = clone(st.settings); s.notify = clone(st.notify); s.mode = st.mode; return res(s); }
      if (p === '/news/upcoming') return res(st.news);
      if (p === '/flow/cot') return res(R['/flow/cot?weeks=52']);
      if (p === '/backtests') { const b = shift(clone(R['/backtests'])); b.backtests = [...st.runs.map(r => r.listItem()), ...b.backtests]; return res(b); }
      const bm = p.match(/^\/backtests\/(\d+)$/); if (bm) { const mine = st.runs.find(r => r.id === +bm[1]); if (mine) return res(mine.detail()); const k = Object.keys(R).find(x => x.startsWith('/backtests/') && x.endsWith('/' + bm[1])); return k ? res(shift(clone(R[k]))) : res({ detail: 'backtest non trovato' }, 404); }
      if (p === '/system/status') { const s = shift(clone(R['/system/status'])); s.provider = 'demo'; s.mode = st.mode; s.telegram = { configured: false, pending: 0, failed: 0 }; s.recent_access = []; s.backup = { available: true, dir: '/backups', count: 14, latest: 'davicash-demo.sql.gz', size_mb: 1.8, age_hours: 6.2 }; return res(s); }
      let q = pick(path); if (p === '/analysis/smc/chart' && u.searchParams.get('until') && q) { const t = Date.parse(u.searchParams.get('until')) - DELTA; q = clone(q); q.candles = q.candles.filter(c => Date.parse(c.t) <= t).slice(-150); q.events = q.events.filter(e => Date.parse(e.ts) <= t); q.zones = q.zones.filter(z => Date.parse(z.formed_ts) <= t); q.signals = []; return res(shift(q)); }
      return q ? res(shift(clone(q))) : res({ detail: 'non disponibile nella demo' }, 404);
    }
    if (m === 'POST') {
      const cm = p.match(/^\/signals\/(\d+)\/cancel$/); if (cm) { const x = st.signals.find(y => y.id === +cm[1]); if (!x) return res({ detail: 'segnale non trovato' }, 404); if (x.status !== 'pending') return res({ detail: 'si può annullare solo un segnale in attesa (stato: ' + x.status + ')' }, 409); x.status = 'cancelled'; return res({ id: x.id, status: 'cancelled' }); }
      if (p === '/news/refresh') return res({ saved: st.news.events.length, ok: true });
      if (p === '/news/manual') { if (!body.title || body.title.length < 3) return res({ detail: 'titolo troppo corto' }, 422); const e = { id: 'demo' + Date.now(), title: body.title, currency: 'USD', impact: body.impact, ts: body.ts, source: body.source || 'manuale', forecast: null, previous: null, actual: null, status: body.status, category: 'geopolitical', key_event: false, tz_original: null, url: null }; st.news.events.push(e); st.news.events.sort((a, b) => a.ts.localeCompare(b.ts)); return res(e); }
      if (p === '/notifications/test') return res({ detail: 'Telegram non configurato: nella demo non è collegato alcun bot (in produzione: TELEGRAM_BOT_TOKEN e TELEGRAM_CHAT_ID).' }, 400);
      if (p === '/backtests') {
        const id = 900 + st.runs.length, t0 = Date.now(), base = shift(clone(R['/backtests'])).backtests.find(b => b.status === 'done'), det = k => { const key = Object.keys(R).find(x => /^\/backtests\/\d+$/.test(x)); return shift(clone(R[key])); };
        st.runs.unshift({ id, listItem() { const done = Date.now() - t0 > 3000; return { ...base, id, label: body.period + ' ' + body.tf + ' · DEMO', tf: body.tf, status: done ? 'done' : 'running', overall: done ? base.overall : null }; },
          detail() { const d = det(); const done = Date.now() - t0 > 3000; d.id = id; d.status = done ? 'done' : 'running'; return d; } });
        return res({ id, status: 'running' });
      }
      if (p === '/radar/walkforward') { st.wfAt = Date.now(); return res({ id: 950, status: 'running', folds: body.folds || 4 }); }
      if (p === '/learning/analyze') return res({ trades_analyzed: 1, per_confirmation: {}, best_pairs: [], proposed_changes: [], proposal_ids: [], note: 'campione insufficiente: nessuna modifica proposta' });
      return res({ detail: 'non disponibile nella demo' }, 404);
    }
    if (m === 'PUT') {
      const sec = p.replace('/settings/', '');
      if (sec === 'mode') { if (body.mode === 'live') return res({ detail: 'LIVE TRADING non è abilitato: nessun collegamento a broker è implementato in questa versione' }, 400); st.mode = body.mode; return res({ mode: st.mode }); }
      if (sec === 'notify') { Object.assign(st.notify, body); return res(st.notify); }
      if (sec === 'risk') {
        if ('risk_per_trade_pct' in body && !(body.risk_per_trade_pct > 0 && body.risk_per_trade_pct <= 5)) return res({ detail: 'rischio per operazione tra 0 e 5%' }, 400);
        if (body.tp_split && Math.abs(body.tp_split.reduce((a, b) => a + b, 0) - 1) > 1e-6) return res({ detail: 'tp_split deve sommare 1' }, 400);
        Object.assign(st.settings.risk, body); return res(st.settings.risk);
      }
      if (sec === 'radar') {
        const r = { ...st.settings.radar, ...body }, pen = ['post_kz_penalty', 'bias_penalty', 'levels_consumed_penalty', 'macro_div_penalty', 'vol_low_penalty', 'vol_extreme_penalty'];
        if (pen.some(k => !(r[k] >= 0 && r[k] <= 30))) return res({ detail: 'penalità tra 0 e 30 punti' }, 400);
        if (!(r.vol_low_pct > 0 && r.vol_low_pct < r.vol_high_pct && r.vol_high_pct < r.vol_extreme_pct && r.vol_extreme_pct <= 100)) return res({ detail: 'soglie di percentile non ordinate' }, 400);
        if (!(r.bias_min_alignment >= 0 && r.bias_min_alignment <= 1)) return res({ detail: 'allineamento minimo tra 0 e 1' }, 400);
        if (!(r.post_kz_minutes >= 0 && r.post_kz_minutes <= 1440)) return res({ detail: 'finestra post-Killzone tra 0 e 1440 minuti' }, 400);
        st.settings.radar = r; return res(r);
      }
      if (sec === 'strategy' && 'validity_bars' in body && !(body.validity_bars >= 1)) return res({ detail: 'finestre >= 1' }, 400);
      if (sec === 'strategy' && 'validity_bars' in body && body.validity_bars > 200) return res({ detail: 'candele di validità (Time-Decay) al massimo 200' }, 400);
      if (sec === 'strategy' && body.weights) { const w = { ...st.settings.strategy.weights, ...body.weights }; const sum = Object.values(w).reduce((a, b) => a + b, 0); if (Math.abs(sum - 100) > 1e-9) return res({ detail: 'i pesi devono sommare 100 (somma=' + sum + ')' }, 400); st.settings.strategy.weights = w; }
      if (st.settings[sec]) { Object.assign(st.settings[sec], body.weights ? { ...body, weights: st.settings.strategy.weights } : body); return res(st.settings[sec]); }
      return res({ detail: 'sezione sconosciuta: ' + sec }, 400);
    }
    return res({ detail: 'non disponibile nella demo' }, 404);
  }
  window.fetch = async function (url, opts) { if (typeof url === 'string' && url.startsWith('/api')) { await ready; return handle(url.slice(4), opts || {}); } return realFetch(url, opts); };
  window.WebSocket = function () { setTimeout(() => this.onopen && this.onopen(), 0); this.close = () => {}; this.send = () => {}; };
})();
