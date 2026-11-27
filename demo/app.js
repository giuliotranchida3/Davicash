/* DAVICASH – nucleo dell'interfaccia: autenticazione, router, stato globale, utilità. Nessun dato dimostrativo. */
(function () {
  const PAGES = [['dashboard', '◈', 'Dashboard'], ['live', '▤', 'Live'], ['radar', '◎', 'Radar'], ['signals', '⚑', 'Segnali'], ['smart', '◆', 'Smart Money'], ['volume', '≋', 'Volumi'],
    ['news', '✉', 'News'], ['journal', '☰', 'Journal'], ['stats', '∿', 'Statistiche'], ['settings', '⚙', 'Impostazioni']];
  const ev = {};
  const DC = window.DC = {
    pages: {}, token: '', summary: null, timers: [],
    on(n, f, page) { f._page = !!page; (ev[n] = ev[n] || []).push(f); }, pageOn(n, f) { DC.on(n, f, true); },
    emit(n, d) { (ev[n] || []).slice().forEach(f => { try { f(d); } catch (e) { console.error(e); } }); },
    clearPage() { for (const k of Object.keys(ev)) ev[k] = ev[k].filter(f => !f._page); DC.timers.forEach(clearInterval); DC.timers = []; },
    hdr() { return this.token ? { Authorization: 'Bearer ' + this.token } : {}; },
    async api(path, opts = {}) {
      const o = { method: opts.method || 'GET', headers: { ...(opts.body !== undefined ? { 'Content-Type': 'application/json' } : {}), ...this.hdr() } };
      if (opts.body !== undefined) o.body = JSON.stringify(opts.body);
      const r = await fetch('/api' + path, o);
      if (r.status === 401) { DC.showLogin(); throw new Error('Autenticazione richiesta'); }
      let j = {}; try { j = await r.json(); } catch (e) { /* nessun corpo */ }
      if (!r.ok) throw new Error(typeof j.detail === 'string' ? j.detail : 'Errore ' + r.status);
      return j;
    },
    h(tag, attrs, ...kids) {
      const e = document.createElement(tag);
      for (const [k, v] of Object.entries(attrs || {})) {
        if (v == null || v === false) continue;
        if (k === 'class') e.className = v; else if (k.startsWith('on')) e.addEventListener(k.slice(2), v); else if (k === 'html') throw new Error('html vietato'); else e.setAttribute(k, v === true ? '' : v);
      }
      for (const kid of kids.flat()) if (kid != null && kid !== false) e.append(kid.nodeType ? kid : document.createTextNode(String(kid)));
      return e;
    },
    toast(msg, kind) { const t = document.getElementById('toast'); t.textContent = msg; t.className = 'show ' + (kind || ''); clearTimeout(DC._tt); DC._tt = setTimeout(() => { t.className = ''; }, 3500); },
    fmt: { px: v => v == null ? '—' : Number(v).toLocaleString('it-IT', { minimumFractionDigits: 2, maximumFractionDigits: 2 }), n: (v, d = 2) => v == null ? '—' : Number(v).toFixed(d),
      pct: v => v == null ? '—' : (v > 0 ? '+' : '') + Number(v).toFixed(2) + '%', t: s => s ? new Date(s).toLocaleString('it-IT', { day: '2-digit', month: '2-digit', hour: '2-digit', minute: '2-digit' }) : '—',
      ago(s) { if (!s) return '—'; const d = (Date.now() - new Date(s).getTime()) / 1000; return d < 60 ? Math.round(d) + ' s fa' : d < 3600 ? Math.round(d / 60) + ' min fa' : d < 86400 ? Math.round(d / 3600) + ' h fa' : Math.round(d / 86400) + ' g fa'; } },
    every(fn, ms) { fn(); DC.timers.push(setInterval(fn, ms)); },   // solo timer di PAGINA (si fermano al cambio pagina)
    showLogin() { document.getElementById('login').hidden = false; document.getElementById('pw').focus(); },
    qtag(kind) { const m = { observed: ['Osservato', 'o'], estimate: ['Stima', 'e'], interpretation: ['Interpretazione', 'i'] }[kind] || ['?', '']; return DC.h('span', { class: 'q ' + m[1] }, m[0]); },
    dirBadge(d) { return DC.h('span', { class: 'badge ' + (d === 'BUY' ? 'buy' : 'sell') }, d); },
    async start() {
      try { DC.token = sessionStorage.getItem('dc_jwt') || ''; } catch (e) { DC.token = ''; }
      const nav = document.getElementById('tabs');
      for (const [id, ic, label] of PAGES) nav.append(DC.h('a', { href: '#' + id, 'data-p': id }, DC.h('i', {}, ic), label));
      document.getElementById('login').querySelector('form').addEventListener('submit', async e => {
        e.preventDefault(); const err = document.getElementById('login-err'); err.textContent = '';
        try {
          const r = await fetch('/api/auth/login', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ password: document.getElementById('pw').value }) });
          const j = await r.json().catch(() => ({}));
          if (!r.ok) { err.textContent = j.detail || 'Accesso negato'; return; }
          DC.token = j.token; try { sessionStorage.setItem('dc_jwt', j.token); } catch (x) { /* storage non disponibile */ } document.getElementById('pw').value = ''; document.getElementById('login').hidden = true;
          DC.boot();
        } catch (x) { err.textContent = 'Server non raggiungibile'; }
      });
      window.addEventListener('hashchange', () => DC.route());
      try { const me = await (await fetch('/api/auth/me', { headers: DC.hdr() })).json(); if (me.auth_required && !me.authenticated) { DC.showLogin(); return; } } catch (e) { /* offline */ }
      DC.boot();
    },
    booted: false,
    boot() {
      if (DC.booted) { DC.route(); return; } DC.booted = true;
      DC.route(); DC.pollSummary(); setInterval(DC.pollSummary, 5000); DC.connectWs();
    },
    async pollSummary() {
      try { DC.summary = await DC.api('/summary'); DC.serverDown = false; } catch (e) { if (e.message !== 'Autenticazione richiesta') DC.serverDown = true; }
      DC.renderChrome(); DC.emit('summary', DC.summary);
    },
    renderChrome() {
      const s = DC.summary, h = DC.h, pills = document.getElementById('pills'), ban = document.getElementById('banner');
      pills.replaceChildren(); ban.replaceChildren();
      if (DC.serverDown || !s) { pills.append(h('span', { class: 'pill bad' }, 'SERVER NON RAGGIUNGIBILE')); ban.append(h('div', { class: 'b bad' }, 'DISCONNESSO: impossibile contattare il server DAVICASH. I dati mostrati non sono aggiornati.')); return; }
      const st = (s.feed && s.feed.status) || {};
      pills.append(h('span', { class: 'pill gold' }, s.mode === 'paper' ? 'PAPER' : s.mode === 'analysis' ? 'ANALYSIS' : s.mode.toUpperCase()));
      const conn = st.connection === 'connected' ? ['ok', 'Connesso'] : st.connection === 'disconnected' ? ['bad', 'Disconnesso'] : ['warn', 'Connessione…'];
      pills.append(h('span', { class: 'pill ' + conn[0] }, '● ' + conn[1]));
      pills.append(h('span', { class: 'pill ' + (s.market_open ? 'ok' : 'warn') }, s.market_open ? 'Mercato aperto' : 'Mercato chiuso'));
      if (!s.feed || !s.feed.available) ban.append(h('div', { class: 'b bad' }, 'DISCONNESSO: nessun dato di mercato ricevuto dal feed. Nessun segnale verrà emesso.'));
      else if (st.connection === 'disconnected') ban.append(h('div', { class: 'b bad' }, 'FEED INTERROTTO: ' + (st.last_error || 'connessione al provider persa') + '. Nuovi segnali sospesi.'));
      else if (s.market_open && st.freshness === 'delayed') ban.append(h('div', { class: 'b warn' }, 'DATI IN RITARDO (' + Math.round(st.data_age_s || 0) + ' s): nuovi segnali sospesi.'));
      else if (s.feed.engine_alive === false) ban.append(h('div', { class: 'b bad' }, 'ENGINE NON RISPONDE: il motore di analisi non aggiorna da troppo tempo.'));
      if (s.news_blackout && s.news_blackout.active) ban.append(h('div', { class: 'b warn' }, 'SOSPENSIONE PER NOTIZIE: ' + s.news_blackout.reason));
    },
    connectWs() {
      let ws; const open = () => {
        ws = new WebSocket((location.protocol === 'https:' ? 'wss://' : 'ws://') + location.host + '/api/ws' + (DC.token ? '?token=' + encodeURIComponent(DC.token) : ''));
        ws.onmessage = e => { try { const m = JSON.parse(e.data); DC.emit(m.type, m); if (m.type === 'feed' && DC.summary) { DC.summary.feed = { ...DC.summary.feed, ...m, available: true }; if (m.tick) { const t = m.tick; DC.summary.price = { ...DC.summary.price, mid: +t.mid, bid: t.bid ? +t.bid : null, ask: t.ask ? +t.ask : null, last_update: t.received_at, spread: t.bid && t.ask ? t.ask - t.bid : null, bid_ask_available: !!t.bid }; } DC.renderChrome(); DC.emit('summary', DC.summary); } } catch (x) { /* messaggio non valido */ } };
        ws.onclose = () => setTimeout(open, 3000);
      }; open();
    },
    route() {
      const id = (location.hash.replace(/^#\/?/, '').split('?')[0]) || 'dashboard';
      const page = DC.pages[id] || DC.pages.dashboard;
      DC.clearPage();
      document.querySelectorAll('#tabs a').forEach(a => a.classList.toggle('on', a.dataset.p === id));
      const root = document.getElementById('page'); root.replaceChildren(); window.scrollTo(0, 0);
      const q = { ...Object.fromEntries(new URLSearchParams(location.hash.split('?')[1] || '')), ...(DC._params || {}) }; DC._params = null;
      try { page.render(root, q); } catch (e) { console.error(e); root.append(DC.h('div', { class: 'card sell' }, 'Errore di visualizzazione: ' + e.message)); }
    },
    page(id, def) { DC.pages[id] = def; },
    go(id, params) { DC._params = params || null; if (location.hash.replace(/^#\/?/, '') === id) DC.route(); else location.hash = id; },
  };
})();
