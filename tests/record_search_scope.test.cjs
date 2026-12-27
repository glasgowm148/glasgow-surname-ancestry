const {test} = require('node:test');
const assert = require('node:assert/strict');
const {recordMatchesScope} = require('../tools/record_search.js');
const canonical = id => id.toLowerCase();

test('ordinary searches exclude map leads while explicit map selections retain them', async () => {
  const vm = require('node:vm');
  const fs = require('node:fs');
  const worker = fs.readFileSync(require.resolve('../tools/site_sources/performance/search-worker.js'), 'utf8');
  const self = {postMessage(message) { this.last = message; }};
  const records = [
    {id: 'a', p: 'test-1', person: 'Anne', category: 'Baptisms', y: 1760},
    {id: 'b', p: 'test-2', person: 'John', category: 'Profile lead', y: 1720, map_only: true},
  ];
  vm.runInNewContext(worker, {self, GlasgowDataVersions: {}, norm: value => String(value || '').toLowerCase(),
                              fetchIndex: async () => records});
  async function search(filter) {
    await self.onmessage({data: {type: 'records', ...filter}});
    assert.equal(self.last.error, undefined);
    return self.last.result;
  }
  const results = await search({});
  assert.deepEqual(Array.from(results.items, row => row.id), ['a']);
  assert.deepEqual(Array.from(results.categories), ['Baptisms']);
  assert.equal((await search({q: 'John'})).count, 0);
  assert.deepEqual(Array.from((await search({recordIds: ['b']})).items, row => row.id), ['b']);
  assert.equal((await search({recordIds: ['b'], from: 1800})).count, 0);
});

test('shared baptism records appear for each explicitly associated person', () => {
  const records = [
    {catalogue_id:'glasgow-3103', profile_ids:'Glasgow-3103 | Glasgow-2682 | Duffe-18 | Glasgow-4114'},
    {catalogue_id:'glasgow-3368', profile_ids:'Glasgow-3368 | Glasgow-2682 | Duffe-18 | Glasgow-4114'}
  ];
  for(const record of records){
    assert.equal(recordMatchesScope(record,new Set(['duffe-18']),canonical),true);
    assert.equal(recordMatchesScope(record,new Set([record.catalogue_id]),canonical),true);
    assert.equal(recordMatchesScope(record,new Set(['glasgow-9999']),canonical),false);
    assert.equal(recordMatchesScope(record,new Set(),canonical),false);
    assert.equal(recordMatchesScope(record,null,canonical),true);
  }
});

test('scope respects canonical aliases and does not infer associations from prose', () => {
  const record = {catalogue_id:'glasgow-1', profile_ids:' Glasgow-2 ', note:'Duffe-18'};
  const resolve = id => id.toLowerCase()==='glasgow-2'?'glasgow-3':canonical(id);
  assert.equal(recordMatchesScope(record,new Set(['glasgow-3']),resolve),true);
  assert.equal(recordMatchesScope(record,new Set(['duffe-18']),resolve),false);
  assert.equal(recordMatchesScope({catalogue_id:'glasgow-1'},new Set(['glasgow-1']),canonical),true);
  assert.equal(recordMatchesScope({profile_ids:'Glasgow-1'},new Set(['glasgow-1']),canonical),true);
});
