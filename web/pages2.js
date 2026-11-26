/* Pagine: SMART MONEY, VOLUME ANALYSIS, ECONOMIC NEWS, TRADE JOURNAL */
(function () {
  const { h, fmt } = DC;
  const TFS = ['M1', 'M5', 'M15', 'H1', 'H4', 'D1'];
  const KIND_IT = { bos_bull: 'BOS rialzista', bos_bear: 'BOS ribassista', choch_bull: 'CHoCH rialzista', choch_bear: 'CHoCH ribassista', choch_confirmed_bull: 'CHoCH rialzista confermato', choch_confirmed_bear: 'CHoCH ribassista confermato',
    bos_unconfirmed_bull: 'BOS rialzista non confermato', bos_unconfirmed_bear: 'BOS ribassista non confermato', choch_unconfirmed_bull: 'CHoCH rialzista non confermato', choch_unconfirmed_bear: 'CHoCH ribassista non confermato',
    false_bos_bull: 'BOS rialzista FALSO', false_bos_bear: 'BOS ribassista FALSO', false_choch_bull: 'CHoCH rialzista FALSO', false_choch_bear: 'CHoCH ribassista FALSO', fvg_bull: 'FVG rialzista', fvg_bear: 'FVG ribassista',
    fvg_partial_bull: 'FVG rialzista parziale', fvg_partial_bear: 'FVG ribassista parziale', fvg_mitigated_bull: 'FVG rialzista mitigato', fvg_mitigated_bear: 'FVG ribassista mitigato', equal_highs: 'Equal Highs', equal_lows: 'Equal Lows',
    sweep_high: 'Sweep dei massimi', sweep_low: 'Sweep dei minimi', sweep_reclaim_high: 'Rientro dopo sweep dei massimi', sweep_reclaim_low: 'Rientro dopo sweep dei minimi', ob_bull: 'Order Block rialzista', ob_bear: 'Order Block ribassista',
    ob_retest_bull: 'Retest OB rialzista', ob_retest_bear: 'Retest OB ribassista', ob_invalidated_bull: 'OB rialzista invalidato', ob_invalidated_bear: 'OB ribassista invalidato',
    buy_pressure: 'Pressione compratrice', sell_pressure: 'Pressione venditrice', volume_spike: 'Anomalia di volume', range_expansion: 'Espansione di range', accumulation_candidate: 'Possibile accumulazione', distribution_candidate: 'Possibile distribuzione' };
  const kindName = k => KIND_IT[k] || k.replaceAll('_', ' ');
  const dcol = d => d === 'bull' ? 'buy' : d === 'bear' ? 'sell' : 'mut';
  const tfChips = (cur, on) => h('div', { class: 'chips' }, TFS.map(t => h('button', { class: 'chip' + (t === cur ? ' on' : ''), onclick: () => on(t) }, t)));

  // ---------------- SMART MONEY ----------------
  DC.page('smart', {
    render(root, q) {
      let tf = q.tf || 'M15'; const box = h('div', {});
      const load = async () => {
        box.replaceChildren(h('div', { class: 'empty' }, 'Caricamento…'));
        try {
          const [chart, snap] = await Promise.all([DC.api('/analysis/smc/chart?timeframe=' + tf + '&limit=300'), DC.api('/analysis/snapshot')]);
          const sn = (snap.timeframes || {})[tf], smc = sn && sn.smc;
          const head = h('div', { class: 'card' }, h('div', { class: 'row sb' }, h('b', {}, 'Struttura ' + tf), h('button', { class: 'btn sm', onclick: () => DC.go('live', { tf }) }, 'Apri sul grafico')),
            !sn || sn.status !== 'ok' ? h('div', { class: 'warn small' }, 'Dati insufficienti per ' + tf + ' (' + (sn ? sn.bars : 0) + '/' + (sn ? sn.min_bars : 60) + ' barre): nessuna analisi.') :
              h('div', { class: 'grid c3' }, h('div', {}, h('div', { class: 'mut small' }, 'Trend SMC'), h('div', { class: 'mid ' + dcol(smc && smc.trend) }, smc && smc.trend ? (smc.trend === 'bull' ? 'Rialzista' : 'Ribassista') : 'Non definito')),
                h('div', {}, h('div', { class: 'mut small' }, 'CHoCH in attesa di conferma'), h('div', { class: 'mid' }, smc && smc.choch_pending ? (smc.choch_pending.dir === 'bull' ? 'Rialzista' : 'Ribassista') : 'Nessuno')),
                h('div', {}, h('div', { class: 'mut small' }, 'Ultimo swing high / low'), h('div', { class: 'mid' }, smc && smc.last_swing_high ? fmt.px(smc.last_swing_high.price) : '—', ' / ', smc && smc.last_swing_low ? fmt.px(smc.last_swing_low.price) : '—'))));
          const zones = chart.zones.filter(z => ['open', 'partial', 'active', 'mitigated'].includes(z.state)).sort((a, b) => b.formed_ts.localeCompare(a.formed_ts)).slice(0, 40);
          const zt = h('div', { class: 'card scroll' }, h('b', {}, 'Zone attive (' + zones.length + ')'),
            zones.length ? h('table', {}, h('thead', {}, h('tr', {}, ['Tipo', 'Dir.', 'Prezzo', 'Stato', 'Formata'].map(x => h('th', {}, x)))), h('tbody', {}, zones.map(z => h('tr', {},
              h('td', {}, { fvg: 'FVG', ob: 'Order Block', eqh: 'Equal Highs', eql: 'Equal Lows' }[z.kind]), h('td', { class: dcol(z.direction) }, z.direction === 'bull' ? '▲' : '▼'),
              h('td', {}, z.top === z.bottom ? fmt.px(z.top) : fmt.px(z.bottom) + ' – ' + fmt.px(z.top)), h('td', {}, { open: 'aperto', partial: 'riempito ' + Math.round((z.fill_pct || 0) * 100) + '%', active: 'attivo', mitigated: 'mitigato' + (z.retest_count ? ' (' + z.retest_count + ' retest)' : '') }[z.state] || z.state), h('td', { class: 'mut' }, fmt.t(z.formed_ts)))))) : h('div', { class: 'empty' }, 'Nessuna zona attiva.'));
          const evs = chart.events.filter(e => !e.kind.endsWith('_pressure')).slice(-60).reverse();
          const et = h('div', { class: 'card scroll' }, h('b', {}, 'Eventi recenti'), evs.length ? h('table', {}, h('tbody', {}, evs.map(e => h('tr', {}, h('td', { class: 'mut' }, fmt.t(e.ts)), h('td', { class: dcol(e.direction) }, kindName(e.kind)), h('td', { class: 'right' }, fmt.px(e.price)), h('td', { class: 'mut small' }, e.details && e.details.level ? 'livello ' + fmt.px(e.details.level) : ''))))) : h('div', { class: 'empty' }, 'Nessun evento nel periodo.'));
          box.replaceChildren(head, h('div', { class: 'grid c2' }, zt, et), h('div', { class: 'small mut' }, 'Ogni struttura è riconosciuta da condizioni matematiche documentate (docs/smc.md); non sono segnali operativi.'));
        } catch (e) { box.replaceChildren(h('div', { class: 'card sell' }, e.message)); }
      };
      const chips = h('div', {}); const draw = () => { chips.replaceChildren(tfChips(tf, t => { tf = t; draw(); load(); })); }; draw();
      root.append(h('h2', {}, 'Smart Money'), chips, box); load(); DC.pageOn('analysis', load);
    },
  });

  // ---------------- VOLUME ANALYSIS ----------------
  DC.page('volume', {
    render(root, q) {
      let tf = q.tf || 'M15'; const chips = h('div', {}), evbox = h('div', { class: 'card scroll' });
      const flow = h('div', { class: 'card fl', id: 'flowcard' }, h('b', {}, 'Flussi di mercato'), h('div', { class: 'warnbox', id: 'fl-warn' }, 'caricamento…'), h('div', { id: 'fl-win' }),
        h('h4', {}, 'Disponibilità dei dati'), h('div', { class: 'scroll' }, h('table', {}, h('thead', {}, h('tr', {}, ['Indicatore', 'Stato', 'Tipo', 'Nota'].map(x => h('th', {}, x)))), h('tbody', { id: 'fl-av' }))),
        h('h4', {}, 'Volume Profile (24h) · ', h('span', { id: 'fl-pbasis' })), h('canvas', { id: 'fl-prof', style: 'width:100%;height:260px' }), h('div', { id: 'fl-pnote', class: 'small mut' }),
        h('h4', {}, 'CVD stimato (finestra del grafico)'), h('canvas', { id: 'fl-cvd', style: 'width:100%;height:90px' }), h('div', { id: 'fl-cvdnote', class: 'small mut' }),
        h('h4', {}, 'COT Report · oro COMEX ', DC.qtag('observed')), h('div', { id: 'fl-cotnote', class: 'small mut' }),
        h('div', { class: 'scroll' }, h('table', {}, h('thead', {}, h('tr', {}, ['Categoria', 'Long', 'Short', 'Net', 'Δ sett.', '% OI', 'Perc. 52s'].map(x => h('th', {}, x)))), h('tbody', { id: 'fl-cot' }))), h('div', { id: 'fl-oi', class: 'small', style: 'margin-top:6px' }));
      const loadEv = async () => {
        try { const r = await DC.api('/analysis/events?category=flow&timeframe=' + tf + '&limit=30');
          evbox.replaceChildren(h('b', {}, 'Ultimi eventi di flusso ' + tf), r.events.length ? h('table', {}, h('tbody', {}, r.events.map(e => h('tr', {}, h('td', { class: 'mut' }, fmt.t(e.ts)), h('td', { class: dcol(e.direction) }, kindName(e.kind)), h('td', { class: 'right' }, fmt.px(e.price)),
            h('td', { class: 'small' }, e.details.buy_pct != null ? 'BUY ' + Math.round(e.details.buy_pct) + '% / SELL ' + Math.round(e.details.sell_pct) + '%' : e.details.z != null ? 'z=' + fmt.n(e.details.z, 1) : e.details.flow_ratio != null ? 'flusso ' + Math.round(e.details.flow_ratio * 100) + '%' : ''), h('td', {}, DC.qtag('interpretation')))))) : h('div', { class: 'empty' }, 'Nessun evento di flusso: servono barre sufficienti e attività oltre soglia.'));
        } catch (e) { evbox.replaceChildren(h('div', { class: 'sell' }, e.message)); }
      };
      const draw = () => { chips.replaceChildren(tfChips(tf, t => { tf = t; draw(); FlowPanel.load(tf); loadEv(); })); }; draw();
      root.append(h('h2', {}, 'Volume Analysis'), chips, flow, evbox);
      FlowPanel.load(tf); FlowPanel.loadCot(); loadEv(); DC.pageOn('analysis', () => { FlowPanel.load(tf); loadEv(); });
    },
  });

  // ---------------- ECONOMIC NEWS ----------------
  DC.page('news', {
    render(root) {
      const box = h('div', {}), form = h('form', { class: 'card' });
      const IMP = { high: ['Alto', 'sell'], medium: ['Medio', 'warn'], low: ['Basso', ''] };
      const load = async () => {
        try {
          const r = await DC.api('/news/upcoming?hours=96'); const bo = r.blackout;
          const row = e => h('tr', {}, h('td', {}, h('div', {}, fmt.t(e.ts)), h('div', { class: 'small mut' }, new Date(e.ts).toISOString().slice(11, 16) + ' UTC' + (e.tz_original ? ' · orig. ' + e.tz_original : ''))),
            h('td', {}, h('span', { class: 'badge ' + IMP[e.impact][1] }, IMP[e.impact][0])), h('td', {}, h('div', {}, e.title), h('div', { class: 'small mut' }, e.currency + ' · ' + e.category.replaceAll('_', ' ') + (e.key_event ? ' · evento chiave (finestra estesa)' : ''))),
            h('td', {}, e.previous || '—'), h('td', {}, e.forecast || '—'), h('td', { class: 'mut' }, e.actual || 'n/d'),
            h('td', {}, h('div', { class: 'small' }, e.source), h('span', { class: 'badge ' + (e.status === 'confirmed' ? 'buy' : 'warn') }, e.status === 'confirmed' ? 'confermata' : 'INDISCREZIONE')));
          const head = h('thead', {}, h('tr', {}, ['Orario', 'Impatto', 'Evento', 'Precedente', 'Previsto', 'Effettivo', 'Fonte'].map(x => h('th', {}, x))));
          box.replaceChildren(
            h('div', { class: 'card' }, h('div', { class: 'row sb' }, h('div', {}, h('b', {}, 'Filtro notizie'), h('div', { class: 'small mut' }, r.params.enabled ? 'Sospende i nuovi segnali ' + r.params.before_min + ' min prima / ' + r.params.after_min + ' min dopo eventi ' + ({ high: 'ad alto impatto', medium: 'di impatto medio o alto', low: 'di qualunque impatto' })[r.params.min_impact] + ' (finestre estese per FOMC/NFP/CPI/PCE/Powell)' : 'DISATTIVATO nelle impostazioni')),
              h('span', { class: 'badge ' + (bo.active ? 'warn' : 'buy') }, bo.active ? 'SOSPENSIONE ATTIVA' : 'Nessuna sospensione')), bo.active ? h('div', { class: 'warn small', style: 'margin-top:6px' }, bo.reason) : null),
            h('h2', {}, 'Prossimi eventi'), h('div', { class: 'card scroll' }, r.events.length ? h('table', {}, head, h('tbody', {}, r.events.map(row))) : h('div', { class: 'empty' }, 'Nessun evento in calendario nelle prossime 96 ore, oppure il calendario non è ancora stato scaricato. Usa «Aggiorna calendario».')),
            r.recent.length ? h('details', { class: 'card' }, h('summary', {}, 'Eventi recenti (ultime ore)'), h('div', { class: 'scroll' }, h('table', {}, head, h('tbody', {}, r.recent.map(row))))) : null,
            h('div', { class: 'small mut' }, r.source_note));
        } catch (e) { box.replaceChildren(h('div', { class: 'card sell' }, e.message)); }
      };
      const f = {}; const field = (id, label, el) => { f[id] = el; return h('div', {}, h('label', { class: 'f', for: id }, label), el); };
      form.append(h('b', {}, 'Aggiungi evento manuale (es. geopolitico)'),
        field('mt', 'Titolo', h('input', { id: 'mt', required: true, minlength: 3, maxlength: 200, placeholder: 'Descrizione dell\'evento' })),
        field('mw', 'Orario (ora locale)', h('input', { id: 'mw', type: 'datetime-local', required: true })),
        h('div', { class: 'grid c3' }, field('mi', 'Impatto', h('select', { id: 'mi' }, h('option', { value: 'high' }, 'Alto'), h('option', { value: 'medium' }, 'Medio'), h('option', { value: 'low' }, 'Basso'))),
          field('ms', 'Stato', h('select', { id: 'ms' }, h('option', { value: 'unconfirmed' }, 'Indiscrezione (non sospende i segnali)'), h('option', { value: 'confirmed' }, 'Confermata'))),
          field('mf', 'Fonte', h('input', { id: 'mf', value: 'manuale' }))),
        h('div', { class: 'row', style: 'margin-top:10px' }, h('button', { class: 'btn gold', type: 'submit' }, 'Aggiungi'),
          h('button', { class: 'btn', type: 'button', onclick: async () => { try { const r = await DC.api('/news/refresh', { method: 'POST' }); DC.toast(r.ok ? 'Calendario aggiornato (' + r.saved + ' eventi)' : 'Calendario non raggiungibile: nessun evento aggiornato', r.ok ? 'ok' : 'err'); load(); } catch (e) { DC.toast(e.message, 'err'); } } }, 'Aggiorna calendario')));
      form.addEventListener('submit', async e => { e.preventDefault(); try { await DC.api('/news/manual', { method: 'POST', body: { title: f.mt.value, ts: new Date(f.mw.value).toISOString(), impact: f.mi.value, status: f.ms.value, source: f.mf.value || 'manuale' } }); DC.toast('Evento aggiunto', 'ok'); form.reset(); load(); } catch (x) { DC.toast(x.message, 'err'); } });
      root.append(h('h2', {}, 'Economic News'), box, form); DC.every(load, 60000);
    },
  });

  // ---------------- TRADE JOURNAL ----------------
  DC.page('journal', {
    render(root) {
      const box = h('div', {});
      const load = async () => {
        try {
          const r = await DC.api('/journal?limit=200');
          if (!r.journal.length) { box.replaceChildren(h('div', { class: 'card empty' }, 'Il journal è vuoto: ogni segnale emesso verrà registrato automaticamente con motivazioni ed esito.')); return; }
          box.replaceChildren(h('div', { class: 'card scroll' }, h('table', {}, h('thead', {}, h('tr', {}, ['Data/ora', 'Dir.', 'TF', 'Entry', 'SL', 'TP1/TP2/TP3', 'Conf.', 'Esito', ''].map(x => h('th', {}, x)))),
            h('tbody', {}, r.journal.flatMap(j => { const st = DC.STATUS[j.status] || [j.status, '']; const more = h('tr', { hidden: true }, h('td', { colspan: 9 }, h('div', { class: 'small' }, 'Conferme: '), h('ul', { class: 'why' }, j.confirmations.map(c => h('li', {}, c))), h('div', { class: 'small mut' }, 'Famiglie: ' + j.families.join(', ') + ' · strategia ' + j.strategy_version + ' · ' + j.mode)));
              return [h('tr', {}, h('td', {}, fmt.t(j.created_ts)), h('td', {}, DC.dirBadge(j.direction)), h('td', {}, j.timeframe), h('td', {}, fmt.px(j.entry)), h('td', { class: 'sell' }, fmt.px(j.sl)), h('td', { class: 'small' }, j.tps.map(fmt.px).join(' / ')), h('td', {}, Math.round(j.score)),
                h('td', {}, h('span', { class: 'badge ' + st[1] }, st[0]), j.pnl != null ? h('div', { class: j.pnl >= 0 ? 'buy' : 'sell' }, (j.pnl >= 0 ? '+' : '') + fmt.n(j.pnl) + (j.r != null ? ' (' + fmt.n(j.r) + 'R)' : '')) : null),
                h('td', {}, h('button', { class: 'btn sm', onclick: () => { more.hidden = !more.hidden; } }, 'Motivi'), ' ', h('button', { class: 'btn sm', onclick: () => DC.go('live', { tf: j.chart_ref.timeframe, until: j.chart_ref.until }) }, 'Grafico'))), more]; })))),
            h('div', { class: 'small mut' }, 'Registro automatico di ogni segnale (anche annullati/scaduti). Riferimento al grafico = candele fino all\'istante del segnale.'));
        } catch (e) { box.replaceChildren(h('div', { class: 'card sell' }, e.message)); }
      };
      root.append(h('h2', {}, 'Trade Journal'), box); load(); DC.pageOn('signal', load);
    },
  });
})();
