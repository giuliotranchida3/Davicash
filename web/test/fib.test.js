const test = require('node:test'), assert = require('node:assert/strict');
const F = require('../fib.js');
const near = (a, b, e = 1e-9) => assert.ok(Math.abs(a - b) <= e, `${a} != ${b}`);

test('livelli richiesti e nell\'ordine giusto', () => {
  assert.deepEqual(F.LEVELS.map(l => l.r), [0, 0.236, 0.382, 0.5, 0.618, 0.786, 1, 1.272, 1.618]);
  assert.equal(new Set(F.LEVELS.map(l => l.c)).size >= 8, true); // ogni livello ha un colore identificativo
});
test('prezzi: 0 = secondo punto, 1 = primo punto (rialzista: da minimo a massimo)', () => {
  const a = { t: 1, p: 2000 }, b = { t: 2, p: 2100 };
  const L = Object.fromEntries(F.levels(a, b).map(l => [l.r, l.price]));
  near(L[0], 2100); near(L[1], 2000); near(L[0.5], 2050); near(L[0.618], 2100 - 61.8); near(L[0.236], 2100 - 23.6);
  near(L[0.382], 2100 - 38.2); near(L[0.786], 2100 - 78.6);
  near(L[1.272], 2100 - 127.2); near(L[1.618], 2100 - 161.8); // estensioni oltre il primo punto
});
test('ribassista (da massimo a minimo): specchio', () => {
  const a = { t: 1, p: 2100 }, b = { t: 2, p: 2000 };
  const L = Object.fromEntries(F.levels(a, b).map(l => [l.r, l.price]));
  near(L[0], 2000); near(L[1], 2100); near(L[0.618], 2000 + 61.8); near(L[1.618], 2000 + 161.8);
});
test('percentuali leggibili', () => {
  assert.deepEqual(F.levels({ t: 1, p: 1 }, { t: 2, p: 2 }).map(l => l.pct), ['0.0%', '23.6%', '38.2%', '50.0%', '61.8%', '78.6%', '100.0%', '127.2%', '161.8%']);
});
test('stessi punti: tutti i livelli coincidono (nessuna divisione)', () => {
  const L = F.levels({ t: 1, p: 5 }, { t: 2, p: 5 }); assert.ok(L.every(l => l.price === 5));
});
test('sanitize: scarta dati corrotti, duplicati, non numerici e oltre il massimo', () => {
  const ok = { id: 1, a: { t: 1, p: 2 }, b: { t: 3, p: 4 } };
  assert.deepEqual(F.sanitize([ok]), [ok]);
  assert.deepEqual(F.sanitize(JSON.stringify([ok])), [ok]);
  assert.deepEqual(F.sanitize('non json'), []); assert.deepEqual(F.sanitize(null), []); assert.deepEqual(F.sanitize({}), []);
  assert.deepEqual(F.sanitize([ok, ok]), [ok]);
  assert.deepEqual(F.sanitize([{ id: 2, a: { t: 'x', p: 2 }, b: { t: 3, p: 4 } }, { id: 3, a: { t: 1, p: NaN }, b: { t: 3, p: 4 } }, { id: 'z', a: { t: 1, p: 1 }, b: { t: 2, p: 2 } }, null, 5]), []);
  const many = Array.from({ length: 50 }, (_, i) => ({ id: i, a: { t: 1, p: 1 }, b: { t: 2, p: 2 } }));
  assert.equal(F.sanitize(many).length, F.MAX_TOOLS);
});
test('sanitize non conserva campi estranei', () => {
  const r = F.sanitize([{ id: 1, a: { t: 1, p: 2, x: 9 }, b: { t: 3, p: 4 }, evil: '<img onerror=1>' }]);
  assert.deepEqual(Object.keys(r[0]).sort(), ['a', 'b', 'id']); assert.deepEqual(Object.keys(r[0].a).sort(), ['p', 't']);
});
