const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
let headers = [];
let writes = [];
const sheet = {
  getMaxColumns: () => 32,
  getLastRow: () => 10,
  getRange: (row, column, count, width) => ({
    getValues: () => [headers.slice()],
    setValue: value => { writes.push({column, value}); headers[column - 1] = value; },
    setValues: () => { throw new Error('Existing headers must not be overwritten'); },
  }),
};
const context = vm.createContext({SpreadsheetApp: {getActiveSpreadsheet: () => ({getSheets: () => [sheet]})}});
vm.runInContext(fs.readFileSync('apps-script/Code.gs', 'utf8'), context);
const expected = Array.from(vm.runInContext('HEADERS', context));
for (const mode of ['old', 'new', 'mixed']) {
  headers = expected.slice();
  if (mode !== 'new') headers[3] = 'RH';
  if (mode !== 'new') headers[4] = 'Suhu';
  if (mode === 'old') headers[5] = 'Tekanan (kPa)';
  writes = [];
  const before = headers.slice();
  assert.equal(context.getSheet_(), sheet);
  assert.deepEqual(headers, before);
  assert.deepEqual(writes, []);
}
headers = expected.slice();
headers[4] = 'unrelated';
assert.throws(() => context.getSheet_(), /Struktur header/);
console.log('Header lama dan baru diterima tanpa menimpa data; header salah ditolak.');
