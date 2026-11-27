/* Componenti condivisi (usati da DASHBOARD e RADAR): mini-grafico e riquadro SPREAD. */
(function () {
  const { h, fmt } = DC;
  const SVGNS = 'http://www.w3.org/2000/svg';

  /** Mini-grafico a linea (SVG). `values` = numeri reali; con meno di 2 punti mostra «dati insufficienti». */
  DC.sparkline = function (values, opts = {}) {
    const w = opts.w || 120, hgt = opts.h || 28, color = opts.color || 'var(--gold)';
    const v = (values || []).filter(x => x != null && isFinite(x));
    if (v.length < 2) return h('div', { class: 'small mut spark-empty' }, 'dati insufficienti');
    const lo = Math.min(...v), hi = Math.max(...v), span = hi - lo || 1;
    const pts = v.map((y, i) => (i / (v.length - 1) * w).toFixed(1) + ',' + (hgt - 2 - (y - lo) / span * (hgt - 4)).toFixed(1)).join(' ');
    const svg = document.createElementNS(SVGNS, 'svg');
    svg.setAttribute('viewBox', '0 0 ' + w + ' ' + hgt); svg.setAttribute('class', 'spark'); svg.setAttribute('preserveAspectRatio', 'none');
    const pl = document.createElementNS(SVGNS, 'polyline');
    pl.setAttribute('points', pts); pl.setAttribute('fill', 'none'); pl.setAttribute('stroke', color); pl.setAttribute('stroke-width', '1.5'); pl.setAttribute('vector-effect', 'non-scaling-stroke');
    svg.append(pl);
    return svg;
  };

  const SP_STATE = { normal: ['NORMALE', 'buy'], elevated: ['ELEVATO', 'warn'], critical: ['CRITICO', 'sell'], learning: ['BASELINE IN COSTRUZIONE', 'blue'], unavailable: ['FEED NON DISPONIBILE', 'sell'] };
  const fv = x => x ? x.usd.toFixed(2) + ' USD · ' + x.points.toFixed(0) + ' pt · ' + x.pips.toFixed(1) + ' pip' : 'n/d';

  /** Riquadro SPREAD. Restituisce {el, update(spreadSnapshot)}. Nessun valore è inventato: senza dati mostra il motivo. */
  DC.spreadTile = function (opts = {}) {
    const badge = h('span', { class: 'badge' }, '—'), cur = h('div', { class: 'big' }, '—'), curSub = h('div', { class: 'small mut' });
    const rows = h('div', {}), note = h('div', { class: 'small' }), src = h('div', { class: 'small mut' }), chart = h('div', { class: 'sparkbox' });
    const el = h('div', { class: 'card spread-tile' }, h('div', { class: 'row sb' }, h('div', { class: 'mut small' }, 'SPREAD XAU/USD (acquisito automaticamente)'), badge), cur, curSub, chart, rows, note, src);
    let hist = [], lastFetch = 0;
    const loadHist = async () => {
      if (Date.now() - lastFetch < 30000) return; lastFetch = Date.now();
      try { const d = await DC.api('/market/spread?minutes=' + (opts.minutes || 60)); hist = d.history || []; draw(); } catch (e) { /* storico non disponibile: il grafico mostra «dati insufficienti» */ }
    };
    const draw = () => chart.replaceChildren(DC.sparkline(hist.map(x => x.avg), { w: 220, h: 32 }), h('div', { class: 'small mut' }, 'ultima ora · media al minuto' + (hist.length ? ' (' + hist.length + ' punti)' : '')));
    const kv = (k, v, cls) => h('div', { class: 'lv' }, h('span', { class: 'mut' }, k), h('span', { class: cls || '' }, v));
    const update = (sp) => {
      if (!sp) { badge.textContent = 'FEED NON DISPONIBILE'; badge.className = 'badge sell'; cur.textContent = 'n/d'; cur.className = 'big mut'; curSub.textContent = 'nessun dato di spread ricevuto dal sistema'; rows.replaceChildren(); note.textContent = ''; src.textContent = ''; return; }
      const st = SP_STATE[sp.state] || [sp.state, ''];
      badge.textContent = st[0]; badge.className = 'badge ' + st[1];
      if (sp.state === 'unavailable') {
        cur.textContent = 'n/d'; cur.className = 'big sell';
        curSub.textContent = sp.reason || '';
        rows.replaceChildren(kv('Ultimo aggiornamento ricevuto', sp.last_update ? fmt.t(sp.last_update) + ' (' + fmt.ago(sp.last_update) + ')' : 'mai'),
          sp.last_known ? kv('Ultimo valore noto (NON attuale)', fv(sp.last_known), 'mut') : null);
        note.className = 'small warn'; note.textContent = 'Nuovi segnali bloccati se i dati non sono affidabili. Lo spread non viene stimato.';
      } else {
        cur.textContent = sp.current.usd.toFixed(2); cur.className = 'big ' + st[1];
        curSub.textContent = sp.current.points.toFixed(0) + ' punti · ' + sp.current.pips.toFixed(1) + ' pip';
        const ch = sp.change;
        rows.replaceChildren(kv('Medio (' + sp.window_min + ' min)', fv(sp.average)), kv('Mediana (baseline)', fv(sp.median)),
          kv('Massimo giornata di trading', fv(sp.session_max)),
          kv('Variazione dall\'ultima quotazione', ch ? (ch.usd >= 0 ? '+' : '') + ch.usd.toFixed(2) + ' USD' : 'n/d', ch && ch.usd > 0 ? 'warn' : ''),
          kv('Rapporto vs mediana', sp.ratio_vs_median != null ? '×' + sp.ratio_vs_median.toFixed(2) : 'n/d'));
        note.className = 'small ' + (sp.widening ? 'sell' : 'mut');
        note.textContent = sp.widening ? 'ALLARGAMENTO IMPROVVISO dello spread' : sp.state === 'learning' ? 'Servono più quotazioni per calcolare la baseline (' + sp.samples + ' raccolte): nessun blocco.' : '';
      }
      src.textContent = 'Fonte: ' + (sp.source || 'n/d') + ' (bid/ask) · ' + (sp.convention || '') + (sp.last_update ? ' · aggiornato ' + fmt.ago(sp.last_update) : '');
      loadHist();
    };
    update(null); loadHist();
    return { el, update };
  };
})();
