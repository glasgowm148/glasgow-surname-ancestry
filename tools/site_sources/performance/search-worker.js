/* Lazy, worker-owned indexes. Opening a page does not fetch the search corpus. */
'use strict';
/* SHARED_SEARCH_INDEX */
// These detail views also share in-flight loads, independently of quick search.
const cache=new Map();
function load(path){
 if(!cache.has(path))cache.set(path,fetchIndex(path).catch(error=>{cache.delete(path);throw error}));
 return cache.get(path);
}
let recordRows,sourceRows;
self.onmessage=async({data:m})=>{try{let result;
 if(!globalThis.GlasgowDataVersions){
  if(m.versions)globalThis.GlasgowDataVersions=m.versions;
  else importScripts('/assets/unified/data-versions.js?v=1');
 }
 if(m.type==='search'){
  result=await searchIndex(m.q,m.tab,m.offset);
 }else if(m.type==='records'){
  recordRows??=(await load('/assets/research/record-index.json')).map(r=>({...r,meta:r.sub,icon:({person:"person",record:"records",place:"pin",page:"arrow"})[r.kind],_key:norm([r.id,r.person,r.p,r.year,r.place,r.category,r.association,r.title,r.status,r.citation].join(' '))}));const terms=norm(m.q).split(' ').filter(Boolean),ids=m.ids?new Set(m.ids):null,rids=m.recordIds?new Set(m.recordIds):null;
  // A map selection can include profile leads outside the records catalogue.
  const scope=recordRows.filter(r=>rids?rids.has(r.id):!r.map_only);
  const rows=scope.filter(r=>(!ids||ids.has(r.p))&&(!m.country||r.country===m.country)&&(!m.from||r.y!=null&&r.y>=Number(m.from))&&(!m.to||r.y!=null&&r.y<=Number(m.to))&&(!m.category||r.category.split(' | ').includes(m.category))&&(!m.quality||r.quality===m.quality)&&(!m.citation||r.citation===m.citation)&&(!m.historical||!r.research_date)&&terms.every(t=>r._key.includes(t))).sort((a,b)=>(a.y??99999)-(b.y??99999)||a.person.localeCompare(b.person));
  result=paginate(rows,m);result.categories=[...new Set(scope.flatMap(r=>r.category.split(' | ')))].sort();
 }else if(m.type==='sources'){
  if(!sourceRows){const packed=await load('/assets/v3/source-index-packed.json');sourceRows=packed.rows.map(row=>{const r=Object.fromEntries(packed.fields.map((k,i)=>[k,row[i]]));r._key=norm([r.title,...r.members].join(' '));return r})}
  const terms=norm(m.q).split(' ').filter(Boolean),ids=m.ids?new Set(m.ids):null;
  if(terms.length&&!sourceRows.namesAdded){const names=new Map((await load('/assets/v3/people-quick.json')).map(r=>[r[4],norm(r[1])]));for(const r of sourceRows)r._key+=' '+r.members.map(id=>names.get(id)||'').join(' ');sourceRows.namesAdded=true;}
  const rows=sourceRows.filter(r=>(!ids||r.members.some(id=>ids.has(id)))&&(!m.kind||m.kind==='all'||(m.kind==='image'?(r.image||r.transcription):m.kind==='transcription'?r.transcription:m.kind==='shared'?r.members.length>1:true))&&(!m.from||r.to!=null&&r.to>=+m.from)&&(!m.to||r.from!=null&&r.from<=+m.to)&&terms.every(t=>r._key.includes(t))).sort((a,b)=>(a.from??9999)-(b.from??9999)||a.title.localeCompare(b.title));result=paginate(rows,m);
 }else throw Error('Unknown search request.');self.postMessage({id:m.id,result});
 }catch(e){self.postMessage({id:m.id,error:e.message||String(e)})}};
function paginate(rows,m){const size=Math.min(100,m.size||24),pages=Math.max(1,Math.ceil(rows.length/size)),page=Math.max(0,Math.min(m.page||0,pages-1));return{count:rows.length,pages,page,items:rows.slice(page*size,page*size+size).map(({_key,...r})=>r)}}
