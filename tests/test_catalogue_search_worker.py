"""Execute both maintained matchers; packing must preserve IDs and ranking."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from tools.catalogue_search_index import build, refresh

ROOT=Path(__file__).parents[1]


class CatalogueWorkerParityTests(unittest.TestCase):
    def test_default_page_uses_one_detail_file_without_reordering_the_index(self):
        with tempfile.TemporaryDirectory() as directory:
            site = Path(directory)
            (site / 'data').mkdir()
            rows = [{'id': f'person-{i}', 'name': f'Name {i}', 'profile_ids': [],
                     'birth': str(1800 + i // 2) if i < 100 else '', 'birth_year': 1800 + i // 2,
                     'last_names_at_birth': ['Glasgow' if i % 2 else 'Brown']} for i in range(101)]
            rows = rows[::2] + rows[1::2]
            (site / 'data/catalogue-search-index.json').write_text(json.dumps(rows))
            build(site, familysearch={})
            packed = json.loads((site / 'data/catalogue-search-fast.json').read_text())
            def value(row, field):
                return packed['strings'][-row[packed['fields'].index(field)] - 1]
            shards = {value(r, 'id'): value(r, '_detailShard') for r in packed['rows']}
            self.assertEqual(list(shards), [r['id'] for r in rows])
            self.assertEqual(len({shards[f'person-{i}'] for i in range(1, 100, 2)}), 1)
            self.assertEqual(len(set(shards.values())), 3)


    def test_geographic_indexes_preserve_confidence_and_locations_only(self):
        person = {
            'id': 'child', 'name': 'A Glasgow', 'profile_ids': ['Glasgow-1'],
            'mother': [{'id': 'Smith-2', 'certainty': 'possible', 'name': 'Mary Smith'}],
            'father': [{'id': 'father', 'data_status': 20}, {'id': 'other', 'outside_export': True}],
            'birth_year': 1650, 'birth_location': 'Fife', 'death_location': 'Down',
            'locations': ['Antrim'], 'marriage_locations': ['Leith'],
            'spouses': [{'marriage_location': 'Leith'}, {'marriage_location': 'Perth'}],
            'location_groups': [{'country': 'Scotland', 'area': 'Fife', 'extra': 'irrelevant'}],
            'biography_text': 'A long biography',
        }
        with tempfile.TemporaryDirectory() as directory:
            site = Path(directory)
            data = site / 'data'
            data.mkdir()
            (data / 'catalogue-search-index.json').write_text(json.dumps([person]))
            refresh(site, familysearch={})
            self.assertEqual(json.loads((data / 'catalogue-map-people.json').read_text()), [{
                'id': 'child', 'name': 'A Glasgow', 'profile_ids': ['Glasgow-1'], 'birth_year': 1650,
                'father': [{'id': 'father', 'data_status': 20}],
                'mother': [{'id': 'Smith-2', 'certainty': 'possible'}],
            }])
            self.assertEqual(json.loads((data / 'catalogue-areas.json').read_text()), [{
                'id': 'child', 'birth_location': 'Fife', 'death_location': 'Down', 'locations': ['Antrim'],
                'marriage_locations': ['Leith', 'Perth'],
                'location_groups': [{'country': 'Scotland', 'area': 'Fife'}],
            }])

    def test_opening_page_skips_index_and_checks_version_and_filters(self):
        rows = [
            {'id':'late', 'name':'Anne Glasgow','birth':'1800','birth_year':1800,'last_names_at_birth':['Glasgow']},
            {'id':'other','name':'Anne Brown', 'birth':'1600','birth_year':1600,'last_names_at_birth':['Brown']},
            {'id':'early','name':'Mary Glasgow','birth':'1700','birth_year':1700,'last_names_at_birth':['Glasgow']},
        ]
        program = r'''
const assert=require('node:assert/strict'),vm=require('node:vm'),fs=require('node:fs');
const root=process.argv[1],script=fs.readFileSync(root+'/people/search.js','utf8');
let reply,details=0;
const worker={self:{postMessage:msg=>reply=msg},fetch(){throw Error('Index fetched before interaction')}};
vm.runInNewContext(fs.readFileSync(root+'/people/catalogue-worker.js','utf8'),worker);
const fastURL=script.match(/catalogue-search-fast\.json\?v=[0-9a-f]+/)[0];
const params=new URLSearchParams('dateType=birth&from=1451&glasgowBirth=1&sort=birth%3Aasc');
const view={Worker:class{},window:{},defaultBirthYear:1451,renderNumber:1,perPage:50,
 indexUrl:new URL('https://fixture.test/'+fastURL),filterParams:()=>params,
 workerRequest:async type=>{await worker.self.onmessage({data:{type,id:1}});return reply.result},
 detailsFor:async path=>{details++;return new Map(JSON.parse(fs.readFileSync(root+path)).map(r=>[r.id,r]))}};
vm.runInNewContext(script.slice(script.indexOf('  const defaultFilters='),script.indexOf('  function restoreUrl('))+
 script.slice(script.indexOf('  async function openingPage('),script.indexOf('  async function render(options')),view);
(async()=>{
 const page=await view.openingPage(1);
 assert.equal(page.total,2);
 assert.equal(page.population,3);
 assert.deepEqual(page.shown.map(r=>r.id).join(','),'early,late');
 params.set('q','Anne');
 assert.equal(await view.openingPage(1),null);
 params.delete('q');
 assert.equal(await view.openingPage(2),null);
 view.indexUrl.searchParams.set('v','stale');
 assert.equal(await view.openingPage(1),null);
 assert.equal(details,1);
})().catch(e=>{console.error(e);process.exitCode=1});
'''
        with tempfile.TemporaryDirectory() as directory:
            site = Path(directory)
            (site/'data').mkdir()
            (site/'data/catalogue-search-index.json').write_text(json.dumps(rows))
            refresh(site, familysearch={})
            subprocess.run(['node','-e',program,str(site)], check=True, timeout=15)

    def test_new_fathers_outrank_existing_parent_confidence_changes(self):
        source = (ROOT / 'tools/catalogue_search.js').read_text()
        helper = source[source.index('  const changeBand='):source.index('  const esc=')]
        helper += source[source.index('  function sortValue('):source.index('  function sortHeader(')]
        script = helper + '''
let sortMode='updatePriority:desc';
const item=(id,action,relationship,status,value,significance)=>({id,_name:id,needs_wikitree_update:true,wikitree_update_significance:significance,
 wikitree_update_relationship_changes:action?[{action,relationship,status,probability:{value}}]:[]});
const rows=[item('confidence','regrade','father','proved',.99,100),item('plain',null,null,null,null,96),
 item('new-probable','add','father','probable',.82,80),item('new-confident','add','father','proved',.96,10),
 item('new-uncertain','add','father','uncertain',.28,90),item('mother','add','mother','proved',.99,90),
 item('replacement','replace','father','proved',.98,5)];
console.log(JSON.stringify(rows.sort((a,b)=>comparePeople(a,b,{})).map(p=>p.id)));
'''
        self.assertEqual(json.loads(subprocess.check_output(['node','-e',script],text=True)),
                         ['replacement','new-confident','new-probable','new-uncertain','mother','plain','confidence'])

    def test_exact_values_order_within_one_confidence_band(self):
        source = (ROOT / 'tools/catalogue_search.js').read_text()
        helper = source[source.index('  const changeBand='):source.index('  const esc=')]
        helper += source[source.index('  function sortValue('):source.index('  function sortHeader(')]
        script = helper + '''
let sortMode='fatherConfidence:desc';
const rows=[['A',.82],['B',.88]].map(([id,value])=>({id,_name:id,needs_wikitree_update:true,
 wikitree_update_relationship_changes:[{action:'add',relationship:'father',status:'probable',probability:{value,rank:3}}]}));
console.log(JSON.stringify(rows.sort((a,b)=>comparePeople(a,b,{})).map(p=>p.id)));
'''
        self.assertEqual(json.loads(subprocess.check_output(['node','-e',script],text=True)), ['B','A'])

    def test_refresh_updates_visible_flags_and_cache_versions(self):
        from tools.stamp_asset_versions import content_hash
        with tempfile.TemporaryDirectory() as temp:
            site = Path(temp)
            (site / 'data').mkdir(); (site / 'people').mkdir(); (site / 'catalogue').mkdir()
            source = site / 'data/catalogue-search-index.json'
            rows = [{'id': 'example', 'name': 'Example Glasgow', 'profile_ids': ['Glasgow-1'],
                     'needs_wikitree_update': False}]
            source.write_text(json.dumps(rows)); build(site, familysearch={})
            (site / 'people/search.js').write_text('// Older deployed runtime awaiting refresh')
            page = site / 'catalogue/index.html'
            page.write_text('<script src="/people/search.js?v=old"></script>')
            rows[0]['needs_wikitree_update'] = True
            rows[0]['wikitree_update_summary'] = 'New reviewed family amendment'
            changes = [{'action': 'add', 'relationship': 'father', 'status': 'uncertain', 'relative_id': 'Glasgow-2'}]
            rows[0]['wikitree_update_relationship_changes'] = changes
            source.write_text(json.dumps(rows)); refresh(site, familysearch={})
            packed = json.loads((site / 'data/catalogue-search-fast.json').read_text())
            flag = packed['fields'].index('needs_wikitree_update')
            self.assertEqual(sum(bool(row[flag]) for row in packed['rows']), 1)
            def unpack(value):
                if isinstance(value, int) and not isinstance(value, bool) and value < 0:
                    return packed['strings'][-value-1]
                if isinstance(value, list): return [unpack(v) for v in value]
                if isinstance(value, dict): return {k: unpack(v) for k, v in value.items()}
                return value
            change_column = packed['fields'].index('wikitree_update_relationship_changes')
            self.assertEqual(unpack(packed['rows'][0][change_column]), changes)
            self.assertIn('catalogue-search-fast.json?v=' + content_hash(site / 'data/catalogue-search-fast.json'),
                          (site / 'people/search.js').read_text())
            self.assertIn('/people/search.js?v=' + content_hash(site / 'people/search.js'), page.read_text())
            frozen = page.read_bytes(); refresh(site, familysearch={})
            self.assertEqual(page.read_bytes(), frozen)

    def test_badge_distinguishes_new_relationships_from_other_work(self):
        source = (ROOT / 'tools/catalogue_search.js').read_text()
        helper = source[source.index('  const changeBand='):source.index('  const esc=')] + source[source.index('  function relationshipUpdateTags('):source.index('  function resultRow(')]
        script = "const esc=s=>String(s).replace(/&/g,'&amp;').replace(/</g,'&lt;');\n" + helper + '''
const base={needs_wikitree_update:true,wikitree_update_significance:86};
console.log(JSON.stringify([
 updateBadge(base),
 updateBadge({...base,wikitree_update_relationship_changes:[{action:'add',relationship:'father',status:'uncertain'}]}),
 updateBadge({...base,wikitree_update_relationship_changes:[{action:'regrade',relationship:'father',status:'certain'}]}),
 updateBadge({...base,wikitree_update_relationship_changes:[{action:'add',relationship:'father',status:'uncertain'},{action:'add',relationship:'mother',status:'possible'}]}),
 updateBadge({...base,needs_wikitree_update:false,wikitree_update_relationship_changes:[{action:'add',relationship:'father',status:'uncertain'}]}),
 updateBadge({...base,wikitree_update_relationship_changes:[{action:'add',relationship:'father',status:'uncertain',relative_id:'Glasgow-3163'}]}),
 updateBadge({...base,wikitree_update_relationship_changes:[{action:'add',relationship:'father',status:'uncertain',relative_id:'record-john-glasgw-stirling-1475'}]}),
 updateBadge({...base,wikitree_update_relationship_changes:[{action:'add',relationship:'father',status:'uncertain',relative_id:'record-john-glasgw-stirling-1475',relative_wikitree_url:'https://www.wikitree.com/wiki/Space:John_Glasgw_of_Stirling'}]}),
 updateBadge({...base,wikitree_update_relationship_changes:[{action:'add',relationship:'father',status:'probable',relative_id:'record-george-mureistoun-1586'}]}),
 updateBadge({...base,wikitree_update_relationship_changes:[{action:'add',relationship:'father',status:'proved',relative_id:'Glasgow-2',probability:{value:.96,minimum:.9,maximum:.99,rank:4}}]})
]));'''
        badges = json.loads(subprocess.check_output(['node', '-e', script], text=True))
        self.assertIn('significance 86</small>', badges[0])
        self.assertIn('change-uncertain', badges[1])
        self.assertIn('>new uncertain father</span>', badges[1])
        self.assertIn('father now confident', badges[2])
        self.assertIn('change-confident', badges[2])
        self.assertIn('>new uncertain father</span>', badges[3])
        self.assertIn('>new possible mother</span>', badges[3])
        self.assertEqual(badges[4], '')
        self.assertIn('href="https://www.wikitree.com/wiki/Glasgow-3163"', badges[5])
        self.assertIn('aria-label="new uncertain father: Glasgow-3163 on WikiTree"', badges[5])
        self.assertNotIn('href=', badges[6])
        self.assertIn('href="https://www.wikitree.com/wiki/Space:John_Glasgw_of_Stirling"', badges[7])
        self.assertIn('>new probable father</span>', badges[8])
        self.assertNotIn('href=', badges[8])
        self.assertIn('change-confident', badges[9])
        self.assertIn('new confident father', badges[9])
        self.assertIn('96%', badges[9])
        self.assertIn('https://www.wikitree.com/wiki/Glasgow-2', badges[9])

    def test_compact_amendments_name_children_and_omit_missing_ratings(self):
        source = (ROOT / 'tools/catalogue_search.js').read_text()
        helper = source[source.index('  const changeBand='):source.index('  const esc=')]
        helper += source[source.index('  function relationshipUpdateTags('):source.index('  function fatherWorkSummary(')]
        helper += source[source.index('  function otherRelationshipUpdates('):source.index('  function relationshipCellClass(')]
        helper += source[source.index('  const relationConfidence='):source.index('  const fieldConfidence=')]
        script = "const esc=s=>String(s);const normalise=s=>String(s).toLowerCase();\n" + helper + """
