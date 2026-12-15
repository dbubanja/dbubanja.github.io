// Regression controls for BOTH applications. No 2027 official rate is asserted.
// The 0.00% 2027 fixture below is SYNTHETIC ONLY, exists in memory and is never written.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import vm from 'node:vm';
import { calculate as calculateClassic } from '../js/engine.js';
import { calculate as calculateStudio } from '../studio/js/engine.js';
import { validateRatesFile as validateClassic } from '../js/rates.js';
import { validateRatesFile as validateStudio } from '../studio/js/rates.js';

const classicJSON = fs.readFileSync(new URL('../rates.json', import.meta.url), 'utf8');
const studioJSON = fs.readFileSync(new URL('../studio/rates.json', import.meta.url), 'utf8');
const historic = JSON.parse(classicJSON).rates.filter(r => r.датум_до <= '2026-12-31');
const lastHistoric = historic.at(-1);
const engines = [['Затезна камата ЦГ', calculateClassic], ['Камата Студио', calculateStudio]];
const principal = [{ id: 'a', label: 'Граница периода', amount: '1000.00', start: '2026-12-30' }];
const run = (engine, rates, until) => engine({
  calcDate: until, settings: { rateMode: 'official' }, principals: principal,
  officialRates: rates, payments: [], costs: [],
});
const synthetic2027 = {
  датум_од: '2027-01-01', датум_до: '2027-06-30', стопа: '0.00',
  статус: 'непотврђено', основ: 'ИСКЉУЧИВО СИНТЕТИЧКИ ТЕСТ — НЕ ПРЕДСТАВЉА СТОПУ ЦБЦГ',
};

test('Both published rate tables are byte-for-byte identical and valid', () => {
  assert.equal(classicJSON, studioJSON);
  const json = JSON.parse(classicJSON);
  assert.equal(validateClassic(json).ok, true);
  assert.equal(validateStudio(json).ok, true);
  assert.ok(historic.length >= 34);
  assert.equal(lastHistoric.датум_до, '2026-12-31');
  assert.equal(lastHistoric.датум_од, '2026-07-01');
  assert.equal(lastHistoric.статус, 'потврђено');
  assert.equal(lastHistoric.стопа, '10.40');  // Past verified record, not a rate for 2027.
});

for (const [name, calculate] of engines) {
  test(`${name}: 31.12.2026 works with the last confirmed period`, () => {
    const r = run(calculate, historic, '2026-12-31');
    assert.equal(r.ok, true, JSON.stringify(r.errors));
    assert.equal(r.working, false);
    const rows = r.rows.filter(x => x.type === 'interest');
    assert.equal(rows.length, 1);
    assert.equal(rows[0].days, 1);
    assert.equal(rows[0].rateStr, '10.40');
  });
  test(`${name}: 01.01.2027+ is BLOCKED when no decision has been added`, () => {
    const r = run(calculate, historic, '2027-01-02');
    assert.equal(r.ok, false);
    assert.ok(r.errors.some(x => x.code === 'missingRates'));
    assert.equal(r.missing.at(-1).fromIso, '2027-01-01');
    assert.equal(r.missing.at(-1).toIso, '2027-01-02');
    assert.deepEqual(r.rows, []);  // No incomplete calculation is presented as final.
  });
  test(`${name}: a SYNTHETIC unconfirmed 2027 period is flagged WORKING`, () => {
    const r = run(calculate, [...historic, synthetic2027], '2027-01-02');
    assert.equal(r.ok, true, JSON.stringify(r.errors));
    assert.equal(r.working, true);
    assert.ok(r.rows.some(x => x.type === 'interest' &&
      x.from === '2027-01-01' && x.rateStatus === 'непотврђено' && x.rateStr === '0.00'));
  });
  test(`${name}: 01.07.2027+ stays BLOCKED without the SECOND semiannual rate`, () => {
    const r = run(calculate, [...historic, synthetic2027], '2027-07-02');
    assert.equal(r.ok, false);
    assert.equal(r.missing.at(-1).fromIso, '2027-07-01');
    assert.equal(r.missing.at(-1).toIso, '2027-07-02');
  });
  test(`${name}: overlapping rate periods are rejected`, () => {
    const overlapping = { ...synthetic2027, датум_од: '2026-12-31' };
    const r = run(calculate, [...historic, overlapping], '2027-01-02');
    assert.equal(r.ok, false);
    assert.ok(r.errors.some(x => x.code === 'rateOverlap'));
  });
}

test('Both service workers bypass stale cache when checking rates', () => {
  for (const [path, scope] of [
    ['sw.js', 'https://example.test/'],
    ['studio/sw.js', 'https://example.test/studio/'],
  ]) {
    const sw = fs.readFileSync(new URL('../' + path, import.meta.url), 'utf8');
    assert.match(sw, /['"]rates\.json['"]/);
    const handlers = {};
    const context = {
      URL, location: { origin: 'https://example.test' },
      self: { registration: { scope }, addEventListener: (event, fn) => { handlers[event] = fn; } },
    };
    vm.runInNewContext(sw, context);
    let intercepted = false;
    handlers.fetch({
      request: { method: 'GET', url: scope + 'rates.json?check=12345' },
      respondWith: () => { intercepted = true; },
    });
    assert.equal(intercepted, false, `${path} must bypass ?check= requests`);
  }
});
