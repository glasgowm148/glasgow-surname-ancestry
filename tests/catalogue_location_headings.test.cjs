const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const {test} = require('node:test');

const source = fs.readFileSync(path.join(__dirname, '../tools/catalogue_search.js'), 'utf8');
const rules = source.slice(source.indexOf('  const scottishGroupingAreas'), source.indexOf('  const locationHeadings'));
const normalize = new Function(rules + 'return catalogueLocationHeading;')();
function heading(country, area, locality) {
  const group = normalize({country, area, locality});
  return [group.country, group.area, group.locality];
}

test('equivalent localities agree across spelling, jurisdiction and punctuation variants', () => {
  for (const [country, area, expected, variants] of [
    ['Scotland', 'Ayrshire', 'Irvine', [['Area not specified', 'Irvine, Scotland'], ['Ayrshire', 'Irvine — Ayrshire'], ['Ayrshire', 'Irvine,Ayrshire,Scotland']]],
    ['Ireland', 'County Dublin', 'Dublin', [['County not specified', 'Dublin,Ireland'], ['County Dublin', 'Dublin, County Dublin, Ireland']]],
    ['United States', 'Arkansas', 'Rector, Clay', [['AR', 'Rector, Clay Co., AR'], ['Arkansas', 'Rector, Clay, Arkansas, USA']]],
    ['New Zealand', 'Manawatū-Whanganui', 'Turakina', [['Rangitikei', 'Turakina, Rangitikei, New Zealand'], ['Turakina', 'Turakina, New Zealand']]],
  ]) {
    for (const [rawArea, label] of variants) assert.deepEqual(heading(country, rawArea, label), [country, area, expected]);
  }
});

test('homonyms, geographic scope and qualified references retain separate headings', () => {
  for (const [left, right] of [
    [['United States', 'Illinois', 'Springfield, Sangamon, Illinois, USA'], ['United States', 'Massachusetts', 'Springfield, Hampden, Massachusetts, United States']],
    [['United States', 'New York', 'New York, USA'], ['United States', 'New York', 'New York, New York, United States']],
    [['Scotland', 'Ayrshire', 'Stevenston'], ['Scotland', 'Ayrshire', 'Stevenston parish, Ayrshire']],
    [['Ireland', 'County Antrim', 'Portglenone'], ['Ireland', 'County Antrim', 'Portglenone — regional family-tradition reference']],
  ]) assert.notDeepEqual(heading(...left), heading(...right));
});
