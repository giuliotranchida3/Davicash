/* Pagina RADAR: otto moduli (A-H) dai dati reali di /api/radar. Nessun valore inventato: dove manca la fonte si legge «n/d» o «in attesa». */
(function () {
  const { h, fmt } = DC;
  const num = (v, d = 2) => (v == null || !isFinite(v)) ? 'n/d' : Number(v).toLocaleString('it-IT', { minimumFractionDigits: d, maximumFractionDigits: d });
  const sgn = (v, d = 2) => (v == null || !isFinite(v)) ? 'n/d' : (v >= 0 ? '+' : '') + num(v, d);
  const STATE_CLS = { ok: 'buy', normal: 'buy', warning: 'warn', tripped: 'sell', critical: 'sell', elevated: 'warn' };
  const SESS = { tokyo: 'Tokyo', london: 'Londra', newyork: 'New York' };
  const badge = (txt, cls) => h('span', { class: 'badge ' + (cls || '') }, txt);
  const kv = (k, v, cls) => h('div', { class: 'lv' }, h('span', { class: 'mut' }, k), h('span', { class: cls || '' }, v));
  const note = (t, cls) => h('div', { class: 'small ' + (cls || 'mut'), style: 'margin-top:4px' }, t);
  const bar = (pct, zones, marker) => { // barra dinamica 0-100 con zone colorate e indicatore
    const el = h('div', { class: 'pbar' }, ...(zones || []).map(z => h('i', { style: 'left:' + z[0] + '%;width:' + (z[1] - z[0]) + '%;background:' + z[2] })), h('b', { style: 'left:' + Math.max(0, Math.min(100, pct)) + '%' }));
    if (marker) el.title = marker; return el;
  };
  const gauge = (pct, cls) => h('div', { class: 'gauge' }, h('i', { class: cls || '', style: 'width:' + Math.max(0, Math.min(100, pct)) + '%' }));
  const table = (head, rows) => h('div', { class: 'tscroll' }, h('table', {}, h('thead', {}, h('tr', {}, head.map(x => h('th', { class: x.startsWith('>') ? 'right' : '' }, x.replace(/^>/, ''))))), h('tbody', {}, rows)));
  const td = (v, cls) => h('td', { class: cls || '' }, v);

  /** Scheda compatta con «Dettagli» espandibili. */
  function mod(letter, title, statusEl, summary, details, opts = {}) {
    const open = opts.open === true; const body = h('div', { class: 'rdet', hidden: !open }, details);
    const btn = h('button', { class: 'btn sm', 'aria-expanded': String(open), onclick: () => { body.hidden = !body.hidden; btn.setAttribute('aria-expanded', String(!body.hidden)); btn.textContent = body.hidden ? 'Dettagli' : 'Riduci'; } }, open ? 'Riduci' : 'Dettagli');
    return h('section', { class: 'card rmod', id: 'mod-' + letter.toLowerCase(), 'data-mod': letter },
      h('div', { class: 'row sb' }, h('div', { class: 'row' }, h('span', { class: 'rletter' }, letter), h('b', {}, title)), statusEl || null), summary, h('div', { class: 'row sb', style: 'margin-top:8px' }, btn, opts.foot || null), body);
  }

  async function saveRadar(patch, msg) { try { await DC.api('/settings/radar', { method: 'PUT', body: patch }); DC.toast(msg || 'Salvato', 'ok'); return true; } catch (e) { DC.toast(e.message, 'err'); return false; } }

  // ---------- A ----------
  const modA = (R, reload) => {
    const a = R.modules.A, p = R.params;
    const tg = (k, lab) => h('label', { class: 'chk' }, h('input', { type: 'checkbox', 'data-sess': k, checked: a.enabled[k], onchange: async e => { if (!(await saveRadar({ ['sess_' + k]: e.target.checked }))) e.target.checked = !e.target.checked; reload(); } }), lab);
    const act = a.active.length ? a.active.map(k => SESS[k]).join(' + ') : 'nessuna';
    const sum = h('div', {}, h('div', { class: 'row', style: 'gap:6px;flex-wrap:wrap' }, badge('Attiva: ' + act, a.active.length ? 'gold' : ''), badge(a.killzone_active.length ? 'Killzone ' + a.killzone_active.map(k => SESS[k]).join(', ') : 'Nessuna Killzone', a.killzone_active.length ? 'warn' : ''),
      a.post_killzone ? badge('Dopo Killzone −' + a.post_kz_penalty + ' pt', 'warn') : null, badge('Time-Decay attivo', 'blue')),
      h('div', { class: 'row', style: 'margin-top:6px;gap:12px;flex-wrap:wrap' }, tg('tokyo', 'Asia'), tg('london', 'Londra'), tg('newyork', 'Overlap/New York')),
      h('label', { class: 'chk' }, h('input', { type: 'checkbox', id: 'a-filter', checked: a.filter_on, onchange: async e => { if (!(await saveRadar({ session_filter: e.target.checked }))) e.target.checked = !e.target.checked; reload(); } }), 'Filtro: nuovi segnali solo con una sessione abilitata attiva'));
    const det = h('div', {}, table(['Sessione', 'Orario', 'Killzone'], Object.entries(a.definitions).map(([k, d]) => h('tr', {}, td(d.name), td(d.session + ' ' + d.tz.split('/')[1].replace('_', ' ')), td(d.killzone)))),
      kv('Dopo una Killzone', a.post_kz_minutes + ' min · −' + a.post_kz_penalty + ' punti'), kv('Time-Decay: candele di validità', String(a.time_decay.validity_bars)),
      kv('Annulla se TP1 prima dell\'ingresso', a.time_decay.tp1_before_entry ? 'sì' : 'no'), kv('Annulla se liquidità consumata', a.time_decay.liquidity_check ? 'sì' : 'no'), note(a.note));
    return mod('A', 'Filtro sessioni & Killzone', null, sum, det);
  };

  // ---------- B ----------
  const modB = R => {
    const b = R.modules.B, bo = b.blackout, src = b.source;
    const sum = h('div', {}, h('div', { class: 'row', style: 'gap:6px;flex-wrap:wrap' }, badge(bo.active ? 'BLACKOUT ATTIVO' : 'Nessun blackout', bo.active ? 'sell' : 'buy'), badge('Finestra −' + b.window.before_min + '/+' + b.window.after_min + ' min'), badge('Impatto ≥ ' + b.window.min_impact)),
      bo.active ? note(bo.reason, 'sell') : null, src.healthy ? null : h('div', { class: 'warnbox' }, src.problem + (src.error ? ' (' + src.error + ')' : '')),
      b.events.slice(0, 3).map(e => h('div', { class: 'lv' }, h('span', {}, e.currency + ' · ' + e.title), h('span', { class: e.state === 'blackout' ? 'sell' : 'mut' }, e.minutes_to >= 0 ? 'tra ' + e.minutes_to + ' min' : Math.abs(e.minutes_to) + ' min fa'))));
    const det = h('div', {}, b.events.length ? table(['Evento', 'Val.', 'Orario', '>Min', 'Stato'], b.events.map(e => h('tr', {}, td(e.title), td(e.currency), td(fmt.t(e.ts)), td(e.minutes_to, 'right'), td(e.state, e.state === 'blackout' ? 'sell' : '')))) : note('Nessun evento ad alto impatto nelle prossime 72 ore (o calendario non aggiornato).'),
      kv('Fonte', src.name), kv('Stato fonte', src.status + (src.age_min != null ? ' · aggiornata ' + src.age_min + ' min fa' : '')), note(b.note));
    return mod('B', 'Blackout news ad alto impatto', null, sum, det);
  };

  // ---------- C ----------
  const modC = R => {
    const c = R.modules.C, lv = c.levels, bias = c.bias;
    const al = bias.available ? bias.alignment : null;
    const sum = h('div', {}, bias.available ? h('div', { class: 'row', style: 'gap:6px;flex-wrap:wrap' }, bias.tfs.map(t => badge(t.tf + ': ' + (t.label || 'n/d'), t.bias === 'bull' ? 'buy' : t.bias === 'bear' ? 'sell' : ''))) : note('Bias non disponibile: ' + (bias.reason || 'dati insufficienti'), 'warn'),
      al != null ? h('div', {}, kv('Allineamento Bias', Math.round(al * 100) + '%  ' + (bias.direction === 'bull' ? '(rialzista)' : bias.direction === 'bear' ? '(ribassista)' : '(neutro)'), bias.direction === 'bull' ? 'buy' : bias.direction === 'bear' ? 'sell' : ''), gauge(al * 100, bias.direction === 'bear' ? 'bad' : 'good')) : null,
      lv.available ? lv.levels.slice(0, 4).map(x => h('div', { class: 'lv' }, h('span', {}, x.key + ' ' + num(x.price)), h('span', { class: x.consumed ? 'warn' : 'mut' }, x.consumed ? 'consumata' : sgn(x.distance_atr, 1) + ' ATR'))) : note('Livelli HTF non disponibili: ' + (lv.reason || ''), 'warn'));
    const det = h('div', {}, lv.available ? table(['Livello', '>Prezzo', '>Distanza', '>ATR', 'Stato'], [...lv.levels.map(x => h('tr', {}, td(x.key + ' · ' + x.name), td(num(x.price), 'right'), td(sgn(x.distance), 'right'), td(sgn(x.distance_atr, 1), 'right'), td(x.status, x.consumed ? 'warn' : ''))),
      lv.midnight_open ? h('tr', {}, td('Midnight Open'), td(num(lv.midnight_open.price), 'right'), td(sgn(lv.midnight_open.distance), 'right'), td(sgn(lv.midnight_open.distance_atr, 1), 'right'), td(lv.midnight_open.side)) : null].filter(Boolean)) : null,
      bias.available ? table(['TF', 'Bias', 'Trend SMC', 'vs EMA21'], bias.tfs.map(t => h('tr', {}, td(t.tf), td(t.label || 'n/d', t.bias === 'bull' ? 'buy' : t.bias === 'bear' ? 'sell' : ''), td(t.trend || '—'), td(t.ema_side === 'bull' ? 'sopra' : t.ema_side === 'bear' ? 'sotto' : '—')))) : null,
      note(c.note), note('Fonte: ' + c.source), h('a', { href: '#live', class: 'gold small' }, 'Vedi i livelli sul grafico LIVE (strato «Livelli HTF») →'));
    return mod('C', 'Livelli liquidità HTF & Bias MTF', null, sum, det);
  };

  // ---------- D ----------
  const modD = R => {
    const d = R.modules.D, v = d.volatility, reg = d.regime;
    const cls = { low: 'warn', normal: 'buy', high: 'warn', extreme: 'sell' }[v.class] || '';
    const sum = v.available ? h('div', {}, h('div', { class: 'row sb' }, h('div', {}, h('div', { class: 'small mut' }, 'ATR (14) M15'), h('div', { class: 'big' }, num(v.atr))), h('div', { class: 'right' }, h('div', { class: 'mid ' + cls }, v.label), h('div', { class: 'small mut' }, 'percentile ' + num(v.percentile, 0)))),
      bar(v.percentile, [[0, 20, 'rgba(245,158,11,.35)'], [20, 80, 'rgba(34,197,94,.35)'], [80, 95, 'rgba(245,158,11,.35)'], [95, 100, 'rgba(239,68,68,.45)']], 'percentile ' + v.percentile),
      reg.available ? kv('Regime di mercato', reg.label + ' (ER ' + num(reg.efficiency_ratio) + ')') : null) : note('Volatilità non disponibile: ' + (v.reason || ''), 'warn');
    const s = d.sessions.by_session || {};
    const det = h('div', {}, v.available ? h('div', {}, kv('Finestra storica', v.window_bars + ' barre M15'), kv('Min / mediana / max', num(v.min) + ' / ' + num(v.median) + ' / ' + num(v.max))) : null,
      Object.keys(s).length ? table(['Sessione', '>n', '>Range medio', '>Mov. netto', 'Tendenza'], Object.entries(s).map(([k, x]) => h('tr', {}, td(SESS[k] || k), td(x.n, 'right'), td(x.n ? num(x.avg_range) : 'n/d', 'right'), td(x.n ? sgn(x.avg_net) : 'n/d', 'right'), td(x.n ? x.tendency : x.reason || 'n/d')))) : note('Nessuna sessione chiusa con dati sufficienti.'),
      note('Percentile = rango medio dell\'ATR attuale nella finestra storica. Il regime è un\'interpretazione (rapporto di efficienza di Kaufman). Il comportamento per sessione è descrittivo su un campione piccolo (n), non una previsione.'));
    return mod('D', 'Filtro regime volatilità', v.available ? badge(v.label, cls) : badge('n/d'), sum, det);
  };

  // ---------- E ----------
  const macroCard = (name, m) => {
    if (!m || !m.available) return h('div', { class: 'card rsub' }, h('div', { class: 'row sb' }, h('b', {}, name), badge('IN ATTESA DI COLLEGAMENTO', 'warn')), note(m && m.reason ? m.reason : 'fonte dati non collegata: nessun effetto sul punteggio'));
    const up = m.direction === 'su';
    return h('div', { class: 'card rsub' }, h('div', { class: 'row sb' }, h('b', {}, name), badge(m.status === 'divergence' ? 'DIVERGENZA' : m.status === 'coherent' ? 'Coerente' : 'Neutro', m.status === 'divergence' ? 'sell' : m.status === 'coherent' ? 'buy' : '')),
      h('div', { class: 'row sb' }, h('div', { class: 'big' }, num(m.last, name === 'US10Y' ? 3 : 2)), h('div', { class: 'right' }, h('div', { class: up ? 'buy' : 'sell' }, (m.direction || '') + ' ' + sgn(m.change_pct, 2) + '%'), h('div', { class: 'small mut' }, 'agg. ' + fmt.ago(m.last_ts)))),
      DC.sparkline(m.series, { w: 220, h: 30, color: up ? 'var(--buy)' : 'var(--sell)' }),
      kv('Correlazione con XAU/USD', ['16', '96', '480'].map(w => (m.corr[w] != null ? num(m.corr[w]) : 'n/d')).join(' · '), ''), note('rendimenti M15 su 16 / 96 / 480 barre (4 h · 1 g · 5 g)'), note(m.detail || '', m.status === 'divergence' ? 'sell' : 'mut'));
  };
  const modE = (R, reload) => {
    const e = R.modules.E, m = e.macro, sl = e.slippage, lg = e.log;
    const sum = h('div', {}, h('div', { class: 'grid c2' }, macroCard('DXY', m.dxy), macroCard('US10Y', m.us10y)),
      h('div', { class: 'card rsub' }, h('div', { class: 'row sb' }, h('b', {}, 'Slippage'), badge(sl.available ? (sl.source === 'real' ? 'REALE' : 'SIMULATO (PAPER)') : 'nessun dato', sl.source === 'real' ? 'buy' : 'blue')),
        sl.available ? h('div', {}, kv('Medio', num(sl.mean, 3)), kv('Massimo', num(sl.max, 3)), kv('Operazioni', String(sl.count))) : note(sl.note), sl.available ? note(sl.state) : null),
      h('div', { class: 'card rsub' }, h('div', { class: 'row sb' }, h('b', {}, 'Log snapshot'), badge(lg.state === 'ok' ? 'Integro' : 'ALTERATO', lg.state === 'ok' ? 'buy' : 'sell')),
        kv('Snapshot registrati', String(lg.count)), kv('Ultimo', lg.last_id ? lg.last_id.slice(0, 10) + '… · ' + fmt.t(lg.last_ts) : 'nessuno')));
    const list = h('div', { id: 'snap-list' }, h('button', { class: 'btn sm', onclick: async () => { const box = document.getElementById('snap-list'); try { const r = await DC.api('/radar/snapshots?limit=10'); box.replaceChildren(r.snapshots.length ? table(['ID', 'Quando', 'Esito', 'Integrità'], r.snapshots.map(x => h('tr', { style: 'cursor:pointer', onclick: async () => { try { const d = await DC.api('/radar/snapshots/' + x.id); const pre = h('pre', { class: 'snap' }, JSON.stringify(d.payload, null, 1)); box.append(pre); } catch (err) { DC.toast(err.message, 'err'); } } }, td(x.id.slice(0, 10) + '…'), td(fmt.t(x.ts)), td(x.kind + (x.direction ? ' ' + x.direction : '')), td(x.intact ? 'integro' : 'ALTERATO', x.intact ? 'buy' : 'sell')))) : note('Nessuno snapshot registrato.')); } catch (err) { DC.toast(err.message, 'err'); } } }, 'Mostra gli ultimi snapshot'));
    const det = h('div', {}, sl.available && sl.by_session ? table(['Sessione', '>n', '>Medio', '>Max'], Object.entries(sl.by_session).map(([k, x]) => h('tr', {}, td(SESS[k] || k), td(x.n, 'right'), td(num(x.mean, 3), 'right'), td(num(x.max, 3), 'right')))) : null,
      note('Lo slippage reale sarà misurato quando il broker sarà collegato: finora è il modello della simulazione PAPER.'), note('Ogni snapshot ha id = sha1 del contenuto: se il contenuto cambia l\'integrità fallisce.'), list);
    return mod('E', 'Correlazione macro & Slippage detect', null, sum, det);
  };

  // ---------- F ----------
  const modF = R => {
    const f = R.modules.F, c = f.costs, b = f.breaker, pl = c.per_lot;
    const sum = h('div', {}, h('div', { class: 'row sb' }, h('span', { class: 'small mut' }, 'Perdita giornaliera realizzata'), badge(num(b.pct_used, 0) + '% del limite', STATE_CLS[b.state])),
      gauge(Math.min(100, b.pct_used), b.state === 'tripped' ? 'bad' : b.state === 'warning' ? 'warn' : 'good'), kv('Limite giornaliero', num(b.limit) + ' (' + b.limit_pct + '%)'), kv('Perdita attuale', num(b.loss), b.loss > 0 ? 'sell' : ''),
      kv('Split lotti TP1/TP2/TP3', f.risk.tp_split.map(x => Math.round(x * 100) + '%').join(' / ')), kv('Break-even a TP1', c.breakeven_after_tp1 ? (c.breakeven_net ? 'sì, netto' : 'sì, semplice') : 'no'));
    const det = h('div', {}, table(['Costo per 1 lotto', '>Valore', 'Fonte'], [
      h('tr', {}, td('Commissione per lato'), td(num(pl.commission_per_side), 'right'), td(c.sources.commission)), h('tr', {}, td('Commissione round-turn'), td(num(pl.commission_round_turn), 'right'), td('2 × per lato')),
      h('tr', {}, td('Spread (' + num(pl.spread_usd) + ' USD)'), td(num(pl.spread_cost), 'right'), td(c.sources.spread)), h('tr', {}, td('Costo complessivo'), td(num(pl.total_round_turn), 'right'), td('commissioni + spread')),
      h('tr', {}, td('Swap long/short per notte'), td(num(c.swap.long_per_night) + ' / ' + num(c.swap.short_per_night), 'right'), td(c.swap.source)), h('tr', {}, td('Altri costi del broker'), td('n/d', 'right'), td(c.sources.other_costs))]),
      note(c.breakeven_note), note(b.basis + '. ' + b.effect + '.'), kv('Capitale', num(f.risk.capital, 0)), kv('Rischio per operazione', f.risk.risk_per_trade_pct + '%'), kv('Operazioni contemporanee max', String(f.risk.max_concurrent)),
      h('a', { href: '#settings', class: 'gold small' }, 'Modifica split, break-even e commissioni nelle Impostazioni →'));
    return mod('F', 'Gestione trade, costi & parametri risk', badge(b.label, STATE_CLS[b.state]), sum, det);
  };

  // ---------- G ----------
  const modG = (R, reload) => {
    const g = R.modules.G, s = g.stats, o = s.report.overall, wf = g.walkforward;
    const eq = (s.equity || []).map(x => x.equity);
    const crit = wf.criteria || [];
    const sum = h('div', {}, h('div', { class: 'grid k' }, [['Operazioni', o.trades], ['Vincenti', o.wins], ['Perdenti', o.losses], ['Win rate', o.win_rate != null ? num(o.win_rate, 1) + '%' : 'n/d'], ['Profit Factor', o.profit_factor != null ? num(o.profit_factor) : 'n/d'], ['Expectancy', o.expectancy != null ? num(o.expectancy) : 'n/d'], ['Drawdown max', o.max_drawdown != null ? num(o.max_drawdown) : 'n/d']].map(([k, v]) => h('div', { class: 'card kpi' }, h('div', { class: 'mut small' }, k), h('div', { class: 'mid' }, String(v))))),
      DC.sparkline(eq, { w: 260, h: 30 }), note('Curva di equity (operazioni PAPER simulate)'),
      h('div', { style: 'margin-top:8px' }, h('b', {}, 'Walk-Forward Gate')),
      wf.state === 'done' ? h('div', {}, kv('Progresso soglia', wf.passed + ' / ' + wf.total + ' criteri (' + Math.round(wf.progress * 100) + '%)'), gauge(wf.progress * 100, wf.validated ? 'good' : 'warn'), kv('Test completati', wf.folds_completed + ' / ' + wf.folds_total))
        : note(wf.state === 'running' ? 'Walk-Forward in corso…' : wf.message || 'mai eseguito', wf.state === 'failed' ? 'sell' : 'warn'));
    const folds = wf.checkpoints || [];
    const det = h('div', {}, crit.length ? table(['Criterio', 'Valore', 'Soglia', ''], crit.map(c => h('tr', {}, td(c.label), td(c.text), td(String(c.threshold ?? '')), td(c.passed === true ? '✓' : c.passed === false ? '✗' : '–', c.passed === true ? 'buy' : c.passed === false ? 'sell' : 'mut')))) : null,
      folds.length ? table(['Punto di controllo', '>Op. OOS', '>P&L OOS', '>PF OOS'], folds.map(f => h('tr', {}, td(fmt.t(f.start).split(',')[0] + ' → ' + fmt.t(f.end).split(',')[0]), td(f.oos_trades ?? 'n/d', 'right'), td(f.oos_net_pnl != null ? sgn(f.oos_net_pnl) : 'n/d', 'right'), td(f.oos_profit_factor != null ? num(f.oos_profit_factor) : 'n/d', 'right')))) : null,
      wf.missing && wf.missing.length ? note('Criteri mancanti: ' + wf.missing.join(', '), 'warn') : null,
      note('Parametri fissi: il test misura la stabilità fuori campione, non ottimizza. Un buon backtest da solo non valida la strategia.'),
      h('div', { class: 'row', style: 'gap:6px;flex-wrap:wrap;margin-top:8px' },
        h('select', { id: 'wf-tf' }, ['M15', 'M5', 'H1'].map(t => h('option', { value: t }, t))), h('select', { id: 'wf-days' }, [90, 180, 365].map(d => h('option', { value: d, selected: d === 180 }, d + ' giorni'))), h('select', { id: 'wf-folds' }, [3, 4, 6].map(d => h('option', { value: d, selected: d === 4 }, d + ' finestre'))),
        h('button', { class: 'btn gold sm', id: 'wf-start', disabled: wf.state === 'running', onclick: async () => { try { await DC.api('/radar/walkforward', { method: 'POST', body: { tf: v('wf-tf'), days: +v('wf-days'), folds: +v('wf-folds') } }); DC.toast('Walk-Forward avviato', 'ok'); reload(); } catch (e) { DC.toast(e.message, 'err'); } } }, 'Avvia Walk-Forward')));
    return mod('G', 'Statistiche significative & Walk-Forward Gate', badge(wf.validated ? 'VALIDATA' : 'NON VALIDATA', wf.validated ? 'buy' : 'sell'), sum, det);
  };
  const v = id => document.getElementById(id).value;

  // ---------- H ----------
  const hist = (title, d, cls) => h('div', {}, h('div', { class: 'small', style: 'margin:6px 0 2px' }, h('b', {}, title), h('span', { class: 'mut' }, ' · media ' + (d.mean != null ? num(d.mean) + ' R' : 'n/d') + ' · max ' + (d.max != null ? num(d.max) + ' R' : 'n/d'))),
    d.histogram.map(b => h('div', { class: 'hrow' }, h('span', { class: 'hl' }, b.label), h('div', { class: 'hbar' }, h('i', { class: cls, style: 'width:' + b.pct + '%' })), h('span', { class: 'hn' }, b.n))));
  const modH = (R, reload, fil) => {
    const e = R.modules.H, F = fil;
    const sel = (k, lab) => h('select', { 'data-f': k, onchange: ev => { F[k] = ev.target.value || null; reload(true); } }, h('option', { value: '' }, lab + ': tutti'), (e.options[k] || []).map(x => h('option', { value: x, selected: F[k] === x }, x)));
    const sum = h('div', {}, h('div', { class: 'row', style: 'gap:6px;flex-wrap:wrap' }, badge(e.trades + ' operazioni', 'blue'), badge('MFE max ' + (e.mfe.max != null ? num(e.mfe.max) + ' R' : 'n/d'), 'buy'), badge('MAE max ' + (e.mae.max != null ? num(e.mae.max) + ' R' : 'n/d'), 'sell')),
      e.trades ? null : note('Nessuna operazione chiusa con escursioni registrate (le operazioni precedenti all\'aggiornamento non le hanno e non vengono stimate).', 'warn'),
      h('div', { class: 'row', style: 'gap:6px;flex-wrap:wrap;margin-top:6px' }, sel('session', 'Sessione'), sel('weekday', 'Giorno'), sel('strategy', 'Strategia'), sel('direction', 'Direzione'), sel('tf', 'TF')));
    const det = h('div', {}, hist('MFE – massima escursione favorevole', e.mfe, 'good'), hist('MAE – massima escursione sfavorevole', e.mae, 'bad'), note(e.basis + ' · unità: ' + e.unit));
    return mod('H', 'Tracker escursione trade (MAE / MFE)', null, sum, det, { open: false });
  };

  DC.page('radar', {
    render(root) {
      const fil = { session: null, weekday: null, strategy: null, direction: null, tf: null };
      const head = h('div', { class: 'row sb', style: 'margin-bottom:8px' }, h('h2', { style: 'margin:0' }, 'Radar'), h('span', { class: 'small mut', id: 'radar-upd' }, 'caricamento…'));
      const warn = h('div', { id: 'radar-warn' }), grid = h('div', { class: 'rgrid', id: 'radar-grid' }, h('div', { class: 'card empty' }, 'Caricamento dei moduli…'));
      root.append(head, warn, grid);
      let busy = false, last = 0, openState = {};
      const load = async (force) => {
        if (busy || (!force && Date.now() - last < 14000)) return; busy = true; last = Date.now();
        try {
          const R = await DC.api('/radar');
          let H = R.modules.H; if (Object.values(fil).some(Boolean)) { try { H = await DC.api('/radar/excursions?' + Object.entries(fil).filter(([, x]) => x).map(([k, x]) => (k === 'session' ? 'session=' : k + '=') + encodeURIComponent(x)).join('&')); } catch (e) { /* filtro non applicabile */ } }
          R.modules.H = H;
          document.querySelectorAll('#radar-grid .rmod').forEach(m => { openState[m.dataset.mod] = !m.querySelector('.rdet').hidden; });
          const reload = f => load(!!f || true);
          const cards = [modA(R, reload), modB(R), modC(R), modD(R), modE(R, reload), modF(R), modG(R, reload), modH(R, reload, fil)];
          grid.replaceChildren(...cards);
          cards.forEach(c => { if (openState[c.dataset.mod]) { c.querySelector('.rdet').hidden = false; const b = c.querySelector('button[aria-expanded]'); b.setAttribute('aria-expanded', 'true'); b.textContent = 'Riduci'; } });
          const stale = R.view.stale;
          warn.replaceChildren(...[!R.enabled ? h('div', { class: 'warnbox' }, 'Il Radar è DISATTIVATO nelle impostazioni: il motore ignora queste letture (restano visibili).') : null,
            stale ? h('div', { class: 'warnbox' }, 'Nessuna valutazione recente del motore' + (R.view.evaluated_at ? ' (ultima ' + fmt.ago(R.view.evaluated_at) + ')' : '') + ': livelli, bias e volatilità non sono aggiornati.') : null].filter(Boolean));
          document.getElementById('radar-upd').textContent = 'Valutazione ' + (R.view.evaluated_at ? fmt.ago(R.view.evaluated_at) : 'n/d') + ' · aggiornato alle ' + new Date(R.now).toLocaleTimeString('it-IT');
        } catch (e) { grid.replaceChildren(h('div', { class: 'card sell' }, 'Radar non disponibile: ' + e.message)); }
        busy = false;
      };
      load(true); DC.pageOn('summary', () => load(false));
    },
  });
})();
