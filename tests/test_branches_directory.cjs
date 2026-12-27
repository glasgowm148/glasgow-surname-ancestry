const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const test = require('node:test');
const vm = require('node:vm');

test('a family shown in multiple regions counts once and both links stay visible', () => {
  const rows = ['shared', 'shared', 'separate', null].map((id, n) => ({
    textContent: n === 2 ? 'Another household' : 'Ayrshire families',
    dataset: {groupId: id},
    matches: selector => selector === '.bd-priority-item' && id === null,
  }));
  const elements = {'bd-find': {}, 'bd-count': {}, 'bd-q': {addEventListener(name, fn) { this[name] = fn; }}};
  const document = {
    getElementById: id => elements[id],
    querySelectorAll: selector => selector.startsWith('.bd-card,') ? rows : [],
  };
  const location = new URL('https://example.test/branches/?q=ayrshire');
  const history = {replaceState() {}};
  const script = fs.readFileSync(path.join(__dirname, '../tools/branches_directory.js'), 'utf8');
  vm.runInNewContext(script, {window: {}, document, history, location, URL, URLSearchParams});
  assert.equal(elements['bd-count'].textContent, '1 study or family matches');
  assert.deepEqual(rows.map(row => row.hidden), [false, false, true, false]);
  elements['bd-q'].value = 'a';
  elements['bd-q'].input();
  assert.equal(elements['bd-count'].textContent, '2 studies and families match');
  elements['bd-q'].value = '';
  elements['bd-q'].input();
  assert.equal(elements['bd-count'].textContent, '');
});
