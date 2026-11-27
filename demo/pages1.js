/* Pagine: DASHBOARD, LIVE MARKET, SIGNALS */
(function () {
  const { h, fmt } = DC;
  const STATUS = { pending: ['IN ATTESA', 'warn'], open: ['IN ESECUZIONE', 'blue'], tp1: ['TP1 RAGGIUNTO', 'buy'], tp2: ['TP2 raggiunto', 'buy'], closed_tp3: ['Chiuso a TP3', 'buy'],
    closed_sl: ['Stop Loss', 'sell'], closed_be: ['Chiuso a pareggio', ''], cancelled: ['Annullato', ''], expired: ['SCADUTO', ''], invalidated: ['INVALIDATO', 'sell'], liquidity_consumed: ['LIQUIDITÀ CONSUMATA', 'warn'] };
  // Etichette degli eventi nello storico di un segnale (ogni variazione di stato è registrata)
  const EVT = { created: 'Generato · IN ATTESA', entry: 'ENTRY RAGGIUNTA', tp1: 'TP1 RAGGIUNTO', tp2: 'TP2 raggiunto', tp3: 'TP3 raggiunto', sl: 'Stop Loss', be: 'Pareggio', cancelled: 'Annullato', expired: 'SCADUTO', invalidated: 'INVALIDATO', liquidity_consumed: 'LIQUIDITÀ CONSUMATA' };
  DC.EVT = EVT;
  /** Riga Time-Decay di un segnale: candele trascorse/rimanenti, tempo residuo, motivo dell'eventuale chiusura. Solo dati salvati dal motore. */
  DC.decayInfo = function (s) {
    const d = (s.result && s.result.decay) || {};
    if (s.status === 'pending') {
      if (d.max_bars == null) return h('div', { class: 'small mut' }, 'Time-Decay: in attesa del primo aggiornamento del motore');
      const tf = s.timeframe, left = d.time_left_min;
      return h('div', { class: 'small decay' }, 'Candele ' + tf + ' trascorse ' + d.elapsed_bars + ' · rimanenti ' + d.remaining_bars + ' (di ' + d.max_bars + ')',
        left != null ? h('span', { class: 'mut' }, ' · scade tra ≈' + (left >= 60 ? Math.floor(left / 60) + ' h ' + (left % 60) + ' min' : left + ' min') + ' (se il mercato resta aperto)') : null);
    }
    return d.reason ? h('div', { class: 'small ' + (s.status === 'expired' ? 'mut' : 'warn') }, 'Motivo: ' + d.reason) : null;
  };
  const LEVEL = { none: 'Nessuna operazione', watch: 'Da monitorare', interesting: 'Segnale interessante', high_convergence: 'Alta convergenza' };
  const DIR = { bull: ['Rialzista', 'buy'], bear: ['Ribassista', 'sell'], mixed: ['Misto / neutro', 'warn'], unknown: ['Non determinabile', ''] };
  DC.STATUS = STATUS; DC.LEVEL = LEVEL;

  DC.signalCard = function (s, opts = {}) {
    const st = STATUS[s.status] || [s.status, ''];
    const tg = (s.plan && s.plan.targets) || [];
    const lv = (label, v, cls, extra) => h('div', { class: 'lv' }, h('span', { class: 'mut' }, label), h('span', { class: cls || '' }, fmt.px(v), extra ? h('span', { class: 'mut small' }, ' ' + extra) : null));
    const body = h('div', {});
    const card = h('div', { class: 'card sig ' + (s.direction === 'BUY' ? 'buy' : 'sell') },
      h('div', { class: 'row sb' }, h('div', { class: 'row' }, DC.dirBadge(s.direction), h('span', { class: 'badge' }, s.timeframe), h('span', { class: 'badge gold' }, Math.round(s.score) + '/100 · ' + (LEVEL[s.level] || s.level))),
        h('span', { class: 'badge ' + st[1] }, st[0])),
      h('div', { class: 'small mut' }, '#' + s.id + ' · generato ' + fmt.t(s.created_ts) + ' · ' + (s.mode || '').toUpperCase()),
      DC.decayInfo(s),
      lv('ENTRY ' + (s.entry_type === 'limit' ? '(limit)' : '(mercato)'), s.entry, ''),
      lv('STOP LOSS', s.sl, 'sell', tg.length ? '' : ''),
      lv('TP1', s.tp1, 'buy', tg[0] ? tg[0].r.toFixed(1) + 'R' : ''), lv('TP2', s.tp2, 'buy', tg[1] ? tg[1].r.toFixed(1) + 'R' : ''), lv('TP3', s.tp3, 'buy', tg[2] ? tg[2].r.toFixed(1) + 'R' : ''),
      h('div', { class: 'small mut' }, 'Lotti ' + s.lots + ' · rischio ' + fmt.n(s.risk_amount) + ' (' + fmt.n(s.risk_pct) + '%)' + (s.pnl != null ? ' · risultato simulato ' + (s.pnl >= 0 ? '+' : '') + fmt.n(s.pnl) : '')),
      h('div', { class: 'small', style: 'margin-top:8px' }, 'Motivazioni:'), h('ul', { class: 'why' }, (s.explanation || []).map(x => h('li', {}, x))),
      body,
      h('div', { class: 'row', style: 'margin-top:10px' },
        h('button', { class: 'btn sm', onclick: async () => { if (body.childNodes.length) { body.replaceChildren(); return; } try { const d = await DC.api('/signals/' + s.id); body.append(h('details', { open: true }, h('summary', {}, 'Cronologia'),
          h('table', {}, h('tbody', {}, d.events.map(e => h('tr', {}, h('td', {}, fmt.t(e.ts)), h('td', {}, EVT[e.type] || e.type), h('td', {}, e.price != null ? fmt.px(e.price) : ''), h('td', { class: 'mut' }, e.note || ''))))), h('div', { class: 'small mut' }, d.plan && d.plan.invalidation_source ? 'Invalidazione: ' + d.plan.invalidation_source : ''))); } catch (e) { DC.toast(e.message, 'err'); } } }, 'Dettagli'),
        h('button', { class: 'btn sm', onclick: () => DC.go('live', { tf: s.timeframe, until: s.created_ts }) }, 'Vedi grafico'),
        opts.cancel !== false && s.status === 'pending' ? h('button', { class: 'btn sm sell', onclick: async () => { if (!confirm('Annullare il segnale #' + s.id + '?')) return; try { await DC.api('/signals/' + s.id + '/cancel', { method: 'POST' }); DC.toast('Segnale annullato', 'ok'); (opts.reload || DC.route)(); } catch (e) { DC.toast(e.message, 'err'); } } }, 'Annulla') : null));
    return card;
  };

  // ---------------- DASHBOARD ----------------
  DC.page('dashboard', {
    render(root) {
      const price = h('div', { class: 'big' }, '—'), chg = h('div', { class: 'mid' }, '—'), sub = h('div', { class: 'small mut' }, ''), ba = h('div', { class: 'row' }), upd = h('div', { class: 'small mut' });
      const dir = h('div', { class: 'mid' }, '—'), dirSub = h('div', { class: 'small mut' }), score = h('div', { class: 'big' }, '—'), scoreSub = h('div', {}), scoreWhy = h('div', {}), active = h('div', {});
      const status = h('div', { class: 'grid k' });
      const spreadTile = DC.spreadTile();
      root.append(
        h('div', { class: 'grid c2' },
          h('div', { class: 'card' }, h('div', { class: 'mut small' }, 'XAU/USD'), price, chg, sub, ba, upd),
          h('div', { class: 'card' }, h('div', { class: 'mut small' }, 'Direzione generale del mercato'), dir, dirSub, h('div', { class: 'mut small', style: 'margin-top:10px' }, 'Punteggio di conferma'), score, scoreSub, scoreWhy)),
        status, spreadTile.el, h('h2', {}, 'Segnale attivo'), active);
      const update = () => {
        const s = DC.summary; if (!s) return;
        const p = s.price, c = s.change;
        price.textContent = p.mid != null ? fmt.px(p.mid) : '—';
        chg.textContent = c ? fmt.pct(c.pct) + '  (' + (c.abs > 0 ? '+' : '') + fmt.n(c.abs) + ')' : 'variazione n/d'; chg.className = 'mid ' + (c ? (c.abs >= 0 ? 'buy' : 'sell') : 'mut');
        sub.textContent = c ? c.basis : 'nessuna candela M1 della sessione corrente';
        const sp = s.feed ? s.feed.spread : null; // spread dal tracker: se il feed non è affidabile NON si mostra il vecchio valore
        const spNow = sp && sp.current ? sp.current.usd : null;
        ba.replaceChildren(...[h('span', {}, 'Bid ', h('b', {}, p.bid != null ? fmt.px(p.bid) : 'n/d')), h('span', {}, 'Ask ', h('b', {}, p.ask != null ? fmt.px(p.ask) : 'n/d')), h('span', {}, 'Spread ', h('b', {}, spNow != null ? fmt.px(spNow) : 'n/d')),
          p.bid_ask_available ? null : h('span', { class: 'small warn' }, 'il provider (' + s.provider + ') non fornisce bid/ask')].filter(Boolean));
        upd.textContent = 'Ultimo aggiornamento: ' + (p.last_update ? fmt.t(p.last_update) + ' (' + fmt.ago(p.last_update) + ')' : '—') + (p.kind === 'last_candle_close' ? ' · prezzo = chiusura ultima candela M1' : p.kind === 'bid_ask' ? ' · bid/ask del provider' : '');
        const d = DIR[s.direction.direction] || DIR.unknown; dir.textContent = d[0]; dir.className = 'mid ' + d[1];
        dirSub.textContent = s.direction.timeframes_used + ' timeframe valutati · punti ' + s.direction.score;
        const tf = Object.keys(s.evaluations)[0], e = tf ? s.evaluations[tf] : null;
        if (e) {
          score.textContent = Math.round(e.score || 0); score.className = 'big ' + ((e.score || 0) >= 70 ? (e.direction === 'BUY' ? 'buy' : 'sell') : 'mut');
          scoreSub.replaceChildren(h('div', { class: 'row' }, e.direction ? DC.dirBadge(e.direction) : null, h('span', { class: 'badge gold' }, LEVEL[e.level] || e.level), h('span', { class: 'small mut' }, tf + ' · ' + fmt.ago(e.evaluated_at))), h('div', { style: 'margin-top:6px;font-weight:600' }, e.text));
          scoreWhy.replaceChildren(h('ul', { class: 'why' }, [...(e.blocks || []), ...(e.reasons || [])].map(x => h('li', { class: 'sell' }, x))), h('details', {}, h('summary', {}, 'Dettaglio conferme (punti)'), h('table', {}, h('tbody', {}, Object.entries(e.confs || {}).map(([k, v]) => h('tr', {}, h('td', {}, k), h('td', {}, v.label), h('td', { class: 'right' }, fmt.n(v.points, 1) + '/' + v.max))))), h('div', { class: 'small mut' }, 'Punteggio BUY ' + fmt.n((e.scores || {}).BUY, 0) + ' · SELL ' + fmt.n((e.scores || {}).SELL, 0))));
        } else { score.textContent = '—'; score.className = 'big mut'; scoreSub.textContent = 'Nessuna valutazione ancora disponibile (engine in attesa di dati sufficienti).'; scoreWhy.replaceChildren(); }
        spreadTile.update(s.feed ? s.feed.spread : null);
        const st = s.feed && s.feed.status ? s.feed.status : {};
        status.replaceChildren(
          h('div', { class: 'card' }, h('div', { class: 'mut small' }, 'Mercato'), h('div', { class: 'mid ' + (s.market_open ? 'buy' : 'warn') }, s.market_open ? 'Aperto' : 'Chiuso')),
          h('div', { class: 'card' }, h('div', { class: 'mut small' }, 'Connessione'), h('div', { class: 'mid ' + (st.connection === 'connected' ? 'buy' : 'sell') }, { connected: 'Attiva', disconnected: 'Interrotta' }[st.connection] || 'In corso')),
          h('div', { class: 'card' }, h('div', { class: 'mut small' }, 'Dati'), h('div', { class: 'mid ' + (st.freshness === 'fresh' ? 'buy' : st.freshness === 'market_closed' ? 'warn' : 'sell') }, { fresh: 'Aggiornati', delayed: 'In ritardo', market_closed: 'Mercato chiuso', no_data: 'Assenti' }[st.freshness] || '—')),
          h('div', { class: 'card' }, h('div', { class: 'mut small' }, 'Modalità'), h('div', { class: 'mid gold' }, { paper: 'Paper', analysis: 'Analysis' }[s.mode] || s.mode), h('div', { class: 'small mut' }, 'Live: disabilitato')));
        active.replaceChildren(...(s.active_signals.length ? s.active_signals.map(x => DC.signalCard(x, { reload: DC.pollSummary })) : [h('div', { class: 'card empty' }, 'Nessun segnale attivo. ' + (e && e.kind === 'no_trade' ? e.text : ''))]));
      };
      DC.pageOn('summary', update); update();
    },
  });

  // ---------------- LIVE MARKET ----------------
  DC.page('live', {
    render(root, q) {
      const tfs = ['M1', 'M5', 'M15', 'H1', 'H4', 'D1'];
      const L = [['fvg', 'FVG'], ['ob', 'Order Block'], ['struct', 'BOS/CHoCH'], ['liq', 'Liquidità'], ['flow', 'Bolle'], ['ema', 'EMA 21'], ['sr', 'Supp/Res'], ['htf', 'Livelli HTF'], ['trade', 'Entry/SL/TP'], ['unconf', 'Non confermati'], ['closed', 'Zone chiuse']];
      const banner = h('div', { class: 'warnbox', hidden: !q.until }, q.until ? 'Grafico storico fino al ' + fmt.t(q.until) + ' (riferimento di un segnale del journal). ' : '', h('a', { href: '#live', class: 'gold' }, 'Torna al grafico live'));
      const lsGet = () => { try { return localStorage.getItem('dc_sess') === '1'; } catch (e) { return false; } };
      const lsSet = on => { try { localStorage.setItem('dc_sess', on ? '1' : '0'); } catch (e) { /* storage non disponibile: la scelta vale per questa visita */ } };
      const sessBtn = h('button', { id: 'btn-sess', class: 'btn sm', 'aria-pressed': 'false', title: 'Mostra/nascondi sessioni di mercato, Killzone e aperture sul grafico' }, 'Sessioni');
      const setBtn = on => { sessBtn.classList.toggle('gold', on); sessBtn.setAttribute('aria-pressed', on ? 'true' : 'false'); sessBtn.textContent = on ? 'Sessioni: ON' : 'Sessioni: OFF'; };
      const sessPanel = h('div', { class: 'card', id: 'sess-panel', hidden: true });
      // ---- Fibonacci Retracement: pulsante + barra contestuale ----
      const fibBtn = h('button', { id: 'btn-fib', class: 'btn sm', 'aria-pressed': 'false', title: 'Disegna un Fibonacci Retracement sul grafico' }, 'Fib');
      const fibBar = h('div', { id: 'fib-bar', class: 'small', hidden: true });
      const fibState = s => {
        const F = SMCChart.fib, busy = s.mode !== 'idle' || s.selected != null;
        fibBtn.classList.toggle('gold', busy); fibBtn.setAttribute('aria-pressed', busy ? 'true' : 'false');
        fibBtn.textContent = s.mode === 'draw1' ? 'Fib: 1° punto' : s.mode === 'draw2' ? 'Fib: 2° punto' : s.selected != null ? 'Fib ✓' : 'Fib';
        fibBar.hidden = !(busy || s.count > 0);
        const b = (txt, fn, cls) => h('button', { class: 'btn sm ' + (cls || ''), onclick: fn }, txt), kids = [];
        if (s.mode === 'draw1') kids.push(h('span', {}, 'Tocca il grafico per il PRIMO punto (oppure trascina da un punto all\'altro).'), b('Annulla', () => F.toggle()));
        else if (s.mode === 'draw2') kids.push(h('span', {}, 'Tocca il SECONDO punto.'), b('Annulla', () => F.toggle()));
        else if (s.selected != null) {
          const f = F.list().find(x => x.id === s.selected);
          kids.push(h('span', {}, 'Selezionato' + (f ? ': 0 = ' + fmt.px(f.b.p) + ' · 1 = ' + fmt.px(f.a.p) : '') + '. Trascina il corpo per spostarlo, i cerchi per modificare i due punti.'),
            b('Elimina', () => F.removeSelected(), 'sell'), b('Deseleziona', () => F.toggle()));
          if (s.count > 1) kids.push(b('Elimina tutti', () => { if (confirm('Eliminare tutti i Fibonacci (' + s.count + ')?')) F.clear(); }, 'sell'));
        } else kids.push(h('span', {}, s.count + ' Fibonacci sul grafico. Toccane uno per selezionarlo; «Fib» ne aggiunge un altro.'), b('Elimina tutti', () => { if (s.count === 1 || confirm('Eliminare tutti i Fibonacci (' + s.count + ')?')) F.clear(); }, 'sell'));
        fibBar.replaceChildren(...kids);
      };
      fibBtn.onclick = () => { if (SMCChart.fib.mode() === 'idle' && SMCChart.fib.selected() == null && SMCChart.fib.count() >= DCFib.MAX_TOOLS) { DC.toast('Massimo ' + DCFib.MAX_TOOLS + ' strumenti Fibonacci: elimina uno strumento prima', 'err'); return; } SMCChart.fib.toggle(); };
      root.append(h('div', { class: 'card' }, banner,
        h('div', { class: 'row', id: 'chart-tools' }, sessBtn, fibBtn), fibBar,
        h('div', { id: 'tfbtn' }, tfs.map(t => h('button', { 'data-tf': t }, t))),
        h('div', { id: 'layers' }, L.map(([k, n]) => h('label', {}, h('input', { type: 'checkbox', 'data-l': k }), n))),
        h('div', { style: 'position:relative' }, h('canvas', { id: 'chart' }), h('div', { id: 'tip' })), h('div', { id: 'legend' }),
        h('div', { class: 'small mut' }, 'Candele reali del provider · zone e livelli calcolati da DAVICASH (regole in docs/smc.md). Bolle = stime/interpretazioni, non ordini reali.')));
      const pend = h('div', { class: 'card' }, h('b', {}, 'Segnali in attesa · Time-Decay'), h('div', { id: 'decay-list' }, h('div', { class: 'small mut' }, 'caricamento…')),
        h('div', { class: 'small mut' }, 'La validità si conta in candele del timeframe del segnale (il mercato chiuso non le fa scorrere). Vale solo per segnali non ancora eseguiti: un\'operazione aperta non viene mai annullata dal Time-Decay.'));
      root.append(pend);
      const loadPend = async () => {
        try {
          const r = await DC.api('/signals?limit=12'), box = document.getElementById('decay-list'); if (!box) return;
          const waiting = r.signals.filter(s => s.status === 'pending'), ended = r.signals.filter(s => ['expired', 'invalidated', 'liquidity_consumed'].includes(s.status)).slice(0, 4);
          const row = s => h('div', { class: 'decay-row' }, h('div', { class: 'row sb' }, h('div', { class: 'row' }, DC.dirBadge(s.direction), h('span', { class: 'badge' }, s.timeframe), h('span', { class: 'badge ' + (STATUS[s.status] || ['', ''])[1] }, (STATUS[s.status] || [s.status])[0])), h('span', { class: 'small mut' }, '#' + s.id)),
            h('div', { class: 'small' }, 'Generato ' + fmt.t(s.created_ts) + ' · ingresso ', h('b', {}, fmt.px(s.entry)), ' (' + (s.entry_type === 'limit' ? 'limit' : 'mercato') + ')'), DC.decayInfo(s));
          box.replaceChildren(...(waiting.length ? waiting.map(row) : [h('div', { class: 'small mut' }, 'Nessun segnale in attesa di ingresso.')]),
            ...(ended.length ? [h('div', { class: 'small mut', style: 'margin-top:8px' }, 'Chiusi senza ingresso di recente:'), ...ended.map(row)] : []));
        } catch (e) { /* elenco non disponibile: resta il testo precedente */ }
      };
      loadPend(); DC.pageOn('signal', loadPend); DC.pageOn('summary', loadPend);
      root.append(sessPanel);
      // ---- pannello SESSIONI: dati reali dal backend, aggiornati mentre l'indicatore è attivo ----
      let sessTimer = null;
      const fv = x => x == null ? 'n/d' : fmt.px(x);
      const renderSess = d => {
        if (!d) { sessPanel.replaceChildren(h('b', {}, 'Sessioni di mercato · LIVE CHRONO'), h('div', { class: 'small sell' }, 'Dati delle sessioni non disponibili (backend non raggiungibile).')); return; }
        const last = {}; for (const s of d.sessions) if (s.status !== 'upcoming') last[s.key] = s;
        const price = DC.summary && DC.summary.price ? DC.summary.price.mid : null;
        const act = d.active_sessions.length ? d.active_sessions.map(k => d.definitions[k].name).join(' + ') : 'nessuna (fuori dalle fasce orarie)';
        const openRow = (kind, name) => { const arr = (d.opens[kind] || []).filter(o => o.price != null); const o = arr[arr.length - 1];
          return h('tr', {}, h('td', {}, name), h('td', {}, o ? o.weekday + ' ' + o.local : 'n/d'), h('td', { class: 'right' }, o ? fmt.px(o.price) : 'n/d'),
            h('td', { class: 'right mut' }, o && price != null ? (price - o.price >= 0 ? '+' : '') + fmt.n(price - o.price) : ''), h('td', {}, o ? (o.reached === true ? 'già toccato' : o.reached === false ? 'non toccato' : '') : '')); };
        sessPanel.replaceChildren(h('b', {}, 'Sessioni di mercato · LIVE CHRONO'),
          h('div', { class: 'row', style: 'margin:6px 0' }, h('span', { class: 'badge ' + (d.active_sessions.length ? 'gold' : '') }, 'Attiva: ' + act),
            h('span', { class: 'badge ' + (d.active_killzones.length ? 'warn' : '') }, d.active_killzones.length ? 'Killzone: ' + d.active_killzones.join(', ') : 'Nessuna Killzone attiva'),
            h('span', { class: 'badge ' + (d.overlap_active ? 'buy' : '') }, 'Overlap Londra/New York: ' + (d.overlap_active ? 'ATTIVO' : 'no'))),
          h('table', {}, h('thead', {}, h('tr', {}, ['Sessione', 'Giorno · orario locale', 'Max', 'Min', 'Range', 'Stato'].map(x => h('th', { class: ['Max', 'Min', 'Range'].includes(x) ? 'right' : '' }, x)))),
            h('tbody', {}, d.definitions && Object.keys(d.definitions).map(k => { const s = last[k]; return s ? h('tr', {}, h('td', {}, s.name), h('td', {}, s.weekday + ' ' + s.start_local.replace(/ [A-Z]+$/, '') + '–' + s.end_local), h('td', { class: 'right' }, fv(s.high)), h('td', { class: 'right' }, fv(s.low)), h('td', { class: 'right' }, fv(s.range)),
              h('td', {}, s.status === 'active' ? 'in corso (parziale)' : s.coverage < 0.9 ? 'dati parziali ' + Math.round(s.coverage * 100) + '%' : 'chiusa')) : h('tr', {}, h('td', {}, d.definitions[k].name), h('td', { colspan: 5, class: 'mut' }, 'nessuna sessione nel periodo')); }))),
          h('table', { style: 'margin-top:8px' }, h('thead', {}, h('tr', {}, ['Apertura', 'Quando', 'Prezzo', 'vs ora', 'Stato'].map(x => h('th', { class: ['Prezzo', 'vs ora'].includes(x) ? 'right' : '' }, x)))), h('tbody', {}, openRow('midnight', 'Midnight Open (00:00 NY)'), openRow('daily', 'Apertura giornaliera (17:00 NY)'), openRow('weekly', 'Apertura settimanale (dom 17:00 NY)'))),
          h('div', { class: 'small mut', style: 'margin-top:6px' }, d.note + ' Fonte: ' + d.source + '.'));
      };
      const loadSessPanel = async () => {
        // vista storica (da un segnale del journal): il pannello riguarda lo stesso istante del grafico
        const qs = q.until ? '?t_from=' + encodeURIComponent(new Date(Date.parse(q.until) - 96 * 3600e3).toISOString()) + '&t_to=' + encodeURIComponent(q.until) + '&at=' + encodeURIComponent(q.until) : '';
        try { renderSess(await DC.api('/analysis/sessions' + qs)); } catch (e) { renderSess(null); }
      };
      const applyPanel = on => { sessPanel.hidden = !on; if (sessTimer) { clearInterval(sessTimer); sessTimer = null; } if (on) { loadSessPanel(); sessTimer = setInterval(() => { if (document.getElementById('sess-panel')) loadSessPanel(); else clearInterval(sessTimer); }, 60000); } };
      window.SessionPanel = { sync() { /* il pannello ha i suoi dati: nulla da fare */ } };
      sessBtn.onclick = () => {
        const on = !SMCChart.sessionsOn(); lsSet(on); setBtn(on); SMCChart.setSessions(on); applyPanel(on);
        if (on && !SMCChart.supportsSessions()) DC.toast('Su D1 le sessioni non sono disegnate: scegli un timeframe fino a H4', 'err');
      };
      const on0 = lsGet(); setBtn(on0); applyPanel(on0);
      // ---- flussi istituzionali: solo dati verificabili ----
      const inst = h('div', { class: 'card', id: 'inst-card' }, h('b', {}, 'Flussi istituzionali · dati verificabili'), h('div', { class: 'small mut' }, 'caricamento…'));
      root.append(inst);
      (async () => { try {
        const d = await DC.api('/analysis/institutional');
        inst.replaceChildren(h('b', {}, 'Flussi istituzionali · dati verificabili'),
          d.available ? h('div', {}, h('div', { class: 'small mut' }, d.source + ' · report del ' + d.report_date + ' (' + d.published_lag + ') · mercato: ' + (d.items[0] ? d.items[0].market : 'COMEX Gold')),
            h('div', { class: 'tscroll' }, h('table', {}, h('thead', {}, h('tr', {}, ['Categoria', 'Posizione', 'Netto', 'Var. sett.'].map(x => h('th', { class: ['Netto', 'Var. sett.'].includes(x) ? 'right' : '' }, x)))),
              h('tbody', {}, d.items.map(i => h('tr', {}, h('td', {}, i.operator), h('td', { class: i.position === 'NET LONG' ? 'buy' : i.position === 'NET SHORT' ? 'sell' : '' }, i.position), h('td', { class: 'right' }, fmt.n(i.net_contracts, 0)), h('td', { class: 'right' }, (i.change_net_week >= 0 ? '+' : '') + fmt.n(i.change_net_week, 0))))))),
            h('div', { class: 'small mut' }, d.note))
          : h('div', { class: 'small warn' }, 'COT non disponibile: ' + d.reason),
          h('div', { class: 'small', style: 'margin-top:6px' }, 'Non disponibile:'), h('ul', { class: 'why' }, d.not_available.map(x => h('li', { class: 'mut' }, x))),
          h('div', { class: 'small mut' }, 'Le sessioni di mercato e i flussi istituzionali sono informazioni diverse: le sessioni indicano quando, i flussi cosa.'));
      } catch (e) { inst.replaceChildren(h('b', {}, 'Flussi istituzionali'), h('div', { class: 'small sell' }, 'Dati non disponibili: ' + e.message)); } })();
      SMCChart.init(document.getElementById('chart'), document.getElementById('legend'), DC.hdr(), { tf: q.tf || 'M15', until: q.until || null, sessions: on0 });
      SMCChart.fib.onChange(fibState);
      DC.pageOn('analysis', () => { if (!q.until) SMCChart.load(); });
    },
  });

  // ---------------- SIGNALS ----------------
  DC.page('signals', {
    render(root) {
      let filter = 'active'; const list = h('div', {}), chips = h('div', { class: 'chips' });
      const F = [['active', 'Attivi'], ['all', 'Tutti'], ['closed_tp3', 'TP3'], ['closed_sl', 'Stop Loss'], ['cancelled', 'Annullati'], ['expired', 'Scaduti'], ['invalidated', 'Invalidati'], ['liquidity_consumed', 'Liquidità consumata']];
      const load = async () => {
        chips.replaceChildren(...F.map(([k, n]) => h('button', { class: 'chip' + (filter === k ? ' on' : ''), onclick: () => { filter = k; load(); } }, n)));
        try { const r = await DC.api('/signals?limit=100' + (filter === 'all' ? '' : '&status=' + filter)); list.replaceChildren(...(r.signals.length ? r.signals.map(s => DC.signalCard(s, { reload: load })) : [h('div', { class: 'card empty' }, 'Nessun segnale in questa categoria. DAVICASH non forza operazioni: un segnale compare solo quando le conferme convergono e tutti i controlli di rischio sono superati.')])); } catch (e) { list.replaceChildren(h('div', { class: 'card sell' }, e.message)); }
      };
      root.append(h('h2', {}, 'Segnali'), chips, list); load(); DC.pageOn('signal', load);
    },
  });
})();
