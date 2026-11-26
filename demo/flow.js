/* Pannello Flusso: disponibilità dati, volume profile, CVD (stima), COT (osservato). */
(function () {
  const $ = id => document.getElementById(id);
  const hdr = () => (window.DC ? DC.hdr() : {});
  const KIND = { observed: ['Osservato', 'o'], estimate: ['Stima', 'e'], interpretation: ['Interpretazione', 'i'] };
  const ST = { available: 'Disponibile', estimated: 'Stimato', unavailable: 'Non disponibile' };
  const el = (t, txt, cls) => { const e = document.createElement(t); if (txt !== undefined) e.textContent = txt; if (cls) e.className = cls; return e; };
  const fmt = n => n == null ? '—' : Number(n).toLocaleString('it-IT');
  const sgn = n => n == null ? '—' : (n > 0 ? '+' : '') + Number(n).toLocaleString('it-IT');
  async function get(path) { try { const r = await fetch('/api' + path, { headers: hdr() }); return r.ok ? await r.json() : null; } catch (e) { return null; } }

  function renderOverview(o) {
    if (!o) { $('fl-warn').textContent = 'Dati di flusso non disponibili.'; return; }
    $('fl-warn').textContent = o.disclaimer;
    const w = $('fl-win'); w.replaceChildren();
    const f = o.flow;
    if (f && f.status === 'ok') {
      const b = Math.round(f.buy_pct_window), s = 100 - b, bar = el('div', '', 'bar');
      const g = el('span', 'BUY ' + b + '%'); g.style.cssText = 'background:#2ecc71;width:' + b + '%';
      const r = el('span', 'SELL ' + s + '%'); r.style.cssText = 'background:#e74c3c;width:' + s + '%';
      bar.append(g, r);
      const t = el('div', 'Ultime ' + f.window + ' barre · ' + o.timeframe + ' · pressione ' + (o.has_volume ? 'pesata per volume tick ' : 'dalla sola posizione delle chiusure (nessun volume) '));
      t.append(el('span', 'STIMA', 'q e')); w.append(t, bar);
    } else w.textContent = 'Analisi di flusso non ancora disponibile per ' + o.timeframe + ' (dati insufficienti).';
    const B = $('fl-av'); B.replaceChildren();
    for (const a of o.availability) {
      const tr = el('tr'), k = KIND[a.kind] || ['?', ''];
      const nt = el('td', a.note); if (a.requires && a.status === 'unavailable') nt.append(el('div', 'Servirebbe: ' + a.requires, ''));
      tr.append(el('td', a.name), el('td', ST[a.status], 'st-' + a.status), (() => { const d = el('td'); d.append(el('span', k[0], 'q ' + k[1])); return d; })(), nt);
      B.append(tr);
    }
    drawCvd(o);
  }

  function setup(c) {
    const dpr = window.devicePixelRatio || 1, W = c.clientWidth, H = c.clientHeight;
    c.width = W * dpr; c.height = H * dpr; const x = c.getContext('2d'); x.setTransform(dpr, 0, 0, dpr, 0, 0); x.clearRect(0, 0, W, H);
    return [x, W, H, getComputedStyle(document.body).color];
  }
  function drawCvd(o) {
    const [x, W, H, fg] = setup($('fl-cvd')); const pts = o.cvd.filter(p => p.v != null);
    $('fl-cvdnote').textContent = pts.length ? 'Cumulato dal primo punto della finestra · stima volume × posizione della chiusura nel range (non è delta reale).' : 'Non disponibile: il provider non fornisce volume.';
    if (pts.length < 2) { x.fillStyle = fg; x.font = '12px system-ui'; x.fillText('CVD non disponibile senza volume', 8, 20); return; }
    const mn = Math.min(...pts.map(p => p.v)), mx = Math.max(...pts.map(p => p.v)), r = (mx - mn) || 1;
    x.strokeStyle = '#d4af37'; x.lineWidth = 1.8; x.beginPath();
    pts.forEach((p, i) => { const px = i / (pts.length - 1) * (W - 6) + 3, py = H - 6 - (p.v - mn) / r * (H - 12); i ? x.lineTo(px, py) : x.moveTo(px, py); }); x.stroke();
    if (mn < 0 && mx > 0) { const y0 = H - 6 - (0 - mn) / r * (H - 12); x.strokeStyle = fg; x.globalAlpha = .3; x.setLineDash([3, 3]); x.beginPath(); x.moveTo(0, y0); x.lineTo(W, y0); x.stroke(); x.setLineDash([]); x.globalAlpha = 1; }
  }

  function renderProfile(p) {
    const [x, W, H, fg] = setup($('fl-prof'));
    if (!p || !p.available) { $('fl-pbasis').textContent = 'non disponibile'; $('fl-pnote').textContent = p ? p.reason : ''; x.fillStyle = fg; x.font = '12px system-ui'; x.fillText('Nessun dato M1 nelle ultime ore', 8, 20); return; }
    $('fl-pbasis').textContent = p.basis === 'tick_volume_estimate' ? 'volume tick (stima)' : 'tempo a prezzo (nessun volume)';
    $('fl-pnote').textContent = 'POC ' + p.poc.price.toFixed(2) + ' · VAL ' + p.val.toFixed(2) + ' · VAH ' + p.vah.toFixed(2) + ' · HVN ' + p.hvn.length + ' · LVN ' + p.lvn.length + ' · distribuzione uniforme dentro ogni barra (stima). Non è volume COMEX.';
    const n = p.bins.length, mt = 6, ml = 4, mr = 92, ph = H - 2 * mt, bh = ph / n, mv = Math.max(...p.bins.map(b => b.value)) || 1;
    const Y = price => mt + (p.high - price) / (p.high - p.low) * ph;
    x.fillStyle = 'rgba(212,175,55,.10)'; x.fillRect(ml, Y(p.vah), W - ml - mr, Y(p.val) - Y(p.vah));
    p.bins.forEach((b, i) => { const y = mt + (n - 1 - i) * bh, w = b.value / mv * (W - ml - mr);
      x.fillStyle = (b.price >= p.val && b.price <= p.vah) ? 'rgba(52,152,219,.65)' : 'rgba(140,148,165,.45)'; x.fillRect(ml, y + 0.5, w, Math.max(1, bh - 1)); });
    const line = (price, col, dash, txt) => { const y = Y(price); x.strokeStyle = col; x.lineWidth = 1.5; x.setLineDash(dash); x.beginPath(); x.moveTo(ml, y); x.lineTo(W - mr, y); x.stroke(); x.setLineDash([]); x.fillStyle = col; x.font = '10px system-ui'; x.fillText(txt + ' ' + price.toFixed(2), W - mr + 3, y + 3); };
    line(p.poc.price, '#d4af37', [], 'POC'); line(p.vah, '#3498db', [4, 3], 'VAH'); line(p.val, '#3498db', [4, 3], 'VAL');
    p.hvn.forEach(h => { x.fillStyle = '#2ecc71'; x.fillRect(W - mr - 6, Y(h.price) - 3, 6, 6); });
    p.lvn.forEach(h => { x.fillStyle = '#e74c3c'; x.fillRect(W - mr - 6, Y(h.price) - 3, 6, 6); });
    x.fillStyle = fg; x.font = '10px system-ui'; x.fillText('■ HVN', W - mr + 3, 12); x.fillStyle = '#e74c3c'; x.fillText('■ LVN', W - mr + 3, 24);
    x.fillStyle = '#2ecc71'; x.fillText('■', W - mr + 3, 12); 
  }

  function renderCot(c) {
    const B = $('fl-cot'); B.replaceChildren();
    if (!c || !c.available) { $('fl-cotnote').textContent = (c && c.reason) || 'COT non ancora scaricato.'; $('fl-oi').textContent = ''; return; }
    $('fl-cotnote').textContent = 'Report del ' + c.report_date + ' (fotografia di martedì, pubblicata il venerdì). Futures COMEX, non spot/CFD. Categorie CFTC = aggregati di operatori, non singole banche. Il percentile è un\'interpretazione di DAVICASH.';
    const NAMES = { managed_money: 'Managed Money (fondi)', swap_dealers: 'Swap Dealers (banche/dealer)', producer_merchant: 'Producer/Merchant', other_reportables: 'Altri riportanti', non_reportable: 'Non riportanti (piccoli)' };
    for (const [k, v] of Object.entries(c.categories)) {
      const tr = el('tr'); tr.append(el('td', NAMES[k] || k), el('td', fmt(v.long)), el('td', fmt(v.short)), el('td', sgn(v.net), v.net >= 0 ? 'st-available' : 'st-unavailable'),
        el('td', sgn(v.change_net)), el('td', v.net_pct_oi == null ? '—' : v.net_pct_oi.toFixed(1) + '%'),
        el('td', Math.round(v.percentile_52w) + (v.extreme ? ' · estremo ' + (v.extreme === 'long' ? 'long' : 'short') : ''), v.extreme ? 'st-estimated' : ''));
      B.append(tr);
    }
    $('fl-oi').textContent = 'Open Interest (osservato, settimanale): ' + fmt(c.open_interest) + ' contratti · variazione ' + sgn(c.change_open_interest) + (c.change_open_interest_pct == null ? '' : ' (' + c.change_open_interest_pct.toFixed(2) + '%)');
  }

  async function load(tf) {
    if (!$('fl-av')) return;
    const [o, p] = await Promise.all([get('/flow/overview?timeframe=' + tf + '&bars=150'), get('/flow/profile?hours=24')]);
    renderOverview(o); renderProfile(p);
  }
  async function loadCot() { if (!$('fl-cot')) return; renderCot(await get('/flow/cot?weeks=52')); }
  window.FlowPanel = { load };
  window.FlowPanel.loadCot = loadCot;
})();
