/* Pagine: STATISTICS (statistiche, backtest, apprendimento) e SETTINGS */
(function () {
  const { h, fmt } = DC;
  const num = (v, d = 2) => v == null ? '—' : Number(v).toFixed(d);
  const money = v => v == null ? '—' : (v > 0 ? '+' : '') + fmt.px(v);

  function kpis(o) {
    const k = (label, val, cls, sub) => h('div', { class: 'card' }, h('div', { class: 'mut small' }, label), h('div', { class: 'mid ' + (cls || '') }, val), sub ? h('div', { class: 'small mut' }, sub) : null);
    return h('div', { class: 'grid k' },
      k('Operazioni', o.trades, '', o.wins + ' vinte / ' + o.losses + ' perse'), k('Successo', o.win_rate == null ? '—' : num(o.win_rate, 1) + '%', o.win_rate >= 50 ? 'buy' : ''),
      k('Profit Factor', o.profit_factor == null ? (o.trades ? '∞' : '—') : num(o.profit_factor), o.profit_factor > 1 ? 'buy' : o.profit_factor ? 'sell' : ''),
      k('Risultato netto', money(o.net_pnl), o.net_pnl >= 0 ? 'buy' : 'sell', 'guadagno ' + fmt.px(o.gross_profit) + ' · perdita ' + fmt.px(o.gross_loss)),
      k('Drawdown max', fmt.px(o.max_drawdown), 'sell', num(o.max_drawdown_pct, 1) + '%'), k('Expectancy', o.expectancy_r == null ? '—' : num(o.expectancy_r, 2) + ' R', o.expectancy_r > 0 ? 'buy' : 'sell', money(o.expectancy) + ' per operazione'),
      k('Guadagno / perdita medi', money(o.avg_win) + ' / ' + money(o.avg_loss), '', o.payoff ? 'rapporto ' + num(o.payoff) : ''), k('Serie perdite max', o.max_consecutive_losses));
  }
  function groupTable(title, g) {
    const keys = Object.keys(g || {});
    return h('div', { class: 'card scroll' }, h('b', {}, title), keys.length ? h('table', {}, h('thead', {}, h('tr', {}, ['', 'Oper.', 'Succ.', 'PF', 'Netto', 'E[R]'].map(x => h('th', {}, x)))),
      h('tbody', {}, keys.map(k => { const s = g[k]; return h('tr', {}, h('td', {}, k), h('td', {}, s.trades), h('td', {}, s.win_rate == null ? '—' : num(s.win_rate, 0) + '%'), h('td', {}, s.profit_factor == null ? '—' : num(s.profit_factor)), h('td', { class: s.net_pnl >= 0 ? 'buy' : 'sell' }, money(s.net_pnl)), h('td', {}, s.expectancy_r == null ? '—' : num(s.expectancy_r))); }))) : h('div', { class: 'empty' }, 'Nessun dato.'));
  }
  function confTable(bc) {
    const f = Object.keys(bc || {});
    return h('div', { class: 'card scroll' }, h('b', {}, 'Risultati per singola conferma'), h('div', { class: 'small mut' }, 'Operazioni CON e SENZA ciascuna conferma (confronto, non prova di causalità).'),
      h('table', {}, h('thead', {}, h('tr', {}, ['Conferma', 'Con: n', 'E[R]', 'Succ.', 'Senza: n', 'E[R]', 'Succ.'].map(x => h('th', {}, x)))), h('tbody', {}, f.map(k => { const w = bc[k].with, o = bc[k].without; return h('tr', {}, h('td', {}, k), h('td', {}, w.trades), h('td', {}, w.expectancy_r == null ? '—' : num(w.expectancy_r)), h('td', {}, w.win_rate == null ? '—' : num(w.win_rate, 0) + '%'), h('td', {}, o.trades), h('td', {}, o.expectancy_r == null ? '—' : num(o.expectancy_r)), h('td', {}, o.win_rate == null ? '—' : num(o.win_rate, 0) + '%')); }))));
  }
  function equity(canvas, pts, cap) {
    const dpr = window.devicePixelRatio || 1, W = canvas.clientWidth, H = canvas.clientHeight; canvas.width = W * dpr; canvas.height = H * dpr;
    const x = canvas.getContext('2d'); x.setTransform(dpr, 0, 0, dpr, 0, 0); x.clearRect(0, 0, W, H); x.font = '12px system-ui';
    if (!pts || pts.length < 1) { x.fillStyle = '#9aa0aa'; x.fillText('Nessuna operazione chiusa: curva non disponibile', 8, 20); return; }
    const vals = [cap, ...pts.map(p => p.equity !== undefined ? p.equity : p[1])]; const mn = Math.min(...vals), mx = Math.max(...vals), r = (mx - mn) || 1;
    x.strokeStyle = '#d4af37'; x.lineWidth = 2; x.beginPath(); vals.forEach((v, i) => { const px = 6 + i / Math.max(1, vals.length - 1) * (W - 12), py = H - 8 - (v - mn) / r * (H - 16); i ? x.lineTo(px, py) : x.moveTo(px, py); }); x.stroke();
    x.fillStyle = '#9aa0aa'; x.fillText(mx.toFixed(0), 6, 12); x.fillText(mn.toFixed(0), 6, H - 2);
  }

  DC.page('stats', {
    render(root) {
      let days = 90, tf = '';
      const top = h('div', {}), out = h('div', {}), bt = h('div', {}), lr = h('div', {});
      const chips = () => top.replaceChildren(h('div', { class: 'chips' }, [30, 90, 365].map(d => h('button', { class: 'chip' + (days === d ? ' on' : ''), onclick: () => { days = d; chips(); loadStats(); } }, d + ' giorni')),
        ['', 'M5', 'M15', 'H1', 'H4'].map(t => h('button', { class: 'chip' + (tf === t ? ' on' : ''), onclick: () => { tf = t; chips(); loadStats(); } }, t || 'Tutti i TF'))));
      const loadStats = async () => {
        try {
          const s = await DC.api('/stats?days=' + days + (tf ? '&timeframe=' + tf : '')); const cv = h('canvas', { style: 'width:100%;height:120px' });
          out.replaceChildren(h('div', { class: 'grid k' }, [['Segnali totali', s.signals_total], ['Operazioni simulate', s.simulated_trades], ['Non eseguiti', s.not_filled], ['Aperti', s.open]].map(([l, v]) => h('div', { class: 'card' }, h('div', { class: 'mut small' }, l), h('div', { class: 'mid' }, v)))),
            kpis(s.report.overall), h('div', { class: 'card' }, h('b', {}, 'Curva del capitale (simulata)'), cv),
            h('div', { class: 'grid c2' }, groupTable('Per timeframe', s.report.by_timeframe), groupTable('Per direzione', s.report.by_direction)), groupTable('Per strategia (versione)', s.report.by_strategy), confTable(s.report.by_confirmation),
            h('div', { class: 'small mut' }, s.note));
          equity(cv, s.equity, s.capital);
        } catch (e) { out.replaceChildren(h('div', { class: 'card sell' }, e.message)); }
      };
      // ----- backtest -----
      let pollT = null;
      const loadBt = async () => {
        try {
          const r = await DC.api('/backtests'); const running = r.backtests.some(b => b.status === 'running');
          bt.replaceChildren(h('div', { class: 'card scroll' }, h('table', {}, h('thead', {}, h('tr', {}, ['#', 'Periodo', 'TF', 'Stato', 'Oper.', 'PF', 'E[R]', 'Netto', ''].map(x => h('th', {}, x)))),
            h('tbody', {}, r.backtests.flatMap(b => { const o = b.overall || {}; const det = h('tr', { hidden: true }, h('td', { colspan: 9 }, h('div', { id: 'btd-' + b.id }, 'Caricamento…')));
              return [h('tr', {}, h('td', {}, b.id), h('td', { class: 'small' }, fmt.t(b.start) + ' → ' + fmt.t(b.end)), h('td', {}, b.tf), h('td', {}, h('span', { class: 'badge ' + ({ done: 'buy', failed: 'sell', running: 'warn' }[b.status]) }, { done: 'completato', failed: 'non eseguito', running: 'in corso…' }[b.status]), b.error ? h('div', { class: 'small sell' }, b.error) : null),
                h('td', {}, o.trades == null ? '—' : o.trades), h('td', {}, o.profit_factor == null ? '—' : num(o.profit_factor)), h('td', {}, o.expectancy_r == null ? '—' : num(o.expectancy_r)), h('td', { class: (o.net_pnl || 0) >= 0 ? 'buy' : 'sell' }, o.net_pnl == null ? '—' : money(o.net_pnl)),
                h('td', {}, b.status === 'done' ? [h('button', { class: 'btn sm', onclick: async () => { det.hidden = !det.hidden; if (!det.hidden) showBt(b.id); } }, 'Dettagli'), ' ', h('button', { class: 'btn sm', onclick: async () => { try { const a = await DC.api('/learning/analyze', { method: 'POST', body: { backtest_id: b.id } }); DC.toast(a.proposal_ids.length ? a.proposal_ids.length + ' proposta/e creata/e' : a.note, a.proposal_ids.length ? 'ok' : ''); loadLr(); } catch (e) { DC.toast(e.message, 'err'); } } }, 'Analizza')] : null)), det]; })))),
            r.backtests.length ? null : h('div', { class: 'empty' }, 'Nessun backtest eseguito.'));
          clearTimeout(pollT); if (running) pollT = setTimeout(loadBt, 3000);
        } catch (e) { bt.replaceChildren(h('div', { class: 'card sell' }, e.message)); }
      };
      const showBt = async id => {
        const box = document.getElementById('btd-' + id); try {
          const d = await DC.api('/backtests/' + id);
          box.replaceChildren(h('div', { class: 'small' }, 'Dati: ' + num(d.coverage.fraction * 100, 1) + '% dei minuti di mercato coperti da candele M1 reali · valutazioni ' + d.decisions.evaluated + ' · segnali ' + d.decisions.signal + ' · nessuna operazione ' + d.decisions.no_trade + ' · bloccati ' + d.decisions.blocked + ' · duplicati evitati ' + d.decisions.duplicate),
            kpis(d.report.overall), h('div', { class: 'grid c2' }, groupTable('BUY / SELL', d.report.by_direction), groupTable('Per timeframe', d.report.by_timeframe)), confTable(d.report.by_confirmation),
            h('details', { open: true }, h('summary', {}, 'Ipotesi e costi simulati'), h('ul', { class: 'why' }, d.assumptions.map(a => h('li', {}, a)))));
        } catch (e) { box.textContent = e.message; }
      };
      const bf = { p: h('select', {}, [['30d', 'Ultimi 30 giorni'], ['90d', 'Ultimi 90 giorni'], ['6m', 'Ultimi 6 mesi'], ['1y', 'Ultimo anno'], ['custom', 'Personalizzato']].map(([v, n]) => h('option', { value: v }, n))),
        tf: h('select', {}, ['M5', 'M15', 'H1', 'H4'].map(t => h('option', { value: t, selected: t === 'M15' }, t))), s: h('input', { type: 'datetime-local' }), e: h('input', { type: 'datetime-local' }) };
      const startBt = async () => {
        const body = { period: bf.p.value, tf: bf.tf.value }; if (bf.p.value === 'custom') { if (!bf.s.value || !bf.e.value) { DC.toast('Indica inizio e fine', 'err'); return; } body.start = new Date(bf.s.value).toISOString(); body.end = new Date(bf.e.value).toISOString(); }
        try { await DC.api('/backtests', { method: 'POST', body }); DC.toast('Backtest avviato', 'ok'); loadBt(); } catch (e) { DC.toast(e.message, 'err'); }
      };
      // ----- apprendimento -----
      const loadLr = async () => {
        try {
          const r = await DC.api('/learning/proposals'); const vs = r.versions;
          lr.replaceChildren(h('div', { class: 'small mut' }, r.rules), ...(vs.length ? vs.map(p => { const res = p.results || {}, v = res.verdict;
            const cmp = res.out_of_sample ? h('div', { class: 'scroll' }, h('table', {}, h('thead', {}, h('tr', {}, ['Fuori campione', 'Oper.', 'Succ.', 'PF', 'E[R]', 'DD max'].map(x => h('th', {}, x)))),
              h('tbody', {}, [['Attuale', res.out_of_sample.baseline], ['Proposta', res.out_of_sample.candidate]].map(([n, s]) => h('tr', {}, h('td', {}, n), h('td', {}, s.trades), h('td', {}, s.win_rate == null ? '—' : num(s.win_rate, 0) + '%'), h('td', {}, s.profit_factor == null ? '—' : num(s.profit_factor)), h('td', {}, s.expectancy_r == null ? '—' : num(s.expectancy_r)), h('td', {}, num(s.max_drawdown, 0))))))) : null;
            return h('div', { class: 'card' }, h('div', { class: 'row sb' }, h('b', {}, '#' + p.id + ' ' + p.name), h('span', { class: 'badge ' + ({ active: 'buy', backtested: 'gold', proposed: 'warn', rejected: 'sell', retired: '' }[p.status] || '') }, p.status)),
              p.rationale && p.rationale.change ? h('div', { class: 'small mut' }, p.rationale.change.rationale) : null, p.weights ? h('div', { class: 'small' }, 'Pesi: ' + Object.entries(p.weights).map(([k, x]) => k + ' ' + x).join(' · ')) : null,
              res.status === 'running' ? h('div', { class: 'warn small' }, 'Backtest fuori campione in corso…') : null, res.status === 'failed' ? h('div', { class: 'sell small' }, res.error) : null, cmp,
              v ? h('div', {}, h('div', { class: 'small ' + (v.recommended ? 'buy' : 'sell'), style: 'margin-top:6px;font-weight:700' }, v.recommended ? 'Verdetto: RACCOMANDATA' : 'Verdetto: NON raccomandata'), h('ul', { class: 'why' }, Object.entries(v.checks).map(([k, ok]) => h('li', { class: ok ? 'buy' : 'sell' }, (ok ? '✓ ' : '✗ ') + k)))) : null,
              p.status === 'proposed' || p.status === 'backtested' ? h('div', { class: 'row', style: 'margin-top:8px' },
                h('button', { class: 'btn sm', onclick: async () => { try { await DC.api('/learning/proposals/' + p.id + '/backtest', { method: 'POST', body: { period: '90d', tf: 'M15', oos_fraction: 0.3 } }); DC.toast('Backtest fuori campione avviato', 'ok'); loadLr(); setTimeout(loadLr, 4000); } catch (e) { DC.toast(e.message, 'err'); } } }, 'Backtest fuori campione (90g, M15)'),
                p.status === 'backtested' ? h('button', { class: 'btn sm gold', onclick: async () => { const force = !(v && v.recommended); if (!confirm(force ? 'Il verdetto NON raccomanda questa modifica. Approvarla comunque e metterla in produzione?' : 'Approvare la modifica e metterla in produzione (modalità paper)?')) return; try { await DC.api('/learning/proposals/' + p.id + '/approve', { method: 'POST', body: { confirm: true, force } }); DC.toast('Strategia aggiornata', 'ok'); loadLr(); } catch (e) { DC.toast(e.message, 'err'); } } }, 'Approva') : null,
                h('button', { class: 'btn sm sell', onclick: async () => { try { await DC.api('/learning/proposals/' + p.id + '/reject', { method: 'POST' }); loadLr(); } catch (e) { DC.toast(e.message, 'err'); } } }, 'Rifiuta')) : null);
          }) : [h('div', { class: 'empty' }, 'Nessuna proposta. Esegui un backtest e premi «Analizza»: DAVICASH propone modifiche solo con campioni sufficienti.')]));
        } catch (e) { lr.replaceChildren(h('div', { class: 'card sell' }, e.message)); }
      };
      root.append(h('h2', {}, 'Statistiche (operazioni simulate)'), top, out,
        h('h2', {}, 'Backtest'), h('div', { class: 'card' }, h('div', { class: 'grid c4' }, h('div', {}, h('label', { class: 'f' }, 'Periodo'), bf.p), h('div', {}, h('label', { class: 'f' }, 'Timeframe'), bf.tf), h('div', {}, h('label', { class: 'f' }, 'Inizio (personalizzato)'), bf.s), h('div', {}, h('label', { class: 'f' }, 'Fine (personalizzato)'), bf.e)),
          h('div', { class: 'row', style: 'margin-top:10px' }, h('button', { class: 'btn gold', onclick: startBt }, 'Avvia backtest'), h('span', { class: 'small mut' }, 'Usa solo candele storiche reali già registrate; rifiuta periodi con dati insufficienti.'))), bt,
        h('h2', {}, 'Apprendimento (con approvazione)'), lr);
      chips(); loadStats(); loadBt(); loadLr(); DC.pageOn('signal', loadStats);
    },
  });

  // ---------------- SETTINGS ----------------
  DC.page('settings', {
    render(root) {
      const box = h('div', {});
      const input = (id, label, type, val, extra = {}) => h('div', {}, h('label', { class: 'f', for: id }, label), h('input', { id, type, value: val, step: 'any', ...extra }));
      const save = async (section, collect, msg) => { try { await DC.api('/settings/' + section, { method: 'PUT', body: collect() }); DC.toast(msg || 'Salvato', 'ok'); } catch (e) { DC.toast(e.message, 'err'); } };
      const v = id => document.getElementById(id).value, nv = id => Number(v(id)), ck = id => document.getElementById(id).checked;
      const load = async () => {
        let S, sys; try { [S, sys] = await Promise.all([DC.api('/settings'), DC.api('/system/status')]); } catch (e) { box.replaceChildren(h('div', { class: 'card sell' }, e.message)); return; }
        const r = S.risk, st = S.strategy, nw = S.news, sm = S.sim, ins = S.instrument;
        const wsum = h('b', {}), wInputs = Object.entries(st.weights).map(([k, w]) => h('div', {}, h('label', { class: 'f', for: 'w-' + k }, k), h('input', { id: 'w-' + k, type: 'number', step: '0.5', value: w, oninput: () => { wsum.textContent = Object.keys(st.weights).reduce((a, k2) => a + Number(document.getElementById('w-' + k2).value || 0), 0); } })));
        wsum.textContent = Object.values(st.weights).reduce((a, b) => a + b, 0);
        const modeCard = h('div', { class: 'card' }, h('b', {}, 'Modalità operativa'),
          ['analysis', 'paper'].map(m => h('label', { class: 'chk' }, h('input', { type: 'radio', name: 'mode', value: m, checked: S.mode === m }), m === 'analysis' ? 'ANALYSIS – solo analisi del mercato (nessun segnale operativo)' : 'PAPER TRADING – segnali e operazioni simulate')),
          h('label', { class: 'chk mut' }, h('input', { type: 'radio', name: 'mode', value: 'live', disabled: true }), 'LIVE TRADING – NON DISPONIBILE: nessun collegamento a broker è implementato'),
          h('button', { class: 'btn gold', onclick: async () => { const m = document.querySelector('input[name=mode]:checked').value; try { await DC.api('/settings/mode', { method: 'PUT', body: { mode: m } }); DC.toast('Modalità: ' + m, 'ok'); DC.pollSummary(); } catch (e) { DC.toast(e.message, 'err'); } } }, 'Salva modalità'));
        const riskCard = h('div', { class: 'card' }, h('b', {}, 'Capitale e rischio'), h('div', { class: 'grid c3' }, input('r-cap', 'Capitale', 'number', r.capital), input('r-rpt', 'Rischio per operazione (%)', 'number', r.risk_per_trade_pct), input('r-day', 'Perdita giornaliera max (%)', 'number', r.daily_loss_limit_pct),
          input('r-conc', 'Operazioni contemporanee max', 'number', r.max_concurrent), input('r-agg', 'Rischio aggregato max (%)', 'number', r.max_aggregate_risk_pct), input('r-spr', 'Spread assunto (USD/oz)', 'number', r.assumed_spread), input('r-dist', 'Distanza min. tra segnali (ATR)', 'number', r.min_signal_distance_atr)),
          h('button', { class: 'btn gold', style: 'margin-top:10px', onclick: () => save('risk', () => ({ capital: nv('r-cap'), risk_per_trade_pct: nv('r-rpt'), daily_loss_limit_pct: nv('r-day'), max_concurrent: Math.round(nv('r-conc')), max_aggregate_risk_pct: nv('r-agg'), assumed_spread: nv('r-spr'), min_signal_distance_atr: nv('r-dist') })) }, 'Salva rischio'),
          h('div', { class: 'small mut' }, 'Lo Stop Loss non garantisce la perdita massima: gap e slippage possono superarla.'));
        const insCard = h('div', { class: 'card' }, h('b', {}, 'Strumento / broker'), h('div', { class: 'grid c3' },
          h('div', {}, h('label', { class: 'f' }, 'Preset'), h('select', { id: 'i-pre', onchange: () => { } }, S.meta.instrument_presets.map(p => h('option', { value: p, selected: p === ins.name }, p)))),
          input('i-cs', 'Contratto (oz per lotto)', 'number', ins.contract_size), input('i-ls', 'Passo lotto', 'number', ins.lot_step), input('i-ml', 'Lotto minimo', 'number', ins.min_lot), input('i-ccy', 'Valuta del conto', 'text', ins.account_ccy), input('i-fx', '1 USD = ? valuta conto', 'number', ins.usd_to_account)),
          h('div', { class: 'row', style: 'margin-top:10px' }, h('button', { class: 'btn', onclick: () => save('instrument', () => ({ preset: v('i-pre') }), 'Preset applicato').then(load) }, 'Applica preset'),
            h('button', { class: 'btn gold', onclick: () => save('instrument', () => ({ contract_size: nv('i-cs'), lot_step: nv('i-ls'), min_lot: nv('i-ml'), account_ccy: v('i-ccy'), usd_to_account: nv('i-fx') })) }, 'Salva valori')),
          h('div', { class: 'small mut' }, 'I broker differiscono: verifica contratto, passo e lotto minimo con il tuo broker. Conto non in USD: serve il tasso (nessun feed FX).'));
        const costCard = h('div', { class: 'card' }, h('b', {}, 'Costi simulati'), h('div', { class: 'grid c4' }, input('c-spr', 'Spread', 'number', sm.spread), input('c-com', 'Commissione/lotto/lato', 'number', sm.commission_per_lot), input('c-sl', 'Swap long/lotto/notte', 'number', sm.swap_long_per_lot_night), input('c-ss', 'Swap short/lotto/notte', 'number', sm.swap_short_per_lot_night)),
          h('button', { class: 'btn gold', style: 'margin-top:10px', onclick: () => save('sim', () => ({ spread: nv('c-spr'), commission_per_lot: nv('c-com'), swap_long_per_lot_night: nv('c-sl'), swap_short_per_lot_night: nv('c-ss') })) }, 'Salva costi'));
        const stratCard = h('div', { class: 'card' }, h('b', {}, 'Strategia: soglie e pesi'), h('div', { class: 'small mut' }, 'Soglie e pesi sono punti di partenza NON validati: verificali con il backtest. Le modifiche automatiche passano da «Apprendimento».'),
          h('div', { class: 'grid c4' }, input('s-min', 'Punteggio minimo per un segnale', 'number', st.min_signal_score), input('s-w', 'Soglia «da monitorare»', 'number', st.threshold_watch), input('s-i', 'Soglia «interessante»', 'number', st.threshold_interesting), input('s-h', 'Soglia «alta convergenza»', 'number', st.threshold_high)),
          h('label', { class: 'f' }, 'Timeframe dei segnali'), h('div', { class: 'row' }, ['M5', 'M15', 'H1', 'H4'].map(t => h('label', { class: 'chk' }, h('input', { type: 'checkbox', class: 'stf', value: t, checked: st.signal_tfs.includes(t) }), t))),
          h('label', { class: 'chk' }, h('input', { id: 's-veto', type: 'checkbox', checked: st.veto_htf_opposed }), 'Veto se i timeframe superiori sono contrari'), h('label', { class: 'chk' }, h('input', { id: 's-req', type: 'checkbox', checked: st.require_htf_data }), 'Veto se mancano dati sui timeframe superiori'),
          h('label', { class: 'f' }, 'Pesi delle conferme (somma = 100) · somma attuale: '), wsum, h('div', { class: 'grid c4' }, wInputs),
          h('button', { class: 'btn gold', style: 'margin-top:10px', onclick: () => save('strategy', () => ({ min_signal_score: nv('s-min'), threshold_watch: nv('s-w'), threshold_interesting: nv('s-i'), threshold_high: nv('s-h'), signal_tfs: [...document.querySelectorAll('.stf:checked')].map(x => x.value), veto_htf_opposed: ck('s-veto'), require_htf_data: ck('s-req'), weights: Object.fromEntries(Object.keys(st.weights).map(k => [k, nv('w-' + k)])) })) }, 'Salva strategia'));
        const dc = S.decay;
        const decayCard = h('div', { class: 'card' }, h('b', {}, 'Time-Decay dei segnali in attesa (parametri avanzati)'),
          h('div', { class: 'small mut' }, 'Un segnale non ancora eseguito perde validità: scade dopo N candele del suo timeframe, oppure viene annullato se TP1 o la liquidità-obiettivo sono raggiunti senza ingresso. Non tocca mai le operazioni già aperte.'),
          h('div', { class: 'grid c3' }, input('d-bars', 'Candele di validità (1-200)', 'number', st.validity_bars, { step: '1', min: '1', max: '200' })),
          h('label', { class: 'chk' }, h('input', { id: 'd-tp1', type: 'checkbox', checked: dc.tp1_before_entry }), 'Annulla se TP1 è raggiunto prima dell\'ingresso'),
          h('label', { class: 'chk' }, h('input', { id: 'd-liq', type: 'checkbox', checked: dc.liquidity_check }), 'Annulla se la liquidità-obiettivo è già stata consumata'),
          h('button', { class: 'btn gold', style: 'margin-top:10px', onclick: async () => { try { await DC.api('/settings/strategy', { method: 'PUT', body: { validity_bars: Math.round(nv('d-bars')) } }); await DC.api('/settings/decay', { method: 'PUT', body: { tp1_before_entry: ck('d-tp1'), liquidity_check: ck('d-liq') } }); DC.toast('Salvato: vale per i nuovi segnali', 'ok'); } catch (e) { DC.toast(e.message, 'err'); } } }, 'Salva Time-Decay'),
          h('div', { class: 'small mut' }, 'I segnali già generati mantengono i parametri con cui sono nati.'));
        const newsCard = h('div', { class: 'card' }, h('b', {}, 'Filtro notizie'), h('label', { class: 'chk' }, h('input', { id: 'n-en', type: 'checkbox', checked: nw.enabled }), 'Sospendi i nuovi segnali attorno agli eventi'),
          h('div', { class: 'grid c3' }, input('n-b', 'Minuti prima', 'number', nw.before_min), input('n-a', 'Minuti dopo', 'number', nw.after_min), h('div', {}, h('label', { class: 'f' }, 'Impatto minimo'), h('select', { id: 'n-i' }, ['high', 'medium', 'low'].map(x => h('option', { value: x, selected: x === nw.min_impact }, { high: 'Alto', medium: 'Medio', low: 'Basso' }[x])))))
          , h('div', { class: 'small mut' }, 'Finestre estese (min prima/dopo): ' + Object.entries(nw.extended).map(([k, x]) => k + ' ' + x[0] + '/' + x[1]).join(' · ')),
          h('button', { class: 'btn gold', style: 'margin-top:10px', onclick: () => save('news', () => ({ enabled: ck('n-en'), before_min: Math.round(nv('n-b')), after_min: Math.round(nv('n-a')), min_impact: v('n-i') })) }, 'Salva filtro notizie'));
        const NAMES = { new_signal_buy: 'Nuovo segnale BUY', new_signal_sell: 'Nuovo segnale SELL', approaching: 'Segnale in avvicinamento', entry_hit: 'Ingresso raggiunto', tp1: 'TP1 raggiunto', tp2: 'TP2 raggiunto', tp3: 'TP3 raggiunto', sl_hit: 'Stop Loss raggiunto', cancelled: 'Segnale annullato', structure_change: 'Cambio di struttura', volatility: 'Volatilità anomala', news: 'Notizie importanti', connection: 'Problemi di connessione' };
        const notifCard = h('div', { class: 'card' }, h('b', {}, 'Notifiche Telegram'), h('div', { class: 'small ' + (S.meta.telegram_configured ? 'buy' : 'warn') }, S.meta.telegram_configured ? 'Bot configurato.' : 'Bot NON configurato: imposta TELEGRAM_BOT_TOKEN e TELEGRAM_CHAT_ID sul server (le notifiche restano in coda).'),
          h('div', { class: 'grid c2' }, S.meta.notify_categories.map(c => h('label', { class: 'chk' }, h('input', { type: 'checkbox', checked: S.notify[c], onchange: async e => { try { await DC.api('/settings/notify', { method: 'PUT', body: { [c]: e.target.checked } }); DC.toast((NAMES[c] || c) + (e.target.checked ? ' attivata' : ' disattivata'), 'ok'); } catch (x) { DC.toast(x.message, 'err'); e.target.checked = !e.target.checked; } } }), NAMES[c] || c))),
          h('button', { class: 'btn', onclick: async () => { try { const r = await DC.api('/notifications/test', { method: 'POST' }); DC.toast('Messaggio inviato (#' + r.message_id + ')', 'ok'); } catch (e) { DC.toast(e.message, 'err'); } } }, 'Invia messaggio di prova'));
        const res = sys.resources, sv = sys.services;
        const sysCard = h('div', { class: 'card' }, h('div', { class: 'row sb' }, h('b', {}, 'Stato del sistema'), h('button', { class: 'btn sm', onclick: load }, 'Aggiorna')),
          h('div', { class: 'grid c3' }, ['database', 'engine', 'feed'].map(k => h('div', {}, h('div', { class: 'mut small' }, k), h('div', { class: 'mid ' + (['ok', 'fresh', 'market_closed'].includes(sv[k]) ? 'buy' : 'sell') }, sv[k])))),
          h('div', { class: 'small', style: 'margin-top:8px' }, 'v' + sys.version + ' · uptime ' + Math.round(sys.uptime_s / 60) + ' min · CPU ' + res.cpu_percent + '% · RAM ' + res.mem_percent + '% · disco ' + res.disk_percent + '% (liberi ' + res.disk_free_gb + ' GB)'),
          h('div', { class: 'small' }, 'Backup: ' + (sys.backup.available ? sys.backup.latest + ' (' + sys.backup.age_hours + ' h fa, ' + sys.backup.size_mb + ' MB)' : 'nessun backup trovato in ' + sys.backup.dir)),
          h('div', { class: 'small' }, 'Autenticazione: ' + (sys.auth.required ? 'attiva' : 'NON attiva (solo sviluppo)') + ' · Telegram in coda ' + sys.telegram.pending + ', falliti ' + sys.telegram.failed + ' · ' + sys.live_trading),
          h('details', {}, h('summary', {}, 'Ultimi accessi'), h('table', {}, h('tbody', {}, sys.recent_access.map(a => h('tr', {}, h('td', {}, fmt.t(a.ts)), h('td', {}, a.ip), h('td', {}, a.event)))))),
          sys.auth.required ? h('button', { class: 'btn sm', style: 'margin-top:8px', onclick: () => { try { sessionStorage.removeItem('dc_jwt'); } catch (e) { /* nessuno */ } DC.token = ''; location.reload(); } }, 'Esci') : null);
        box.replaceChildren(modeCard, riskCard, stratCard, decayCard, newsCard, insCard, costCard, notifCard, sysCard);
      };
      root.append(h('h2', {}, 'Impostazioni'), box); load();
    },
  });
})();
