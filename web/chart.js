/* Grafico SMC su canvas (nessuna dipendenza esterna). Dati: /api/analysis/smc/chart. */
(function () {
  const C = {
    fvgBull: '46,204,113', fvgBear: '231,76,60', obBull: '52,152,219', obBear: '230,126,34',
    bos: '#f1c40f', choch: '#9b59b6', eqh: '#e84393', eql: '#00cec9', sweep: '#00bcd4', bad: '#ff5252',
    up: '#2ecc71', dn: '#e74c3c', grey: '140,148,165',
  };
  const LEGEND = [
    ['FVG rialzista', 'box', C.fvgBull], ['FVG ribassista', 'box', C.fvgBear],
    ['Order Block rialzista', 'box', C.obBull], ['Order Block ribassista', 'box', C.obBear],
    ['BOS (confermato)', 'line', C.bos], ['BOS non confermato', 'dot', C.bos],
    ['CHoCH', 'dash', C.choch], ['CHoCH non conf.', 'dot', C.choch],
    ['Equal Highs', 'dot', C.eqh], ['Equal Lows', 'dot', C.eql],
    ['Sweep di liquidità ▲/▼', 'tri', C.sweep], ['Rottura falsa ✗', 'x', C.bad],
    ['Bolla verde: pressione compratrice (stima)', 'bub', '46,204,113'], ['Bolla rossa: pressione venditrice (stima)', 'bub', '231,76,60'],
    ['ACC?/DIST? (interpretazione)', 'box', '140,148,165'], ['EMA 21', 'line', '#d4af37'], ['Supporto/Resistenza', 'dot', '#8c94a5'],
    ['Entry', 'line', '#3b82f6'], ['Stop Loss', 'dash', '#ef4444'], ['Take Profit 1-3', 'dash', '#22c55e'],
  ];
  let cv, ctx, data = null, tf = 'M15', hdr = {}, legendEl, placed = [];
  const layers = { sess: false, htf: true, fvg: true, ob: true, struct: true, liq: true, flow: true, ema: true, sr: true, trade: true, unconf: false, closed: false };
  let until = null, timer = null;
  let htf = null, htfAt = 0; // livelli di liquidità HTF dal Radar (PDH/PDL/PWH/PWL/Midnight Open)
  const HTF_COL = { PDH: '#fbbf24', PDL: '#fbbf24', PWH: '#fb7185', PWL: '#fb7185' };
  let sess = null; // sessioni di mercato (indicatore LIVE CHRONO), calcolate dal backend sulle candele reali
  const TFMS = { M1: 60e3, M5: 300e3, M15: 900e3, H1: 3600e3, H4: 14400e3 };
  const SESS_RGB = { tokyo: '59,130,246', london: '212,175,55', newyork: '34,197,94' };
  const OPEN_COL = { midnight: '#c084fc', daily: '#38bdf8', weekly: '#fb923c' };
  const OPEN_NAME = { midnight: 'Midnight Open', daily: 'Apertura giornaliera', weekly: 'Apertura settimanale' };
  let bubbles = [];
  // etichetta solo se non si sovrappone a una già disegnata
  function label(txt, x, y, col, font) {
    ctx.font = font || '10px system-ui'; const w = ctx.measureText(txt).width, r = [x - 1, y - 7, x + w + 1, y + 7];
    for (const q of placed) if (r[0] < q[2] && r[2] > q[0] && r[1] < q[3] && r[3] > q[1]) return false;
    placed.push(r); ctx.fillStyle = col; ctx.fillText(txt, x, y); return true;
  }

  function idxOf(iso, cs) {
    const t = Date.parse(iso);
    if (!cs.length || t <= Date.parse(cs[0].t)) return 0;
    let lo = 0, hi = cs.length - 1;
    while (lo < hi) { const m = (lo + hi + 1) >> 1; if (Date.parse(cs[m].t) <= t) lo = m; else hi = m - 1; }
    return lo;
  }
  function rgba(rgb, a) { return 'rgba(' + rgb + ',' + a + ')'; }

  /** Disegna sessioni, Killzone, overlap, aperture. Tutto da dati reali del backend: senza dati non disegna nulla. */
  function drawSessions(cs, X, Y, ml, mt, pw, ph, cw, mn, mx) {
    const tms = TFMS[tf]; if (!tms || !sess) return;
    const t0 = Date.parse(cs[0].t);
    const fx = iso => { const t = Date.parse(iso); if (t <= t0) return ml; const i = idxOf(iso, cs); const f = Math.max(0, Math.min(1, (t - Date.parse(cs[i].t)) / tms)); return ml + (i + f) * cw; };
    const right = ml + pw, bottom = mt + ph, ROW = { tokyo: 0, london: 1, newyork: 2 };
    ctx.save(); ctx.textBaseline = 'middle';
    // overlap Londra/New York
    for (const o of sess.overlaps || []) {
      const x0 = fx(o.start), x1 = fx(o.end); if (x1 <= ml || x0 >= right || x1 - x0 < 2) continue;
      ctx.fillStyle = 'rgba(255,255,255,.05)'; ctx.fillRect(x0, mt, x1 - x0, ph);
      ctx.strokeStyle = 'rgba(255,255,255,.35)'; ctx.setLineDash([2, 3]); ctx.strokeRect(x0, bottom - 40, x1 - x0, 12); ctx.setLineDash([]);
      if (x1 - x0 > 70) { ctx.fillStyle = 'rgba(255,255,255,.8)'; ctx.font = '9px system-ui'; ctx.fillText('OVERLAP LON/NY ' + Math.round(o.minutes / 60 * 10) / 10 + 'h', x0 + 3, bottom - 34); }
    }
    // sessioni: fascia, linee verticali, massimo/minimo/range. Le etichette hanno più varianti: si usa la più lunga che ENTRA nella fascia.
    const SHORT = { tokyo: 'TOKYO', london: 'LONDRA', newyork: 'NEW YORK' };
    const fit = (variants, maxW) => variants.find(v => ctx.measureText(v).width <= maxW) || null;
    for (const s of sess.sessions || []) {
      const x0 = fx(s.start), x1 = fx(s.end); if (x1 <= ml || x0 >= right || x1 - x0 < 1) continue;
      const col = SESS_RGB[s.key] || '150,150,150', row = ROW[s.key] || 0;
      const vx0 = Math.max(x0, ml), vx1 = Math.min(x1, right);
      ctx.fillStyle = rgba(col, 0.07); ctx.fillRect(x0, mt, x1 - x0, ph);
      ctx.strokeStyle = rgba(col, 0.55); ctx.lineWidth = 1; ctx.setLineDash([]);
      ctx.beginPath(); ctx.moveTo(x0, mt); ctx.lineTo(x0, bottom); ctx.stroke();
      ctx.beginPath(); ctx.moveTo(x1, mt); ctx.lineTo(x1, bottom); ctx.setLineDash([3, 3]); ctx.stroke(); ctx.setLineDash([]);
      ctx.font = '9px system-ui';
      const tz0 = s.start_local.replace(/ [A-Z]+$/, ''), nm = SHORT[s.key] || s.name;
      const head = fit([
        nm + ' ' + s.weekday + ' ' + tz0 + '–' + s.end_local + (s.status === 'active' ? ' · IN CORSO' : '') + (s.range != null ? ' · range ' + s.range.toFixed(2) : ''),
        nm + ' ' + s.weekday + ' ' + tz0 + '–' + s.end_local, nm + ' ' + s.weekday, nm, nm.slice(0, 3)], vx1 - vx0 - 6);
      if (head) { const hx = vx0 + 3, hy = mt + 8 + row * 11, hw = ctx.measureText(head).width; ctx.fillStyle = 'rgba(10,10,11,.72)'; ctx.fillRect(hx - 2, hy - 6, hw + 4, 12); ctx.fillStyle = rgba(col, 0.95); ctx.fillText(head, hx, hy); placed.push([hx - 1, hy - 7, hx + hw + 1, hy + 7]); }
      if (s.high != null && s.low != null) {
        ctx.strokeStyle = rgba(col, 0.8); ctx.setLineDash([4, 3]);
        for (const [v, lab] of [[s.high, 'H '], [s.low, 'L ']]) {
          if (v < mn || v > mx) continue;
          const y = Y(v); ctx.beginPath(); ctx.moveTo(vx0, y); ctx.lineTo(vx1, y); ctx.stroke();
          if (vx1 - vx0 > 70) { ctx.fillStyle = rgba(col, 0.95); const t = lab + v.toFixed(2); ctx.fillText(t, vx1 - ctx.measureText(t).width - 3, y + (lab === 'H ' ? -6 : 7)); }
        }
        ctx.setLineDash([]);
      }
    }
    // Killzone: striscia in basso; etichetta breve solo se entra
    for (const k of sess.killzones || []) {
      const x0 = fx(k.start), x1 = fx(k.end); if (x1 <= ml || x0 >= right || x1 - x0 < 2) continue;
      const col = SESS_RGB[k.key] || '150,150,150', vx0 = Math.max(x0, ml), vx1 = Math.min(x1, right);
      ctx.fillStyle = rgba(col, 0.28); ctx.fillRect(x0, bottom - 14, x1 - x0, 14);
      ctx.strokeStyle = rgba(col, 0.9); ctx.strokeRect(x0, bottom - 14, x1 - x0, 14);
      ctx.font = '9px system-ui'; const nm = SHORT[k.key] || '';
      const t = fit(['KZ ' + nm + ' ' + k.start_local.replace(/ [A-Z]+$/, '') + '–' + k.end_local, 'KZ ' + nm, 'KZ'], vx1 - vx0 - 4);
      if (t) { ctx.fillStyle = '#fff'; ctx.fillText(t, vx0 + 3, bottom - 7); }
    }
    // apertura dei mercati: sigla breve e orario locale (nomi completi nella tabella sotto il grafico)
    const MKT = { tokyo: 'TSE', london: 'LSE', newyork: 'NYSE' };
    for (const m of sess.market_opens || []) {
      const x = fx(m.ts); if (x <= ml || x >= right) continue;
      ctx.font = '9px system-ui'; ctx.fillStyle = rgba(SESS_RGB[m.key] || '200,200,200', 1);
      ctx.fillText('▼', x - 3, bottom - 52);
      label((MKT[m.key] || '') + ' ' + m.local.replace(/ [A-Z]+$/, ''), x + 5, bottom - 52, rgba(SESS_RGB[m.key] || '200,200,200', 1), '9px system-ui');
    }
    // aperture: midnight, giornaliera, settimanale (solo se il prezzo è nella scala del grafico); etichette senza collisioni
    const ONAME = { midnight: 'Midnight Open', daily: 'Open giorn.', weekly: 'Open sett.' };
    for (const kind of ['midnight', 'daily', 'weekly']) {
      for (const o of (sess.opens && sess.opens[kind]) || []) {
        if (o.price == null || o.price < mn || o.price > mx || fx(o.ts) >= right) continue;
        const x0 = Math.max(ml, fx(o.ts)), y = Y(o.price);
        ctx.strokeStyle = OPEN_COL[kind]; ctx.setLineDash([1, 3]); ctx.lineWidth = 1.2;
        ctx.beginPath(); ctx.moveTo(x0, y); ctx.lineTo(right, y); ctx.stroke(); ctx.setLineDash([]);
        const t = ONAME[kind] + ' ' + o.price.toFixed(2) + (o.reached === true ? ' ✓' : '');
        for (const dy of [-6, 7, -18, 19]) if (label(t, x0 + 3, y + dy, OPEN_COL[kind], '9px system-ui')) break;
      }
    }
    ctx.restore();
  }

  /** Livelli HTF: solo vista live (non storica); dati del Radar calcolati dal motore sulle candele reali. */
  async function loadHtf(force) {
    if (!layers.htf || until) { htf = null; return; }
    if (!force && htf && Date.now() - htfAt < 60000) return;
    try {
      const r = await fetch('/api/radar', { headers: hdr }), j = r.ok ? await r.json() : null;
      const c = j && j.modules && j.modules.C && j.modules.C.levels;
      htf = c && c.available ? { levels: c.levels, midnight: c.midnight_open, evaluated: j.view && j.view.evaluated_at } : null; htfAt = Date.now();
    } catch (e) { htf = null; }
  }
  function drawHtf(mn, mx, Y, ml, pw) {
    if (!htf) return;
    const right = ml + pw; ctx.save(); ctx.textBaseline = 'middle';
    const items = [...htf.levels.map(x => ({ key: x.key, price: x.price, consumed: x.consumed, col: HTF_COL[x.key] || '#fbbf24' }))];
    if (htf.midnight && !layers.sess) items.push({ key: 'Midnight Open', price: htf.midnight.price, consumed: false, col: OPEN_COL.midnight });
    for (const it of items) {
      if (it.price < mn || it.price > mx) continue;
      const y = Y(it.price); ctx.strokeStyle = it.col; ctx.globalAlpha = it.consumed ? 0.45 : 0.95; ctx.lineWidth = 1.3; ctx.setLineDash(it.consumed ? [2, 5] : [8, 3]);
      ctx.beginPath(); ctx.moveTo(ml, y); ctx.lineTo(right, y); ctx.stroke(); ctx.setLineDash([]);
      const t = it.key + ' ' + it.price.toFixed(2) + (it.consumed ? ' · consumata' : ''); ctx.globalAlpha = 1;
      for (const dy of [-6, 7, -18, 19]) if (label(t, ml + pw - ctx.measureText(t).width - 4, y + dy, it.col, '9px system-ui')) break;
    }
    ctx.restore();
  }

  async function loadSessions() {
    if (!layers.sess || !data || !data.candles || !data.candles.length || !TFMS[tf]) { sess = null; return; }
    const cs = data.candles, a = cs[0].t, b = new Date(Date.parse(cs[cs.length - 1].t) + TFMS[tf]).toISOString();
    try {
      const r = await fetch('/api/analysis/sessions?t_from=' + encodeURIComponent(a) + '&t_to=' + encodeURIComponent(b) + (until ? '&at=' + encodeURIComponent(until) : ''), { headers: hdr });
      sess = r.ok ? await r.json() : null;
    } catch (e) { sess = null; }
    if (window.SessionPanel) window.SessionPanel.sync();
  }

  function render() {
    if (!cv) return;
    const dpr = window.devicePixelRatio || 1, W = cv.clientWidth, H = cv.clientHeight;
    cv.width = W * dpr; cv.height = H * dpr; ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, W, H); placed = [];
    const fg = getComputedStyle(document.body).color;
    if (!data || !data.candles.length) {
      view = null;
      ctx.fillStyle = fg; ctx.font = '13px system-ui'; ctx.fillText('Nessun dato per ' + tf, 12, 24); return;
    }
    const cs = data.candles, n = cs.length, ml = 4, mr = 56, mt = 8, mb = 18;
    const pw = W - ml - mr, ph = H - mt - mb, cw = pw / n;
    let mn = Math.min(...cs.map(c => c.l)), mx = Math.max(...cs.map(c => c.h));
    if (layers.trade && data.signals) for (const sg of data.signals) for (const v of [sg.sl, sg.tp3, sg.entry]) { mn = Math.min(mn, v); mx = Math.max(mx, v); }
    for (const f of fibs) for (const q of [f.a, f.b]) { mn = Math.min(mn, q.p); mx = Math.max(mx, q.p); } // gli ancoraggi restano sempre visibili
    const pad = (mx - mn) * 0.06 || 1; mn -= pad; mx += pad;
    if (lock) { mn = lock.mn; mx = lock.mx; } // durante il disegno/trascinamento la scala non si muove sotto il dito
    const X = i => ml + (i + 0.5) * cw, Y = p => mt + (mx - p) / (mx - mn) * ph;
    view = { ml, mt, pw, ph, cw, n, mn, mx, cs, tms: TMS_ALL[tf] || 900e3 };
    ctx.save(); ctx.beginPath(); ctx.rect(ml, mt, pw, ph); ctx.clip();
    ctx.font = '10px system-ui'; ctx.textBaseline = 'middle';
    if (layers.sess) drawSessions(cs, X, Y, ml, mt, pw, ph, cw, mn, mx);
    if (layers.htf) drawHtf(mn, mx, Y, ml, pw);

    // ---- zone (FVG / OB) ----
    for (const z of data.zones) {
      if (z.kind !== 'fvg' && z.kind !== 'ob') continue;
      if (!layers[z.kind]) continue;
      if (!layers.closed && (z.state === 'invalidated' || (z.kind === 'fvg' && z.state === 'mitigated'))) continue;
      const i0 = idxOf(z.anchor_ts, cs), i1 = z.closed_ts ? idxOf(z.closed_ts, cs) : n - 1;
      const x0 = X(i0) - cw / 2, x1 = X(i1) + cw / 2, yT = Y(z.top), yB = Y(z.bottom);
      const rgb = z.kind === 'fvg' ? (z.direction === 'bull' ? C.fvgBull : C.fvgBear) : (z.direction === 'bull' ? C.obBull : C.obBear);
      let fillA = 0.28, line = 0.9, dash = [];
      if (z.kind === 'fvg') {
        if (z.state === 'partial') {
          fillA = 0.12; const sz = z.top - z.bottom, f = z.fill_pct || 0;
          const uT = z.direction === 'bull' ? z.top - f * sz : z.top, uB = z.direction === 'bull' ? z.bottom : z.bottom + f * sz;
          ctx.fillStyle = rgba(rgb, 0.34); ctx.fillRect(x0, Y(uT), x1 - x0, Y(uB) - Y(uT));
        } else if (z.state === 'mitigated') { fillA = 0.05; line = 0.45; dash = [3, 3]; }
      } else if (z.state === 'mitigated') { fillA = 0.2; dash = [5, 3]; }
      else if (z.state === 'invalidated') { fillA = 0.08; line = 0.5; dash = [2, 3]; }
      const col = z.state === 'invalidated' ? C.grey : rgb;
      ctx.fillStyle = rgba(col, fillA); ctx.fillRect(x0, yT, x1 - x0, yB - yT);
      ctx.strokeStyle = rgba(col, line); ctx.lineWidth = z.kind === 'ob' ? 1.6 : 1; ctx.setLineDash(dash);
      ctx.strokeRect(x0, yT, x1 - x0, yB - yT); ctx.setLineDash([]);
      label((z.kind === 'fvg' ? 'FVG' : 'OB') + (z.direction === 'bull' ? '▲' : '▼') + (z.state === 'partial' ? ' ' + Math.round((z.fill_pct || 0) * 100) + '%' : ''), x0 + 3, yT + 7, rgba(col, 0.95));
    }
    // ---- equal highs / lows ----
    for (const z of data.zones) {
      if (z.kind !== 'eqh' && z.kind !== 'eql') continue;
      if (!layers.liq || (z.state === 'swept' && !layers.closed)) continue;
      const i0 = idxOf(z.anchor_ts, cs), i1 = z.closed_ts ? idxOf(z.closed_ts, cs) : n - 1, y = Y(z.top);
      const col = z.kind === 'eqh' ? C.eqh : C.eql;
      ctx.strokeStyle = col; ctx.lineWidth = 1.4; ctx.setLineDash([2, 3]);
      ctx.beginPath(); ctx.moveTo(X(i0), y); ctx.lineTo(X(i1), y); ctx.stroke(); ctx.setLineDash([]);
      label(z.kind === 'eqh' ? 'EQH' : 'EQL', X(i0) + 2, y + (z.kind === 'eqh' ? -7 : 7), col);
    }
    // ---- supporti / resistenze ----
    if (layers.sr && data.levels) {
      for (const [arr, nm] of [[data.levels.resistance, 'R'], [data.levels.support, 'S']]) for (const l of (arr || [])) {
        const y = Y(l.price), i0 = idxOf(l.ts, cs);
        ctx.strokeStyle = 'rgba(140,148,165,.75)'; ctx.lineWidth = 1; ctx.setLineDash([2, 4]); ctx.beginPath(); ctx.moveTo(X(i0), y); ctx.lineTo(X(n - 1) + cw, y); ctx.stroke(); ctx.setLineDash([]);
        label(nm + ' ' + l.price.toFixed(2), X(n - 1) - 60, y + (nm === 'R' ? -6 : 8), 'rgba(170,176,188,.95)');
      }
    }
    // ---- candele ----
    for (let i = 0; i < n; i++) {
      const c = cs[i], up = c.c >= c.o, col = up ? C.up : C.dn, x = X(i);
      ctx.strokeStyle = col; ctx.fillStyle = col; ctx.lineWidth = 1;
      ctx.beginPath(); ctx.moveTo(x, Y(c.h)); ctx.lineTo(x, Y(c.l)); ctx.stroke();
      const top = Y(Math.max(c.o, c.c)), bh = Math.max(1, Math.abs(Y(c.o) - Y(c.c)));
      ctx.fillRect(x - cw * 0.35, top, cw * 0.7, bh);
    }
    // ---- EMA 21 ----
    if (layers.ema && data.ema21) {
      ctx.strokeStyle = '#d4af37'; ctx.lineWidth = 1.6; ctx.beginPath(); let started = false;
      data.ema21.forEach((v, i) => { if (v == null) return; const y = Y(v); if (!started) { ctx.moveTo(X(i), y); started = true; } else ctx.lineTo(X(i), y); }); ctx.stroke();
    }
    // ---- livelli del segnale attivo: entry / SL / TP ----
    if (layers.trade && data.signals) for (const sg of data.signals) {
      const lines = [['ENTRY ' + sg.direction, sg.entry, '#3b82f6', []], ['SL', sg.sl, '#ef4444', [6, 3]], ['TP1', sg.tp1, '#22c55e', [6, 3]], ['TP2', sg.tp2, '#22c55e', [6, 3]], ['TP3', sg.tp3, '#22c55e', [6, 3]]];
      for (const [nm, v, col, dash] of lines) { const y = Y(v); ctx.strokeStyle = col; ctx.lineWidth = nm.startsWith('ENTRY') ? 1.8 : 1.3; ctx.setLineDash(dash); ctx.beginPath(); ctx.moveTo(ml, y); ctx.lineTo(W - mr, y); ctx.stroke(); ctx.setLineDash([]);
        label(nm + ' ' + v.toFixed(2), ml + 4, y - 7, col, 'bold 10px system-ui'); }
    }
    // ---- flusso: zone ACC/DIST e bolle di pressione (stime/interpretazioni) ----
    bubbles = [];
    if (layers.flow) {
      for (const e of data.events) {
        const d = e.details || {}, i = idxOf(e.ts, cs);
        if ((e.kind === 'accumulation_candidate' || e.kind === 'distribution_candidate') && d.zone_top !== undefined) {
          const i0 = Math.max(0, i - (d.window || 20) + 1), x0 = X(i0) - cw / 2, x1 = X(i) + cw / 2, yT = Y(d.zone_top), yB = Y(d.zone_bottom);
          const acc = e.kind === 'accumulation_candidate';
          ctx.fillStyle = rgba(C.grey, 0.12); ctx.fillRect(x0, yT, x1 - x0, yB - yT);
          ctx.strokeStyle = rgba(acc ? C.fvgBull : C.fvgBear, 0.8); ctx.lineWidth = 1; ctx.setLineDash([6, 3]); ctx.strokeRect(x0, yT, x1 - x0, yB - yT); ctx.setLineDash([]);
          label(acc ? 'ACC?' : 'DIST?', x0 + 3, yB - 7, rgba(acc ? C.fvgBull : C.fvgBear, 0.95), 'bold 10px system-ui');
          bubbles.push({ x: x0 + 12, y: yB - 7, r: 12, e, zone: true });
        }
        if (e.kind !== 'buy_pressure' && e.kind !== 'sell_pressure') continue;
        const buy = e.kind === 'buy_pressure', r = Math.min(20, 4 + 5 * Math.sqrt(Math.min(Math.max(d.size_ratio || 1, 0.5), 9)));
        const x = X(i), y = Y(e.price), rgb = buy ? C.fvgBull : C.fvgBear;
        ctx.beginPath(); ctx.arc(x, y, r, 0, 6.2832); ctx.fillStyle = rgba(rgb, 0.38); ctx.fill();
        ctx.lineWidth = 1.5; ctx.strokeStyle = 'rgb(' + rgb + ')'; ctx.stroke();
        bubbles.push({ x, y, r, e });
      }
    }
    // ---- BOS / CHoCH / sweep / falsi ----
    for (const e of data.events) {
      const isSweep = /^sweep/.test(e.kind);
      if (isSweep ? !layers.liq : !layers.struct) continue;
      if (/unconfirmed/.test(e.kind) && !layers.unconf) continue;
      const d = e.details || {}, i = idxOf(e.ts, cs), m = e.kind.match(/^(false_)?(bos|choch)(_unconfirmed|_confirmed)?_(bull|bear)$/);
      if (m && d.level !== undefined && d.level_ts && !m[1] && m[3] !== '_confirmed') {
        const unconf = m[3] === '_unconfirmed', col = m[2] === 'bos' ? C.bos : C.choch, y = Y(d.level), i0 = idxOf(d.level_ts, cs);
        ctx.strokeStyle = col; ctx.lineWidth = unconf ? 1 : 1.8; ctx.setLineDash(unconf ? [1, 3] : m[2] === 'choch' ? [6, 3] : []);
        ctx.beginPath(); ctx.moveTo(X(i0), y); ctx.lineTo(X(i), y); ctx.stroke(); ctx.setLineDash([]);
        label((m[2] === 'bos' ? 'BOS' : 'CHoCH') + (unconf ? '?' : '') + (m[4] === 'bull' ? '▲' : '▼'), (X(i0) + X(i)) / 2 - 12, y + (m[4] === 'bull' ? -7 : 8), col, 'bold 10px system-ui');
      } else if (m && m[3] === '_confirmed') {
        label('CHoCH✓', X(i) - 14, Y(e.price) + (m[4] === 'bull' ? 14 : -14), C.choch);
      } else if (m && m[1]) {
        ctx.fillStyle = C.bad; ctx.font = 'bold 12px system-ui'; ctx.fillText('✗', X(i) - 4, Y(e.price));
        label('false ' + m[2].toUpperCase(), X(i) + 6, Y(e.price) + (m[4] === 'bull' ? 10 : -10), C.bad);
      } else if (e.kind === 'sweep_high' || e.kind === 'sweep_low') {
        const hi = e.kind === 'sweep_high', ex = d.extreme, x = X(i), y = Y(ex) + (hi ? -7 : 7), y0 = Y(d.level);
        ctx.strokeStyle = C.sweep; ctx.lineWidth = 1; ctx.setLineDash([4, 2]);
        const p0 = d.pools && d.pools.length ? idxOf(d.pools[0].ts, cs) : Math.max(0, i - 8);
        ctx.beginPath(); ctx.moveTo(X(p0), y0); ctx.lineTo(x, y0); ctx.stroke(); ctx.setLineDash([]);
        ctx.fillStyle = C.sweep; ctx.beginPath();
        if (hi) { ctx.moveTo(x, y - 5); ctx.lineTo(x - 5, y + 3); ctx.lineTo(x + 5, y + 3); }
        else { ctx.moveTo(x, y + 5); ctx.lineTo(x - 5, y - 3); ctx.lineTo(x + 5, y - 3); }
        ctx.fill(); label('SWEEP', x + 7, y, C.sweep);
      } else if (e.kind === 'sweep_reclaim_high' || e.kind === 'sweep_reclaim_low') {
        label('↩', X(i) - 3, Y(e.price) + (e.kind.endsWith('high') ? -10 : 10), C.sweep);
      }
    }
    drawFibs(); // strumento Fibonacci: sopra a tutto, indipendente dagli indicatori automatici
    ctx.restore();
    // ---- assi ----
    ctx.fillStyle = fg; ctx.font = '10px system-ui'; ctx.textBaseline = 'middle'; ctx.textAlign = 'left';
    for (let k = 0; k <= 4; k++) { const p = mn + (mx - mn) * k / 4; ctx.fillText(p.toFixed(2), W - mr + 4, Y(p)); }
    ctx.textBaseline = 'alphabetic';
    const f = s => new Date(s).toLocaleString([], { month: 'numeric', day: 'numeric', hour: '2-digit', minute: '2-digit' });
    ctx.fillText(f(cs[0].t), ml, H - 4); ctx.textAlign = 'right'; ctx.fillText(f(cs[n - 1].t), W - mr, H - 4); ctx.textAlign = 'left';
  }

  function tip(b, el) {
    const d = b.e.details || {}, tag = (t, cls) => { const s = document.createElement('span'); s.className = 'q ' + cls; s.textContent = t; return s; };
    el.replaceChildren();
    const line = (...parts) => { const r = document.createElement('div'); for (const p of parts) r.append(typeof p === 'string' ? document.createTextNode(p) : p); el.append(r); return r; };
    const dt = new Date(b.e.ts).toLocaleString();
    if (b.zone) {
      const acc = b.e.kind === 'accumulation_candidate';
      line(tag(acc ? 'Possibile accumulazione' : 'Possibile distribuzione', 'i'));
      line(tf + ' · ' + dt + ' · finestra ' + d.window + ' barre');
      line('Area ' + Number(d.zone_bottom).toFixed(2) + ' – ' + Number(d.zone_top).toFixed(2));
      line('Flusso netto stimato ' + (d.flow_ratio * 100).toFixed(0) + '% ', tag('STIMA', 'e'));
      line('Regola: consolidamento + flusso netto stimato oltre ±15%. ', tag('INTERPRETAZIONE', 'i'));
    } else {
      const buy = b.e.kind === 'buy_pressure';
      line(tag(buy ? 'Pressione compratrice' : 'Pressione venditrice', 'i'));
      line(tf + ' · ' + dt);
      line('Prezzo O ' + Number(d.open).toFixed(2) + ' H ' + Number(d.high).toFixed(2) + ' L ' + Number(d.low).toFixed(2) + ' C ' + Number(b.e.price).toFixed(2), ' ', tag('OSSERVATO', 'o'));
      line('BUY ' + d.buy_pct.toFixed(0) + '% / SELL ' + d.sell_pct.toFixed(0) + '% ', tag('STIMA', 'e'), ' (posizione della chiusura nel range)');
      if (d.size_basis === 'tick_volume') line('Volume tick ' + Math.round(d.volume) + ' (×' + d.size_ratio.toFixed(1) + ' la mediana) ', tag('OSSERVATO', 'o'));
      else line('Intensità: range ' + d.size_ratio.toFixed(1) + ' ATR ', tag('OSSERVATO', 'o'), ' (nessun volume disponibile dal provider)');
      line(d.delta_estimate == null ? 'Delta: non disponibile senza volume' : 'Delta stimato ' + Math.round(d.delta_estimate) + ' ', d.delta_estimate == null ? '' : tag('STIMA', 'e'));
      line('Classificazione di pressione ', tag('INTERPRETAZIONE', 'i'));
    }
    const n = line('Non indica ordini di singole banche o fondi. Volume tick spot/CFD ≠ volume COMEX.'); n.className = 'qn';
  }
  function hit(ev) {
    const t = document.getElementById('tip'); if (!t) return;
    if (fibMode !== 'idle' || fibDrag || fibSel != null) { t.style.display = 'none'; return; }
    const r = cv.getBoundingClientRect(), px = (ev.touches ? ev.touches[0].clientX : ev.clientX) - r.left, py = (ev.touches ? ev.touches[0].clientY : ev.clientY) - r.top;
    let best = null, bd = 1e9;
    for (const b of bubbles) { const dd = Math.hypot(b.x - px, b.y - py); if (dd <= b.r + 5 && dd < bd) { best = b; bd = dd; } }
    if (!best) { t.style.display = 'none'; return; }
    tip(best, t); t.style.display = 'block';
    const w = t.offsetWidth, left = Math.min(Math.max(4, px + 12), cv.clientWidth - w - 4);
    t.style.left = left + 'px'; t.style.top = Math.max(4, py - t.offsetHeight - 10) + 'px';
  }

  // ===================== FIBONACCI RETRACEMENT: strumento di disegno interattivo =====================
  // Dati: ancoraggi (tempo, prezzo) salvati nel browser; matematica in fib.js. NON influenza gli indicatori automatici.
  const TMS_ALL = { M1: 60e3, M5: 300e3, M15: 900e3, H1: 3600e3, H4: 14400e3, D1: 86400e3 };
  const FIB_KEY = 'dc_fibs';
  let fibs = [], fibSel = null, fibMode = 'idle', fibDrag = null, fibCb = null, view = null, lock = null, fibSeq = 1;
  const clamp = (v, lo, hi) => Math.max(lo, Math.min(hi, v));
  function fibLoad() { try { fibs = DCFib.sanitize(localStorage.getItem(FIB_KEY)); } catch (e) { fibs = []; } fibSeq = fibs.reduce((m, f) => Math.max(m, f.id), 0) + 1; }
  function fibSave() { try { localStorage.setItem(FIB_KEY, JSON.stringify(fibs)); } catch (e) { /* storage non disponibile: gli strumenti restano per questa visita */ } }
  function fibEmit() { fibSave(); if (cv) cv.style.touchAction = (fibMode !== 'idle' || fibSel != null) ? 'none' : ''; if (fibCb) fibCb({ count: fibs.length, selected: fibSel, mode: fibMode }); }
  function idxT(t, cs) {
    if (!cs.length || t <= Date.parse(cs[0].t)) return 0;
    let lo = 0, hi = cs.length - 1;
    while (lo < hi) { const m = (lo + hi + 1) >> 1; if (Date.parse(cs[m].t) <= t) lo = m; else hi = m - 1; }
    return lo;
  }
  /** pixel -> (tempo, prezzo), vincolato all'area del grafico */
  function px2pt(x, y) {
    const v = view, pos = clamp((x - v.ml) / v.cw, 0, v.n - 1e-9), i = Math.floor(pos);
    return { t: Date.parse(v.cs[i].t) + (pos - i) * v.tms, p: v.mx - clamp(y - v.mt, 0, v.ph) / v.ph * (v.mx - v.mn) };
  }
  const yOf = p => view.mt + (view.mx - p) / (view.mx - view.mn) * view.ph;
  function pt2px(q) {
    const v = view, t0 = Date.parse(v.cs[0].t); let x = v.ml;
    if (q.t >= t0) { const i = idxT(q.t, v.cs); x = v.ml + (i + clamp((q.t - Date.parse(v.cs[i].t)) / v.tms, 0, 1)) * v.cw; }
    return { x, y: yOf(q.p), out: q.t < t0 || q.t > Date.parse(v.cs[v.n - 1].t) + v.tms };
  }
  function drawFibs() {
    if (!view || !fibs.length) return;
    const { ml, mt, pw, ph } = view;
    for (const f of fibs) {
      const A = pt2px(f.a), B = pt2px(f.b), sel = f.id === fibSel, L = DCFib.levels(f.a, f.b);
      const x0 = Math.min(A.x, B.x), x1 = Math.max(Math.max(A.x, B.x), x0 + 60);
      ctx.save(); ctx.textBaseline = 'middle';
      for (let k = 0; k < 6; k++) { // fasce tra i livelli 0 -> 1
        const ya = yOf(L[k].price), yb = yOf(L[k + 1].price);
        ctx.globalAlpha = sel ? 0.1 : 0.06; ctx.fillStyle = L[k + 1].color; ctx.fillRect(x0, Math.min(ya, yb), x1 - x0, Math.abs(yb - ya));
      }
      ctx.globalAlpha = 1; ctx.font = '10px system-ui';
      for (const l of L) {
        const y = yOf(l.price); if (y < mt - 2 || y > mt + ph + 2) continue;
        ctx.strokeStyle = l.color; ctx.lineWidth = sel ? 1.7 : 1.1; ctx.setLineDash(l.r === 0 || l.r === 1 ? [] : [6, 3]);
        ctx.beginPath(); ctx.moveTo(x0, y); ctx.lineTo(x1, y); ctx.stroke(); ctx.setLineDash([]);
        const txt = (x1 - x0 > 150 ? l.r + ' · ' + l.pct + ' · ' : l.pct + ' ') + l.price.toFixed(2), tw = ctx.measureText(txt).width;
        ctx.fillStyle = 'rgba(10,10,11,.75)'; ctx.fillRect(x0 + 2, y - 14, tw + 6, 12); ctx.fillStyle = l.color; ctx.fillText(txt, x0 + 5, y - 8);
      }
      ctx.strokeStyle = '#d4af37'; ctx.lineWidth = 1; ctx.setLineDash([4, 3]); ctx.beginPath(); ctx.moveTo(A.x, A.y); ctx.lineTo(B.x, B.y); ctx.stroke(); ctx.setLineDash([]);
      for (const [P, lab] of [[A, '1'], [B, '0']]) { // ancoraggi: cerchi pieni se selezionato, puntini altrimenti; vuoti se fuori dalla finestra visibile
        ctx.beginPath(); ctx.arc(P.x, P.y, sel ? 6 : 3, 0, 7); ctx.fillStyle = P.out ? 'rgba(10,10,11,.9)' : (sel ? '#fff' : '#d4af37'); ctx.fill(); ctx.strokeStyle = '#d4af37'; ctx.lineWidth = 1.5; ctx.stroke();
        if (sel) { ctx.fillStyle = '#d4af37'; ctx.font = '9px system-ui'; ctx.fillText(lab, P.x + 8, P.y - 8); }
      }
      ctx.restore();
    }
  }
  function fibHit(x, y) {
    if (!view) return null;
    for (let k = fibs.length - 1; k >= 0; k--) {
      const f = fibs[k], A = pt2px(f.a), B = pt2px(f.b), R = 16;
      if (Math.hypot(x - A.x, y - A.y) <= R) return { f, kind: 'a' };
      if (Math.hypot(x - B.x, y - B.y) <= R) return { f, kind: 'b' };
      const x0 = Math.min(A.x, B.x) - 6, x1 = Math.max(Math.max(A.x, B.x), Math.min(A.x, B.x) + 60) + 6;
      if (x < x0 || x > x1) continue;
      const ys = DCFib.levels(f.a, f.b).map(l => yOf(l.price));
      if (y >= Math.min(ys[0], ys[6]) - 6 && y <= Math.max(ys[0], ys[6]) + 6) return { f, kind: 'move' };
      if (ys.slice(7).some(v => Math.abs(y - v) <= 8)) return { f, kind: 'move' };
    }
    return null;
  }
  const evXY = ev => { const r = cv.getBoundingClientRect(); return { x: ev.clientX - r.left, y: ev.clientY - r.top }; };
  const curFib = () => fibs.find(f => f.id === fibSel) || null;
  function fibEnd(discard) {
    const f = curFib();
    if (f && fibMode === 'draw2') {
      const A = pt2px(f.a), B = pt2px(f.b);
      if (discard || Math.hypot(A.x - B.x, A.y - B.y) < 4) { fibs = fibs.filter(x => x.id !== f.id); fibSel = null; }
    }
    fibMode = 'idle'; fibDrag = null; lock = null; fibEmit(); render();
  }
  function fibDown(ev) {
    if (!view || (ev.button !== undefined && ev.button > 0)) return;
    const { x, y } = evXY(ev);
    if (fibMode === 'draw1') {
      const A = px2pt(x, y), f = { id: fibSeq++, a: A, b: { ...A } };
      fibs.push(f); fibSel = f.id; fibMode = 'draw2'; lock = { mn: view.mn, mx: view.mx };
      fibDrag = { kind: 'draw', sx: x, sy: y, moved: false };
      try { cv.setPointerCapture(ev.pointerId); } catch (e) { /* non supportato */ }
      fibEmit(); render(); ev.preventDefault(); return;
    }
    if (fibMode === 'draw2') { const f = curFib(); if (f) f.b = px2pt(x, y); fibEnd(false); ev.preventDefault(); return; }
    const h = fibHit(x, y);
    if (!h) { if (fibSel != null) { fibSel = null; fibEmit(); render(); } return; }
    fibSel = h.f.id; lock = { mn: view.mn, mx: view.mx };
    const A = pt2px(h.f.a), B = pt2px(h.f.b);
    fibDrag = { kind: h.kind, sx: x, sy: y, ax: A.x, ay: A.y, bx: B.x, by: B.y };
    try { cv.setPointerCapture(ev.pointerId); } catch (e) { /* non supportato */ }
    fibEmit(); render(); ev.preventDefault();
  }
  function fibMove(ev) {
    if (!view) return;
    const { x, y } = evXY(ev), f = curFib();
    if (fibMode === 'draw2' && f) { f.b = px2pt(x, y); if (fibDrag && Math.hypot(x - fibDrag.sx, y - fibDrag.sy) > 8) fibDrag.moved = true; render(); return; }
    if (fibDrag && f) {
      const d = fibDrag;
      if (d.kind === 'a') f.a = px2pt(x, y);
      else if (d.kind === 'b') f.b = px2pt(x, y);
      else if (d.kind === 'move') {
        const v = view, dx = clamp(x - d.sx, v.ml - Math.min(d.ax, d.bx), v.ml + v.pw - Math.max(d.ax, d.bx)), dy = clamp(y - d.sy, v.mt - Math.min(d.ay, d.by), v.mt + v.ph - Math.max(d.ay, d.by));
        f.a = px2pt(d.ax + dx, d.ay + dy); f.b = px2pt(d.bx + dx, d.by + dy);
      }
      render(); ev.preventDefault(); return;
    }
    cv.style.cursor = fibMode !== 'idle' ? 'crosshair' : fibHit(x, y) ? 'move' : '';
  }
  function fibUp() {
    if (fibDrag && fibDrag.kind === 'draw') { const moved = fibDrag.moved; fibDrag = null; if (moved) fibEnd(false); return; } // trascinando: disegno finito; con un tocco: si attende il 2° punto
    if (fibDrag) { fibDrag = null; lock = null; fibEmit(); render(); }
  }
  function fibKey(ev) {
    if (!cv || !document.getElementById('chart') || document.getElementById('chart') !== cv) return;
    const tg = (ev.target && ev.target.tagName) || ''; if (/INPUT|SELECT|TEXTAREA/.test(tg)) return;
    if (ev.key === 'Escape') { if (fibMode !== 'idle') fibEnd(true); else if (fibSel != null) { fibSel = null; fibEmit(); render(); } }
    else if ((ev.key === 'Delete' || ev.key === 'Backspace') && fibSel != null && fibMode === 'idle') { fibRemove(fibSel); ev.preventDefault(); }
  }
  function fibRemove(id) { fibs = fibs.filter(f => f.id !== id); if (fibSel === id) fibSel = null; fibMode = 'idle'; fibDrag = null; lock = null; fibEmit(); render(); }
  const fibApi = {
    /** Pulsante «Fib»: senza selezione avvia il disegno; in disegno lo annulla; con uno strumento selezionato lo deseleziona. */
    toggle() {
      if (fibMode !== 'idle') { fibEnd(true); return; }
      if (fibSel != null) { fibSel = null; fibEmit(); render(); return; }
      if (fibs.length >= DCFib.MAX_TOOLS) return;
      fibMode = 'draw1'; fibEmit();
    },
    removeSelected() { if (fibSel != null) fibRemove(fibSel); },
    clear() { fibs = []; fibSel = null; fibMode = 'idle'; fibDrag = null; lock = null; fibEmit(); render(); },
    onChange(cb) { fibCb = cb; fibEmit(); },
    list: () => fibs.map(f => ({ id: f.id, a: { ...f.a }, b: { ...f.b }, levels: DCFib.levels(f.a, f.b) })),
    selected: () => fibSel, mode: () => fibMode, count: () => fibs.length,
    /** Posizione in pixel (CSS, relativa al canvas) dei due ancoraggi: serve ai test per trascinare il punto giusto. */
    px(id) { const f = fibs.find(x => x.id === id); return view && f ? { a: pt2px(f.a), b: pt2px(f.b) } : null; },
    view: () => view && { ml: view.ml, mt: view.mt, pw: view.pw, ph: view.ph, mn: view.mn, mx: view.mx, n: view.n, cw: view.cw },
  };

  const LEGEND_HTF = [['PDH/PDL (giorno prec.)', 'dash', '#fbbf24'], ['PWH/PWL (settimana prec.)', 'dash', '#fb7185'], ['Livello consumato', 'dot', '#9aa0aa']];
  const LEGEND_SESS = [
    ['Tokyo', 'box', '59,130,246'], ['Londra', 'box', '212,175,55'], ['New York', 'box', '34,197,94'],
    ['Killzone (striscia in basso)', 'box', '150,150,150'], ['Overlap Londra/New York', 'dash', '#ffffff'],
    ['H/L sessione', 'dash', '#d4af37'], ['Midnight Open', 'dot', OPEN_COL.midnight], ['Apertura giornaliera', 'dot', OPEN_COL.daily], ['Apertura settimanale', 'dot', OPEN_COL.weekly],
  ];
  function buildLegend() {
    legendEl.replaceChildren();
    for (const [label, kind, col] of [...LEGEND, ...(layers.sess ? LEGEND_SESS : []), ...(layers.htf ? LEGEND_HTF : [])]) {
      const s = document.createElement('span'); s.className = 'lg';
      const sw = document.createElement('i'); sw.className = 'sw ' + kind;
      const rgb = /^\d/.test(col);
      if (kind === 'box') { sw.style.background = 'rgba(' + col + ',.35)'; sw.style.border = '1px solid rgb(' + col + ')'; }
      else if (kind === 'bub') { sw.style.background = 'rgba(' + col + ',.55)'; sw.style.border = '1px solid rgb(' + col + ')'; sw.style.borderRadius = '50%'; sw.style.width = '11px'; sw.style.height = '11px'; }
      else if (kind === 'tri') { sw.textContent = '▲'; sw.style.color = col; }
      else if (kind === 'x') { sw.textContent = '✗'; sw.style.color = col; }
      else { sw.style.borderTop = '2px ' + (kind === 'line' ? 'solid' : kind === 'dash' ? 'dashed' : 'dotted') + ' ' + col; }
      s.append(sw, label); legendEl.append(s);
    }
  }

  async function load(newTf) {
    if (newTf) tf = newTf;
    document.querySelectorAll('#tfbtn button').forEach(b => b.classList.toggle('on', b.dataset.tf === tf));
    try {
      const r = await fetch('/api/analysis/smc/chart?timeframe=' + tf + '&limit=150' + (until ? '&until=' + encodeURIComponent(until) : ''), { headers: hdr });
      data = r.ok ? await r.json() : null;
    } catch (e) { data = null; }
    if (layers.sess) await loadSessions();
    if (layers.htf) await loadHtf();
    render();
    if (window.FlowPanel) window.FlowPanel.load(tf);
  }

  window.SMCChart = {
    init(canvas, legend, headers, opts) {
      fibLoad(); fibSel = null; fibMode = 'idle'; fibDrag = null; lock = null; cv = canvas; ctx = cv.getContext('2d'); legendEl = legend; hdr = headers || {}; layers.sess = !!(opts && opts.sessions); buildLegend(); until = (opts && opts.until) || null; if (opts && opts.tf) tf = opts.tf;
      document.querySelectorAll('#tfbtn button').forEach(b => b.onclick = () => load(b.dataset.tf));
      document.querySelectorAll('#layers input').forEach(i => { i.checked = layers[i.dataset.l]; i.onchange = () => { layers[i.dataset.l] = i.checked; if (i.dataset.l === 'htf') { buildLegend(); if (i.checked) loadHtf(true).then(render); } render(); }; });
      cv.addEventListener('pointerdown', fibDown); cv.addEventListener('pointermove', fibMove); cv.addEventListener('pointerup', fibUp); cv.addEventListener('pointercancel', fibUp);
      if (!window.__fibKeys) { window.__fibKeys = true; document.addEventListener('keydown', fibKey); }
      cv.addEventListener('mousemove', hit); cv.addEventListener('click', hit); cv.addEventListener('touchstart', hit, { passive: true });
      cv.addEventListener('mouseleave', () => { const t = document.getElementById('tip'); if (t) t.style.display = 'none'; });
      window.removeEventListener('resize', render); window.addEventListener('resize', render);
      if (timer) clearInterval(timer);
      load(); if (!until) timer = setInterval(load, 30000);
    },
    load, current: () => tf, render,
    /** Attiva/disattiva l'indicatore sessioni SUBITO (nessun ricaricamento): ridisegna e poi completa con i dati. */
    setSessions(on) {
      layers.sess = !!on; buildLegend(); render();
      if (!on) { sess = null; return Promise.resolve(); }
      return loadSessions().then(render);
    },
    fib: fibApi,
    sessionsOn: () => layers.sess, sessionsData: () => sess, supportsSessions: () => !!TFMS[tf],
  };
})();
