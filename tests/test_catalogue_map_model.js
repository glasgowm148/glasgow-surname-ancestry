/* Execute the production catalogue map model against a bounded fixture. */
const assert = require('assert');
const fs = require('fs');
const path = require('path');

const source = fs.readFileSync(path.join(__dirname, '..', 'tools', 'catalogue_search.js'), 'utf8');
const start = source.indexOf('  async function catalogueMapModel(');
const end = source.indexOf('  function catalogueMapMarkup(', start);
assert(start >= 0 && end > start, 'catalogueMapModel boundaries must remain discoverable');
const catalogueMapModel = new Function(`${source.slice(start, end)}; return catalogueMapModel;`)();

const mapGroups = new Function(source.slice(source.indexOf('  function mapPoint('),
  source.indexOf('  function loadCatalogueMapData(')) + '; return mapGroups;')();

const mapAreaColour = new Function(source.slice(source.indexOf('  function mapAreaColour('),
  source.indexOf('  function countyLabelBox(')) + '; return mapAreaColour;')();
assert.strictEqual(mapAreaColour(1,1),'rgb(201,234,214)');
assert.strictEqual(mapAreaColour(10,100),'rgb(113,173,147)');
assert.strictEqual(mapAreaColour(100,100),'rgb(24,112,80)');

const countyLabelBox = new Function(source.slice(source.indexOf('  function countyLabelBox('),
  source.indexOf('  function mapGroups(')) + '; return countyLabelBox;')();
const shape = {left:0,top:0,right:160,bottom:160,mask:new Uint8Array(160*160).fill(1)};
// A bay cuts across the centre. The whole label must fit on land.
for(let y=40;y<120;y++)shape.mask.fill(0,y*160+50,y*160+160);
const box = countyLabelBox(shape,100,24,1,p=>p,()=>true);
assert(box && (box.y+box.h<=40 || box.y>=120));
assert.strictEqual(countyLabelBox(shape,100,24,1,p=>p,()=>false),null);
assert.strictEqual(countyLabelBox(shape,100,24,.5,p=>p,()=>true),null);

const helpers = [
  ['  const normaliseLiteral=', '\n'],
  ['  const relationConfidence=', '  const relationHtml='],
  ['  function treeConfidenceRank(', '  function treeResearchState('],
  ['  function mapFamilies(', '  function catalogueMapMarkup('],
].map(([from,to]) => {
  const i=source.indexOf(from),j=source.indexOf(to,i);
  assert(i>=0 && j>i);
  return source.slice(i,j);
}).join('\n');
const {mapFamilies,mapPeopleList} = new Function('esc','personUrl',
  helpers+';return {mapFamilies,mapPeopleList}')(String,person=>'/people/'+person.id);

function testAreaFamilies(){
  const rows=[
    {id:'son',name:'John Glasgow',birth:'1780',father:[{id:'father',certainty:'possible'}],
      mother:[{id:'Mum-1',certainty:'proved'}]},
    {id:'mum',profile_ids:['Mum-1'],name:'Mary'},
    {id:'father',name:'James'},
    {id:'child',name:'John Glasgow',birth:'1805',father:[{id:'son',certainty:'probable'}]},
    {id:'absent',name:'Alex',father:[{id:'outside'}]},
    {id:'rejected',name:'Robert',father:[{id:'son',certainty:'contradicted'}]},
    {id:'a',name:'A',father:[{id:'b'}]},
    {id:'b',name:'B',father:[{id:'a'}]},
  ];
  const people=new Map(rows.map(p=>[p.id,p]));
  const roots=mapFamilies(people);
  const son=roots.find(n=>n.person.id==='mum').children[0];
  assert.strictEqual(son.person.id,'son');
  assert.strictEqual(son.children[0].evidence.label,'Probable');
  assert(roots.some(n=>n.person.id==='absent'));
  assert(roots.some(n=>n.person.id==='rejected'));
  const list=mapPeopleList(people);
  assert.strictEqual((list.match(/<li>/g)||[]).length,people.size,'cycles and dual parents cannot duplicate or hide people');
  assert(list.includes('Probable') && list.includes('/people/child'));
  const card=mapPeopleList(people,null,true);
  assert(card.includes('(1780)') && card.includes('(1805) ?'));
  const dates=new Map([
    ['s',{id:'s',name:'Stephen Glasgow',birth:'1550-04-01'}],
    ['a',{id:'a',name:'Anne',birth:'c. 1490'}],
    ['b',{id:'b',name:'Beth',birth_year:1520}],
    ['c',{id:'c',name:'Charles',death:'1599'}],
    ['d',{id:'d',name:'Daniel'}],
  ]);
  for(const compact of [true,false]){
    const html=mapPeopleList(dates,null,compact);
    for(const date of ['1550','c. 1490','1520','d. 1599','year unknown'])assert(html.includes('('+date+')'));
  }
}
testAreaFamilies();

