const test=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs'),vm=require('node:vm');
const code=fs.readFileSync(require.resolve('../tools/map_cluster_rendering.js'),'utf8');

function map(){
 const labels={},images=[],stats={measures:0,projects:0,draws:0};
 const ctx=new Proxy({
  measureText(s){stats.measures++;return {width:Array.from(s).length*7}},
  drawImage(){stats.draws++}
 },{get:(target,key)=>target[key]||(()=>{})});
 const state={
  width:720,height:460,dpr:1,filtered:[],camera:{x:.5,y:.5,z:8},selected:null,clusters:[],
  road:{checked:false},ctx,tiles:new Map(),drawLand(){},queue(){},now:0,
  Image:class{constructor(){images.push(this)}},performance:{now:()=>state.now},
  $:id=>labels[id]??={},project:p=>{stats.projects++;return p},
  R:{palette:{scotland:{label:'Scotland'},ireland:{label:'Ireland'}}}
 };
 vm.runInNewContext(code,state);
 return {state,labels,images,stats};
}

test('selection and tile redraws reuse the marker layout until the view or filter changes',()=>{
 const {state:s,stats,labels}=map();
 s.filtered=[
  {key:'a',country:'scotland',visible:[1,2],x:210,y:160,name:'Kilbride'},
  {key:'b',country:'ireland',visible:[1],x:222,y:163,name:'Antrim',broad:true},
  {key:'c',country:'scotland',visible:[1],x:502,y:235,name:'Long name '.repeat(16)}
 ];
 s.draw();
 assert.equal(s.clusters.length,2);
 assert.equal(s.clusters[0].count,3);
 assert.equal(s.clusters[0].hasFallback,true);
 assert.match(s.describeMapCluster(s.clusters[0]),/2 local, 1 country-level/);
 assert.match(labels['#r-map-view-count'].textContent,/^4 associations/);
 const first=s.clusters, measures=stats.measures;
 assert.ok(measures<20);
 s.selected='a';
 for(let i=0;i<10;i++)s.draw();
 assert.equal(stats.projects,3);
 assert.equal(stats.measures,measures);
 assert.equal(s.clusters,first);
 for(const mutate of [()=>s.camera.x+=.01,()=>s.camera.y+=.01,()=>s.camera.z++,()=>s.width++,()=>s.height++,()=>s.filtered=s.filtered.slice(1)]){
  const previous=s.clusters;
  mutate();s.draw();
  assert.notEqual(s.clusters,previous);
 }
 assert.match(labels['#r-map-view-count'].textContent,/^2 associations/);
});

test('only retry a visible failed tile on a later redraw and remove the warning on recovery',()=>{
 const {state:s,labels,images,stats}=map();
 s.camera.z=0;
 s.draw();
 assert.equal(images.length,0);
 s.road.checked=true;s.draw();
 assert.equal(images.length,1);
 images[0].onerror();s.draw();
 const status=labels['#r-tile-status'];
 assert.match(status.textContent,/unavailable/);
 s.now=29999;s.draw();
 assert.equal(images.length,1);
 s.road.checked=false;s.now=31000;s.draw();
 assert.equal(images.length,1);
 s.road.checked=true;s.draw();
 assert.equal(images.length,2);
 assert.match(status.textContent,/unavailable/);
 Object.assign(images[1],{complete:true,naturalWidth:256});
 images[1].onload();s.draw();
 assert.doesNotMatch(status.textContent,/unavailable/);
 assert.equal(stats.draws,1);
});
