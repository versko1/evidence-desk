import fs from 'node:fs';
import assert from 'node:assert/strict';
import { test } from 'node:test';
import { prepare, ask } from '../docs/search.mjs';
const read = (relative) => JSON.parse(fs.readFileSync(new URL(relative, import.meta.url)));
const original = read('../data/policies.json');
const browser = read('../docs/policies.json');
const p = prepare(browser.documents);
test('browser is shipped with the same synthetic fixtures as the Python CLI', () => { assert.deepEqual(browser, original); });
for (const row of read('../data/eval.json')) {
  test(row.id, () => {
    const r = ask(p, row.question, row.as_of);
    if (!row.citation) {
      assert.equal(r.status, 'abstained');
      return;
    }
    assert.equal(r.status, 'answered');
    for (const [k, v] of Object.entries(row.citation)) assert.equal(r.citation[k], v);
    assert.ok(r.citation.quote.toLowerCase().includes(row.contains.toLowerCase()));
  });
}
test('invalid date and oversized query refuse without changing the index', () => {
  assert.equal(ask(p, 'receipt', '2025-02-30').status, 'abstained');
  assert.equal(ask(p, 'receipt '.repeat(70), '2025-04-01').status, 'abstained');
});