const people = [
  {id: 'alpha-1', name: 'Alpha Glasgow'},
  {id: 'beta-2', name: 'Beta Glasgow'},
  {id: 'unmapped-3', name: 'Unmapped Glasgow'},
];
const data = {world: [], points: [
  {lat: 55, lon: -4, name: 'Glasgow', precision: 'Settlement centrepoint', items: [['r1', 'alpha-1']]},
  {lat: 55, lon: -4, name: 'Glasgow', precision: 'Settlement centrepoint', items: [['r2', 'beta-2'], ['r3', 'outside-9']]},
  {lat: 40, lon: -98, name: 'United States · country-level point', broad: true, items: [['r4', 'beta-2']]},
  {lat: null, lon: 0, name: 'Invalid null', items: [['r5', 'alpha-1']]},
  {lat: '', lon: '', name: 'Invalid empty', items: [['r6', 'alpha-1']]},
  {lat: 'not-a-coordinate', lon: 0, name: 'Invalid text', items: [['r7', 'alpha-1']]},
  {lat: 91, lon: 0, name: 'Invalid range', items: [['r8', 'alpha-1']]},
]};

async function checkGeographicDownloads(){
  const loader = source.slice(source.indexOf('  async function fetchDetails('),source.indexOf('  function loadPeople('));
  const requests = [];
  const rows = Array.from({length:20},(_,i)=>({id:String(i),_detailShard:String(i)}));
  const fetchRows = async url => {
    requests.push(url);
    if(url==='areas')return {ok:false};
    const result = url==='map' ? rows.slice().reverse().map(p=>({id:p.id})) : [{id:url,complete:true}];
    return {ok:true,json:async()=>result};
  };
  const geographicRows = new Function('fetch', 'const detailCache=new Map();'+loader+';return geographicRows')(fetchRows);
  const mapped = await geographicRows(rows,'map',()=>true);
  assert.deepStrictEqual(mapped.map(p=>p.id),rows.map(p=>p.id));
  await geographicRows(rows,'map',()=>true);
  assert.deepStrictEqual(requests,['map']);
  assert(rows.every(p=>!p._hydrated),'compact map data cannot replace full result rows');
  await geographicRows(rows.slice(0,2),'areas',()=>true);
  assert.deepStrictEqual(requests,['map','0','1'],'small searches use regular details');
  const fallback = await geographicRows(rows,'areas',()=>true);
  assert.strictEqual(requests.length,22);
  assert(fallback.every(p=>p.complete),'a missing area index falls back to full rows');
}