const person={needs_wikitree_update:true,children:[{id:'Glasgow-1151',name:'John Glasgow'},{id:'Glasgow-1155',name:'Bessie Glasgow'}],wikitree_update_relationship_changes:[
 {action:'regrade',relationship:'father',status:'probable',relative_id:'Glasgow-991',probability:{value:.84}},
 {action:'regrade',relationship:'child',status:'proved',relative_id:'Glasgow-1151',probability:{value:null}},
 {action:'regrade',relationship:'child',status:'proved',relative_id:'Glasgow-1155',probability:{value:null}}
]};
console.log(JSON.stringify([relationshipUpdateTags(person,['father'],true),otherRelationshipUpdates(person),relationHtml([{id:'Clerk-296',name:'Jannet Clerk'}],true,['Clerk-296'])]));
"""
        father, children, spouse = json.loads(subprocess.check_output(['node', '-e', script], text=True))
        self.assertIn('Update: probable', father)
        self.assertIn('84%', father)
        self.assertIn('<summary>2 child updates</summary>', children)
        self.assertNotIn('<details open', children)
        self.assertIn('John Glasgow · confident', children)
        self.assertIn('Bessie Glasgow · confident', children)
        self.assertNotIn('Not individually rated', children)
        self.assertIn('https://www.wikitree.com/wiki/Glasgow-1151', children)
        self.assertIn('Jannet Clerk', spouse)
        self.assertNotIn('Unassessed', spouse)

    def test_superseded_detail_queue_stops_and_shares_pending_files(self):
        source = (ROOT/'tools/catalogue_search.js').read_text()
        loader = source[source.index('  async function fetchDetails('):source.index('  function loadPeople(')]
        script = loader + r'''
const assert=require('node:assert/strict');
const detailCache=new Map(),requests=[],deferred=[];
const fetch=url=>new Promise(resolve=>{
 requests.push(url);
 deferred.push(()=>resolve({ok:true,json:async()=>[{id:url,name:'Ready'}]}));
});
(async()=>{
 const rows=Array.from({length:20},(_,i)=>({id:String(i),_detailShard:String(i)}));
 let active=true;
 const prev=hydrateDetails(rows,()=>active);
 assert.equal(requests.length,6);
 active=false;
 const next=hydrateDetails([rows[0],rows[16]],()=>true);
 assert.deepEqual(requests,['0','1','2','3','4','5','16']);
 deferred.forEach(done=>done());
 await Promise.all([prev,next]);
 assert.equal(requests.length,7);
 assert.equal(rows[16].name,'Ready');
 assert.equal(rows[6]._hydrated,undefined);
})().catch(e=>{console.error(e);process.exitCode=1});
'''
        subprocess.run(['node','-e',script],check=True,timeout=10)

    def test_generated_worker_preserves_filters_and_sorting(self):
        rows=[]
        for i,(name,gender,place,bio) in enumerate([
            ('Alice Glasgow','Female','Yorkshire','Lived in Ulster.'),
            ('Bob Glasco','Male','New York, USA','Worked in a foundry.'),
            ('Alice Brown','Female','Antrim','Lived in Yorkshire.')]):
            rows.append({'id':f'person-{i}','name':name,'gender':gender,'profile_ids':[f'Glasgow-{i+1}'],
                         'first_names':[name.split()[0]],'last_names_at_birth':[name.split()[1]],
                         'last_names_current':[name.split()[1]], 'birth':str(1800+i), 'birth_year':1800+i,
                         'date_years':[1800+i],'birth_location':place,'locations':[place],
                         'biography_text':bio,'clusters':['Group alpha' if i<2 else 'Group beta'],
                         'record_types':['Birth'],'source_qualities':['original'], 'regions':['Ireland' if i==2 else 'England'],
                         'evidence_terms':['Inspected register'], 'missing_father':i==2,'missing_mother':True,
                         'has_profile':True,'record_count':i+1,'has_original_record':i==0,
                         'father':[] if i==2 else [{'id':'Glasgow-900','name':'Father Glasgow','certainty':'uncertain'}],
                         'spouses':[{'id':'Brown-3','name':'Jane Brown','marriage_location':'Antrim'}] if i==0 else []})
        rows[0]['profile_ids'].append('Mac_Auley-48')
        for row in rows: row['needs_wikitree_update'] = True
        rows[0]['wikitree_update_relationship_changes'] = [{'action':'add','relationship':'father','status':'proved'}]
        rows[1]['wikitree_update_relationship_changes'] = [{'action':'add','relationship':'father','status':'uncertain'}, {'action':'regrade','relationship':'mother','status':'proved'}]
        rows[2]['wikitree_update_relationship_changes'] = [{'action':'regrade','relationship':'father','status':'probable'}]
        source=(ROOT/'tools/catalogue_search.js').read_text()
        baseline=source[source.index('  const normaliseLiteral='):source.index('  const esc=')]
        baseline+=source[source.index('  function prepare('):source.index('  let searchWorker=')]
        baseline+=source[source.index('  function matches('):source.index('  function sortHeader(')]
        script=r'''
const fs=require('fs'),vm=require('vm'),root=process.argv[1];
const responses=new Map(),raw=JSON.parse(fs.readFileSync(root+'/data/catalogue-search-index.json'));
const worker={self:{postMessage:m=>responses.set(m.id,m)},fetch:async url=>({ok:true,json:async()=>JSON.parse(fs.readFileSync(root+(url==='fast'?'/data/catalogue-search-fast.json':'/data/catalogue-search-advanced.json')))})};
vm.createContext(worker);vm.runInContext(fs.readFileSync(root+'/people/catalogue-worker.js','utf8'),worker);
const original={raw:structuredClone(raw),controls:{},sortMode:'relevance',gender:'both'};
vm.createContext(original);vm.runInContext(fs.readFileSync(process.argv[2],'utf8')+'; const selectedGender=()=>gender; const source=prepare(raw);',original);
const defaults={query:[],phrase:'',exact:false,name:'',first:'',last:'',lastScope:'',sibling:'',child:'',birthSurname:'',spouse:'',marriageSurname:'',father:'',mother:'',dateType:'',locationType:'',location:'',region:'',cluster:'',recordType:'',sourceQuality:'',excluded:[],from:null,to:null,gender:'both',flags:{}};
const cases=[{q:'GlAsGoW-1',want:['person-0']},{q:'mac_auley-48',want:['person-0']},
 {q:'Glasgow-1',gender:'male',want:[]},{q:'Glasgow-9999',want:[]},{q:'Glasgow 1801',want:['person-1']},
 {q:'glasgow'}, {q:'Alice Yorkshire'}, {q:'register'}, {q:'Glasco',exact:true},
 {gender:'female'}, {sibling:'bob'}, {location:'yorkshire',locationType:'bio'}, {location:'antrim',locationType:'marriage'},
 {excluded:['united states']}, {cluster:'group alpha'}, {flags:{missingFather:true}}, {from:1801,to:1802},
 {father:'father glasgow'}, {last:'glasco',lastScope:'birth'}, {spouse:'jane brown'}, {sourceQuality:'original'}, {changeRelationship:'father',changeConfidence:'confident'}, {changeRelationship:'father',changeAction:'regrade'}, {changeRelationship:'father',changeAction:'topology'}, {changeConfidence:'uncertain'}, {changeRelationship:'mother',changeConfidence:'confident'}];
(async()=>{await worker.self.onmessage({data:{type:'load',id:1,url:'fast',advancedUrl:'advanced'}});
 if(responses.get(1).error)throw Error(responses.get(1).error);
 for(const p of responses.get(1).result){const r=raw.find(r=>r.id===p.id);if(JSON.stringify(p.wikitree_update_relationship_changes)!==JSON.stringify(r.wikitree_update_relationship_changes)||p.needs_wikitree_update!==r.needs_wikitree_update)throw Error('Father totals require metadata for unhydrated rows')}
 let checks=0;
 for(const test of cases)for(const mode of ['relevance','name:desc','birth:asc','spouse:asc','significance:desc','updatePriority:desc','fatherConfidence:desc','changeConfidence:asc']){
  const filters={...defaults,...test,flags:{...test.flags}};
  original.input=test.q||'';original.exact=filters.exact;
  Object.assign(filters,vm.runInContext('catalogueQuery(input,exact)',original));
  original.gender=filters.gender;original.sortMode=mode;original.filters=filters;
  original.controls=Object.fromEntries(['missingFather','missingMother','missingProfile','needsUpdate','descendants','wives','glasgowBirth','suffix'].map(k=>[k,{checked:!!filters.flags[k]}]));
  const expected=vm.runInContext('source.filter(p=>matches(p,filters)).sort((a,b)=>comparePeople(a,b,filters)).map(p=>p.id)',original);
  const id=++checks+1;await worker.self.onmessage({data:{id,type:'filter',filters,sortMode:mode}});
  const got=responses.get(id);if(got.error)throw Error(got.error);
  if(test.want&&JSON.stringify(test.want)!==JSON.stringify(got.result))throw Error(JSON.stringify({test,actual:got.result}));
  if(test.changeRelationship==='father'&&test.changeConfidence==='confident'&&JSON.stringify(got.result)!==JSON.stringify(['person-0']))throw Error('Cross-relationship confidence mismatch');
  if(JSON.stringify(got.result)!==JSON.stringify(expected))throw Error(JSON.stringify({test,mode,expected,actual:got.result}));
 }
 console.log(checks);
})().catch(e=>{console.error(e);process.exitCode=1});
'''
        with tempfile.TemporaryDirectory() as directory:
            site=Path(directory);(site/'data').mkdir()
            (site/'data/catalogue-search-index.json').write_text(json.dumps(rows))
            build(site, familysearch={});baseline_path=site/'baseline.js';baseline_path.write_text(baseline)
            before=(site/'data/catalogue-search-fast.json').read_bytes()
            subprocess.run([sys.executable,'-c','from pathlib import Path;import sys;from tools.catalogue_search_index import build;build(Path(sys.argv[1]), familysearch={})',str(site)],
                           cwd=ROOT,env={**os.environ,'PYTHONHASHSEED':'73'},check=True,capture_output=True)
            self.assertEqual(before,(site/'data/catalogue-search-fast.json').read_bytes(),'Rebuilds must keep content hashes stable across Python processes')
            output=subprocess.check_output(['node','-e',script,str(site),str(baseline_path)],text=True)
            self.assertEqual(int(output),208)


if __name__=='__main__':unittest.main()
