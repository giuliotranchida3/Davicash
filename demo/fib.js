/* Fibonacci Retracement: matematica pura e persistenza (nessun disegno). Usato da chart.js; testabile con `node --test web/test`.
   Convenzione (come i grafici professionali): livello 0 = SECONDO punto, livello 1 = PRIMO punto;
   prezzo(r) = P2 − (P2 − P1) × r. I livelli 1.272 e 1.618 sono estensioni oltre il primo punto. */
(function (root) {
  const LEVELS = [
    { r: 0, c: '#9aa0aa' }, { r: 0.236, c: '#ef4444' }, { r: 0.382, c: '#f59e0b' }, { r: 0.5, c: '#22c55e' }, { r: 0.618, c: '#14b8a6' },
    { r: 0.786, c: '#3b82f6' }, { r: 1, c: '#9aa0aa' }, { r: 1.272, c: '#a855f7' }, { r: 1.618, c: '#ec4899' },
  ];
  const MAX_TOOLS = 20;
  const price = (a, b, r) => b.p - (b.p - a.p) * r;
  const pct = r => (r * 100).toFixed(1) + '%';
  const levels = (a, b) => LEVELS.map(l => ({ r: l.r, pct: pct(l.r), price: price(a, b, l.r), color: l.c }));
  const okPt = x => x && Number.isFinite(x.t) && Number.isFinite(x.p);
  /** Valida i dati letti dal browser (possono essere vecchi, corrotti o manomessi): scarta ciò che non è valido. */
  function sanitize(raw) {
    let list = raw;
    if (typeof raw === 'string') { try { list = JSON.parse(raw); } catch (e) { return []; } }
    if (!Array.isArray(list)) return [];
    const out = [], seen = new Set();
    for (const f of list) {
      if (!f || !okPt(f.a) || !okPt(f.b) || !Number.isFinite(f.id) || seen.has(f.id)) continue;
      seen.add(f.id); out.push({ id: f.id, a: { t: f.a.t, p: f.a.p }, b: { t: f.b.t, p: f.b.p } });
      if (out.length >= MAX_TOOLS) break;
    }
    return out;
  }
  const api = { LEVELS, MAX_TOOLS, price, pct, levels, sanitize };
  root.DCFib = api;
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
})(typeof window !== 'undefined' ? window : globalThis);