(async () => {
  await checkGeographicDownloads();
  const model = await catalogueMapModel(people, data);
  assert.strictEqual(model.total, 3);
  assert.strictEqual(model.mappedPeople.size, 2);
  assert.strictEqual(model.unmapped, 1);
  assert.deepStrictEqual([...model.mappedPeople].sort(), ['alpha-1', 'beta-2']);
  assert.strictEqual(model.markers.length, 2, 'same supplied location should consolidate people');
  assert.strictEqual(model.markers[1].broad, true);
  assert.match(model.markers[1].precision, /Approximate|country[- ]level|fallback/i);
  assert.ok(model.markers.every(marker => marker.people.has('alpha-1') || marker.people.has('beta-2')));
  const point = {lat: 54.7, lon: -6.7, level: 'locality', country: 'ireland',
    precision: 'Townland centrepoint', items: [['r1', 'alpha-1']]};
  const local = await catalogueMapModel(people, {points: [
    {...point, name: 'First townland'},
    {...point, name: 'Second townland', items: [['r2', 'beta-2'], ['r3', 'alpha-1']]},
    {...point, name: 'County Down, Ireland'},
    {...point, name: 'Family lead', precision: 'Kin-inferred relationship locality'},
    {...point, name: 'Townland', precision: 'Profile-associated representative point'},
    {...point, name: 'Regional point', level: 'region'},
    {...point, name: 'Ireland', broad: true},
  ]});
  const boundary = {kind: 'ie', name: 'Test parish', left: 0, right: 1, top: 0, bottom: 1};
  const rows = mapGroups(local.markers, [boundary], () => true);
  assert.strictEqual(rows[0].boundary, boundary);
  assert.strictEqual(rows[0].places.length, 2);
  assert.strictEqual(rows[0].people.size, 2, 'deduplicate within each civil parish');
  assert.strictEqual(rows.filter(row => row.wider && !row.boundary).length, 5);
  assert(!mapGroups(local.markers, [boundary], () => false).some(row => row.boundary),
    'bounds alone are insufficient for parish assignment');
  const county = {...boundary, kind: 'county', name: 'Down'};
  const counties = mapGroups(local.markers, [boundary, county], () => true, 'county');
  assert.strictEqual(counties[0].boundary, county);
  assert.strictEqual(counties[0].places.length, 3, 'include explicitly named county records');
  assert.strictEqual(counties[0].people.size, 2);
  assert.strictEqual(counties.filter(row => row.wider).length, 4);
  assert.strictEqual(mapGroups(local.markers, [county], () => false, 'county')[0].places.length, 1);
  const countyOnly = {...local.markers[0], country: 'scotland', broad: false,
    name: 'Linlithgowshire / West Lothian — exact locality unproved', precision: 'County-level representative point'};
  const west = {...county, name: 'West Lothian'};
  assert.strictEqual(mapGroups([countyOnly], [county, west], () => true, 'county')[0].boundary, west);
  assert(!mapGroups([countyOnly], [{...boundary, kind: 'sct'}], () => true)[0].boundary);
  const {placeIndex,geographicTest}=new Function('normaliseLiteral',
    source.slice(source.indexOf('  function mapPoint('),source.indexOf('  function loadCatalogueMapData('))+
    ';return {placeIndex,geographicTest}')(v=>v.trim().toLowerCase());
  const scot={...boundary,kind:'sct',name:'Biggar'};
  const index=placeIndex({atlas:[scot,{...scot,name:'Libberton'},{...county,name:'Lanarkshire'},county,boundary],points:[
    {...point,country:'scotland',lat:55.623,lon:-3.524,name:'Biggar — Lanarkshire'},
    {...point,country:'scotland',lat:55.64,lon:-3.63,name:'Quothquan, Libberton parish, Lanarkshire'},
    {...point,name:'Test townland'},
  ]},(s,x,y)=>s.kind!=='county'||(s===county)===(x<.485));
  const person={birth_location:'Quothquan, Lanarkshire, Scotland',death_location:'Test townland, County Down, Ireland'};
  const near=km=>geographicTest(index,'birth','','','Biggar',km);
  assert(near(10)(person)&&!near(5)(person));
  assert(!near(10)({birth_location:'Lanarkshire, Scotland'}));
  assert(geographicTest(index,'birth','','Libberton, Lanarkshire, Scotland','',0)(person));
  assert(!geographicTest(index,'birth','','Biggar, Lanarkshire, Scotland','',0)(person));
  assert(geographicTest(index,'death','Down, Ireland','','',0)(person));
  assert(!geographicTest(index,'birth','Down, Ireland','','',0)(person));
  assert.throws(()=>geographicTest(index,'birth','','','Unmapped',10));
  console.log('Catalogue map model fixture passed.');
})().catch(error => { console.error(error); process.exitCode = 1; });
