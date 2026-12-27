const norm=s=>String(s??'').normalize('NFD').replace(/[\u0300-\u036f]/g,'').toLowerCase().replace(/\b(?:glasco|glascow|glasgo|glascoe|glassco|glassgow|glasow|glasoe|glassgo|glasko)\b/g,'glasgow').replace(/[^a-z0-9]+/g,' ').trim();
// Compiled into both the worker and its no-worker fallback by site_search.py.
const pages=(/* PUBLIC_SEARCH_ROUTES */[]).map((p,i)=>({...p,kind:'page',id:'page-'+i,sub:p.meta,boost:4}));
const boosts={'Family group':1,'Research study':2,'Regional guide':2,'Local study':2,
 'Research question':2,'Record study':1,'Wills & transcriptions':1};
const indexes={
 people:['person','/assets/v3/search-people.json','person'],
 places:['place','/assets/v3/search-places.json','pin'],
 records:['record','/assets/v3/search-records.json','records'],
 library:['page','/assets/research/free-space-index.json','arrow'],
 sections:['page','/assets/v3/search-sections.json','arrow']
};
async function fetchIndex(path){
 const version=globalThis.GlasgowDataVersions?.[path];
 const url=version?path+'?v='+version:path;
 const response=await fetch(url);
 if(!response.ok)throw Error('Index unavailable ('+response.status+').');
 return response.json();
}
function validResultURL(url){
 if(typeof url!=='string'||/[\u0000-\u001f\\]/.test(url))return false;
 return /^\/(?!\/)/.test(url)||url.startsWith('https://www.wikitree.com/wiki/Space:');
}
function prepareRow(row){
 const {search,...item}=row;
 return {...item,meta:row.sub,_key:norm([row.name,row.sub,row.id,search].join(' ')),
  _title:norm(row.name),_id:norm(row.id)};
}
async function buildIndex(key){
 const [kind,path,icon]=indexes[key], data=await fetchIndex(path);
 if(key==='library')return data.map(r=>prepareRow({
  id:'free-space-'+r.wikitreeId,name:r.title,url:r.url||r.viewUrl,kind,icon,type:'Research library',
  sub:'Free-space page · '+r.category+(r.location?' · '+r.location:''),
  search:[r.wikitreeId,r.category,r.location,r.startDate,r.endDate,...(r.tags||[])].join(' ')
 }));
 if(key==='sections'){
  const rows=data.rows.map(values=>{
   const row=Object.fromEntries(data.fields.map((field,i)=>[field,values[i]]));
   return prepareRow({...row,kind,icon,boost:boosts[row.type]??0});
  });
  for(const [slug,name,page,date,names,search] of data.findings||[]){
   const id='finding-'+slug,type='Latest finding';
   const sub=[type,data.dates[date],names].filter(Boolean).join(' · ');
   rows.push(prepareRow({id,name,url:data.pages[page]+'#'+id,sub,search,type,kind,icon}));
  }
  return rows;
 }
 return data.map(([id,name,url,sub,search])=>prepareRow({id,name,url,sub,search,kind,icon}));
}
// Cache preparation too, so overlapping queries only normalize an index once.
const prepared=new Map();
function getIndex(key){
 if(!prepared.has(key)){
  const rows=buildIndex(key).then(items=>items.filter(r=>r.name&&validResultURL(r.url)));
  prepared.set(key,rows.catch(error=>{
   prepared.delete(key);
   throw error;
  }));
 }
 return prepared.get(key);
}
function score(row,q,terms){
 if(row._id===q)return 1000;
 if(!terms.every(t=>row._key.includes(t)))return -1;
 const title=row._title;
 const rank=title===q?100:title.startsWith(q)?50:title.includes(q)?20:0;
 const words=title.split(' ');
 return rank+Math.min(15,terms.filter(t=>words.includes(t)).length*5)+(row.boost||0);
}
const routeRows=pages.map(prepareRow);
const byRelevance=(a,b)=>b.score-a.score||a.name.localeCompare(b.name);
const PAGE_SIZE=35;
let lastRanking;
function resultPage({ranked,counts,unavailable},tab,offset){
 const dialog=Number.isInteger(offset)&&offset>=0;
 let hits;
 if(dialog&&tab!=='all')hits=ranked.slice(offset,offset+PAGE_SIZE);
 else{
  const shown={person:0,place:0,record:0,page:0};
  hits=ranked.filter(({row})=>shown[row.kind]++<(dialog?(row.kind==='person'?7:4):160));
 }
 const results=hits.map(({row,score})=>{
  const {_key,_title,_id,boost,...item}=row;
  return {...item,score};
 });
 // Legacy readers expect a filterable array with enumerable counts.
 return Object.assign(results,{counts:{...counts},total:ranked.length,unavailable,offset});
}
async function searchIndex(query,tab,offset){
 const q=norm(query),counts={person:0,place:0,record:0,page:0};
 const ranked=[],unavailable=[];
 if(q){
  const paging=tab!=='all'&&Number.isInteger(offset);
  if(paging&&lastRanking?.q===q&&lastRanking.tab===tab)return resultPage(lastRanking,tab,offset);
  const terms=[...new Set(q.split(' '))];
  const keys=tab==='pages'?['library','sections']:['people','places','records'].includes(tab)?[tab]:Object.keys(indexes);
  const loaded=await Promise.allSettled(keys.map(getIndex));
  const groups=keys.includes('sections')?[routeRows]:[];
  loaded.forEach((entry,i)=>{
   if(entry.status==='fulfilled')groups.push(entry.value);
   else unavailable.push(keys[i]);
  });
  const seenPages=new Set();
  for(const rows of groups){
   for(const row of rows){
    if(row.kind==='page'&&seenPages.has(row.url))continue;
    const rank=score(row,q,terms);
    if(rank<0)continue;
    if(row.kind==='page')seenPages.add(row.url);
    counts[row.kind]++;
    ranked.push({row,name:row.name,score:rank});
   }
  }
  ranked.sort(byRelevance);
  // Keep at most one complete ranking for pagination. Retry partial searches.
  if(paging&&!unavailable.length)lastRanking={q,tab,ranked,counts,unavailable};
 }
 return resultPage({ranked,counts,unavailable},tab,offset);
}
