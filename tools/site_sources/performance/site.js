/* Shared navigation, lazy search, contextual links and browser-local notebook. */
(()=>{'use strict';
const $=(s,r=document)=>r.querySelector(s),$$=(s,r=document)=>[...r.querySelectorAll(s)];
const esc=s=>String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const icon=(name='arrow')=>`<svg class="g-ico" viewBox="0 0 24 24" aria-hidden="true">${window.GlasgowIcons?.[name]||''}</svg>`;
/* SHARED_SEARCH_INDEX */
const KEY='glasgow-notebook-v1',ATLAS='glasgow-atlas-saved-v5',HISTORY='glasgow-recent-v1';
const store={read:(k,f=[])=>{try{const x=JSON.parse(localStorage.getItem(k)||'null');return x??f}catch{return f}},write:(k,v)=>{try{localStorage.setItem(k,JSON.stringify(v));return true}catch{return false}}};
let peoplePromise,activeTab='all',results=[],index=-1,searchSeq=0,debounce,toastTimer;
const searchDialog=$('#g-search-dialog'),notebookDialog=$('#g-notebook-dialog'),input=$('#g-search-input'),output=$('#g-search-results');
function loadPeople(){
 // Notebook reconciliation only needs the registry. Search owns its own indexes.
 if(window.GlasgowResearch?.registry)return window.GlasgowResearch.registry();
 return peoplePromise??=fetchIndex('/assets/v3/registry-packed.json').then(({rows,fields})=>
  rows.map(row=>{
   const person=Object.fromEntries(fields.map((key,i)=>[key,row[i]]));
   person.url||='/people/'+person.slug+'.html';
   return person;
  })
 ).catch(error=>{peoplePromise=null;throw error});
}
async function search(q,tab='all',offset){
 if(!q)return pages;
 if(!norm(q))return [];
 if(window.GlasgowResearch?.search){
  try{
   const found=await window.GlasgowResearch.search(q,tab,offset);
   if(!offset||found.offset===offset){
    return Array.isArray(found)?found:Object.assign(found.items,{counts:found.counts,total:found.total});
   }
  }catch{
   // A blocked or unavailable worker can still use the same local indexes.
  }
 }
 return searchIndex(q,tab,offset);
}
function updateExpanded(){input?.setAttribute('aria-expanded',String(!!searchDialog?.open))}
function closeDialog(d){if(d?.open)d.close();updateExpanded()}
function showDialog(d){if(!d)return;closeDialog(d===searchDialog?notebookDialog:searchDialog);if(!d.open)d.showModal()}
function openSearch(q=''){showDialog(searchDialog);input.value=q;input.focus();input.select();updateExpanded();renderSearch();}
// Plain-words starting points for the empty search box and for a search with no results.
const SEARCH_ROUTES='<a href="/catalogue/">People</a> · <a href="/branches/">Families and places</a> · <a href="/latest-findings/">Latest findings</a> · <a href="/research/#open-questions">Open questions</a>';
const SEARCH_HINT='<div class="g-search-status g-search-hint">Type a name, place, record or WikiTree ID.</div>';
function labelFor(p){if(p.kind==='person')return p.meta||p.sub||[p.life,p.place,p.id].filter(Boolean).join(' · ');return p.meta||p.sub||''}
function renderSearch(delay=0,offset=0){
 $('#g-result-pages')?.remove();
 output.scrollTop=0;
 clearTimeout(debounce);
 const seq=++searchSeq,q=input.value.trim();
 results=[];
 index=-1;
 output.innerHTML='<div class="g-search-status" role="status">Searching the collection…</div>';
 input.removeAttribute('aria-activedescendant');
 $('#g-advanced-people').href='/catalogue/?q='+encodeURIComponent(q);
 $('#g-advanced-records').href='/records/?q='+encodeURIComponent(q);
 if(delay) debounce=setTimeout(()=>loadSearchResults(q,seq,offset),delay);
 else loadSearchResults(q,seq,offset);
}
async function loadSearchResults(q,seq,offset){
 let found;
 try{found=await search(q,activeTab,offset)}
 catch{
  if(seq!==searchSeq)return;
  output.innerHTML='<div class="g-search-status">The search index could not be loaded. <a href="/catalogue/">Open the full catalogue</a> or <button type="button" id="g-search-retry">try again</button>.</div>';
  $('#g-search-retry')?.addEventListener('click',()=>renderSearch());
  return;
 }
 if(seq!==searchSeq)return;
 const tabs={people:'person',places:'place',records:'record',pages:'page'};
 const kinds=!q?['page']:activeTab==='all'?Object.values(tabs):[tabs[activeTab]];
 const labels={person:'People',place:'Places',record:'Records',page:q?'Families, research & pages':'Where would you like to go?'};
 results=[];
 let html='';
 for(const kind of kinds){
  const group=found.filter(r=>r.kind===kind&&validResultURL(r.url));
  if(!group.length)continue;
  const limit=!q?10:activeTab==='all'?(kind==='person'?7:4):PAGE_SIZE;
  const rows=group.slice(0,limit);
  const count=q?' · '+(found.counts?.[kind]??group.length).toLocaleString():'';
  html+='<div class="g-result-group">'+labels[kind]+count+'</div>';
  for(const p of rows){
   const n=results.length;
   results.push(p);
   html+=`<a class="g-result" id="g-result-${n}" href="${esc(p.url)}" role="option" aria-selected="false" data-g-result="${n}">${icon(p.icon)}<span class="g-result-copy"><span class="g-result-title">${esc(p.name)}</span><span class="g-result-meta">${esc(labelFor(p))}</span></span>${p.tree?'<span class="g-result-mark">In the tree</span>':''}<span class="g-result-arrow">↗</span></a>`;
  }
 }
 if(!q)html=SEARCH_HINT+html;
 if(!results.length)html=`<div class="g-empty">${icon('search')}<h3>No matches for “${esc(q)}”.</h3><p>Try fewer words, a surname variant, a place or a WikiTree ID. The full people catalogue also searches relatives and evidence text.</p><p class="g-search-routes">${SEARCH_ROUTES}</p></div>`;
 if(found.unavailable?.length){
  const notice='<div class="g-search-status" role="status">Could not search '+esc(found.unavailable.join(', '))+'. <button type="button" id="g-search-retry">Try again</button></div>';
  html=notice+(results.length?html:'');
 }
 output.innerHTML=html;
 $('#g-search-retry')?.addEventListener('click',()=>renderSearch());
 renderResultPaging(q,found,offset);
}
function renderResultPaging(q,found,offset){
 const total=found.total??(found.counts?Object.values(found.counts).reduce((a,b)=>a+b,0):found.length);
 const announcement=$('#g-search-announcement');
 if(q&&activeTab!=='all'&&(total>PAGE_SIZE||offset)){
  const end=offset+results.length;
  const range=(offset+1).toLocaleString()+'–'+end.toLocaleString()+' of '+total.toLocaleString();
  const nav=document.createElement('nav');
  nav.id='g-result-pages';
  nav.className='g-search-tabs';
  nav.setAttribute('aria-label','Search result pages');
  for(const [label,start] of [['Previous',offset-PAGE_SIZE],['Next',offset+PAGE_SIZE]]){
   const button=document.createElement('button');
   button.type='button';
   button.disabled=start<0||start>=total;
   button.textContent=label;
   button.addEventListener('click',()=>{input.focus();renderSearch(0,start)});
   nav.append(button);
   if(label==='Previous')nav.append(range);
  }
  output.after(nav);
  announcement.textContent='Results '+range;
 }else announcement.textContent=results.length+' results shown'+(q?' of '+total.toLocaleString()+' matches':'');
}
input?.addEventListener('input',()=>renderSearch(100));
input?.addEventListener('keydown',e=>{
 if(e.key==='ArrowDown'||e.key==='ArrowUp'){
  e.preventDefault();
  if(!results.length)return;
  if(e.key==='ArrowDown') index=(index+1)%results.length;
  else index=index<=0?results.length-1:index-1;
  $$('[data-g-result]').forEach((r,i)=>r.setAttribute('aria-selected',String(i===index)));
  const el=$('#g-result-'+index);
  input.setAttribute('aria-activedescendant',el.id);
  el.scrollIntoView({block:'nearest'});
 }else if(e.key==='Enter'){
  e.preventDefault();
  if(results.length)window.location.href=results[Math.max(index,0)].url;
 }
});
$$('[data-g-tab]').forEach(b=>b.addEventListener('click',()=>{activeTab=b.dataset.gTab;$$('[data-g-tab]').forEach(x=>x.setAttribute('aria-selected',String(x===b)));renderSearch();input.focus()}));
for(const d of [searchDialog,notebookDialog]){d?.addEventListener('click',e=>{if(e.target===d){const r=d.getBoundingClientRect();if(e.clientX<r.left||e.clientX>r.right||e.clientY<r.top||e.clientY>r.bottom)closeDialog(d)}});d?.addEventListener('close',updateExpanded)}
function saved(){const a=store.read(KEY,[]);return Array.isArray(a)?a.filter(p=>p&&typeof p.id==='string'&&typeof p.url==='string'&&p.url.startsWith('/people/')):[]}
function atlasSaved(){const a=store.read(ATLAS,[]);return Array.isArray(a)?a.filter(s=>typeof s==='string'):[]}
function savePerson(p,remove=false){let a=saved();const exists=a.some(x=>x.id.toLowerCase()===p.id.toLowerCase());if(remove||exists){a=a.filter(x=>x.id.toLowerCase()!==p.id.toLowerCase())}else{a.unshift({id:p.id,name:p.name,url:p.url,life:p.life||'',tree:!!p.tree});}
 if(!store.write(KEY,a)){toast('Browser storage is unavailable. This profile could not be saved.');return}
 let ids=atlasSaved().filter(x=>x.toLowerCase()!==p.id.toLowerCase());if(!remove&&!exists&&p.tree)ids.push(p.id);store.write(ATLAS,ids);document.dispatchEvent(new CustomEvent('glasgow:notebook-changed',{detail:{ids}}));updateSaves();toast(remove||exists?'Removed from your notebook.':'Saved to your research notebook.');if(notebookDialog.open)renderNotebook();
}
async function reconcileAtlas(){
 const missing=new Set(atlasSaved().map(id=>id.toLowerCase()));
 for(const person of saved())missing.delete(person.id.toLowerCase());
 if(!missing.size)return;
 let people;
 try{people=await loadPeople()}catch{return}
 const matches=new Map();
 for(const person of people){
  const id=person.id.toLowerCase();
  if(missing.has(id))matches.set(id,person);
 }
 // Saves and removals in another tab may have changed while the registry loaded.
 const entries=saved(), savedIds=new Set(entries.map(p=>p.id.toLowerCase()));
 for(const value of atlasSaved()){
  const id=value.toLowerCase(),p=matches.get(id);
  if(!p||savedIds.has(id))continue;
  entries.push({id:p.id,name:p.name,url:p.url,life:p.life,tree:true});
  savedIds.add(id);
 }
 store.write(KEY,entries);
 updateSaves();
}
function updateSaves(){const a=saved();let ids=new Set([...a.map(p=>p.id.toLowerCase()),...atlasSaved().map(s=>s.toLowerCase())]);$$('.g-notebook-count').forEach(el=>{el.hidden=!ids.size;el.textContent=ids.size});$$('[data-g-save]').forEach(b=>{const yes=ids.has(b.dataset.gSave.toLowerCase());b.dataset.saved=String(yes);b.setAttribute('aria-pressed',String(yes));b.innerHTML=icon('bookmark')+(yes?'Saved to notebook':'Save profile')})}
async function openNotebook(){showDialog(notebookDialog);renderNotebook();await reconcileAtlas();if(notebookDialog.open)renderNotebook()}
function renderNotebook(){const a=saved(),list=$('#g-notebook-list');$('#g-notebook-meta').textContent=a.length?a.length+' saved '+(a.length===1?'profile':'profiles')+' · stored only in this browser':'Keep the people you are researching in one place.';
 list.innerHTML=a.length?a.map(p=>`<div class="g-notebook-row"><input type="checkbox" data-g-compare-id="${esc(p.id)}" aria-label="Compare ${esc(p.name)}"><a href="${esc(p.url)}"><strong>${esc(p.name)}</strong><small>${esc([p.life,p.id].filter(Boolean).join(' · '))}</small></a><button type="button" class="g-remove-save" data-g-remove="${esc(p.id)}" aria-label="Remove ${esc(p.name)}">Remove</button></div>`).join(''):`<div class="g-empty">${icon('bookmark')}<h3>A place for your next connection.</h3><p>Use <strong>Save profile</strong> on a person’s page, or save someone in the family tree. They will appear here across the whole site.</p></div>`;
 $('#g-compare-saved').disabled=true;$('#g-export-saved').disabled=!a.length;$('#g-notebook-instructions').textContent='Select 2 people to compare their evidence.';
 $$('[data-g-compare-id]',list).forEach(el=>el.addEventListener('change',()=>{const n=$$('[data-g-compare-id]:checked').length;$('#g-compare-saved').disabled=n!==2;$('#g-notebook-instructions').textContent=n===2?'Ready to compare these two people.':n>2?'Select exactly 2 people.':'Select 2 people to compare their evidence.'}));
}
$('#g-compare-saved')?.addEventListener('click',()=>{const ids=$$('[data-g-compare-id]:checked').map(x=>x.dataset.gCompareId);if(ids.length===2)location.href='/compare/?a='+encodeURIComponent(ids[0])+'&b='+encodeURIComponent(ids[1])});
$('#g-export-saved')?.addEventListener('click',()=>{const data={project:'Glasgow surname research',exported:new Date().toISOString(),profiles:saved()};const blob=new Blob([JSON.stringify(data,null,2)],{type:'application/json'});const url=URL.createObjectURL(blob),a=document.createElement('a');a.href=url;a.download='glasgow-research-notebook.json';a.click();setTimeout(()=>URL.revokeObjectURL(url),1000)});
function toast(text){const el=$('#g-toast');if(!el)return;clearTimeout(toastTimer);el.textContent=text;el.hidden=false;toastTimer=setTimeout(()=>el.hidden=true,3200)}
function initNavigation(){
 const rail=$('.g-rail'), toggle=$('#g-nav-toggle');
 if(!rail||!toggle)return;
 const classes=document.body.classList;
 const drawer=matchMedia(classes.contains('stats-dashboard')?'(max-width:1100px)':'(max-width:760px)');
 const desktop=matchMedia('(min-width:1200px)');
 let wasOpen=false;
 function sync(){
  const open=drawer.matches&&classes.contains('g-nav-open');
  const fixedRail=classes.contains('v3-site')&&!drawer.matches;
  const expanded=drawer.matches?open:fixedRail||(desktop.matches?!classes.contains('g-nav-collapsed'):classes.contains('g-nav-wide'));
  const inside=rail.contains(document.activeElement);
  rail.inert=drawer.matches&&!open;
  rail.setAttribute('aria-hidden',String(rail.inert));
  toggle.setAttribute('aria-expanded',String(expanded));
  if(open&&!wasOpen){
   const current=$('[aria-current="page"]',rail);
   (current?.getClientRects().length?current:$('a[href]',rail))?.focus();
  }else if(rail.inert&&inside)toggle.focus();
  wasOpen=open;
 }
 function layout(){
  if(!drawer.matches)classes.remove('g-nav-open');
  classes.toggle('g-nav-collapsed',!classes.contains('v3-site')&&desktop.matches&&store.read('glasgow-compact-nav',false)===true);
  sync();
 }
 toggle.addEventListener('click',()=>{
  if(drawer.matches)classes.toggle('g-nav-open');
  else if(desktop.matches)store.write('glasgow-compact-nav',classes.toggle('g-nav-collapsed'));
  else classes.toggle('g-nav-wide');
  sync();
  window.dispatchEvent(new Event('resize'));
 });
 function close(){
  if(!classes.contains('g-nav-open'))return;
  classes.remove('g-nav-open');
  sync();
  toggle.focus();
 }
 $('#g-nav-scrim')?.addEventListener('click',close);
 document.addEventListener('keydown',e=>{
  if(!wasOpen||$('dialog[open]'))return;
  if(e.key==='Escape'){close();return}
  if(e.key!=='Tab')return;
  const items=$$('a[href],button:not(:disabled),summary',rail).filter(item=>{
   // Chrome can report rectangles for links inside a closed disclosure.
   const parent=item.matches('summary')?item.parentElement.parentElement:item.parentElement;
   return !parent.closest('details:not([open])')&&item.tabIndex>=0&&item.getClientRects().length;
  });
  const first=items[0],last=items.at(-1);
  if(e.shiftKey?document.activeElement===first:document.activeElement===last){
   e.preventDefault();
   (e.shiftKey?last:first)?.focus();
  }
 });
 drawer.addEventListener('change',layout);
 desktop.addEventListener('change',layout);
 // A same-page section link can also dismiss the drawer.
 new MutationObserver(sync).observe(document.body,{attributes:true,attributeFilter:['class']});
 layout();
}
initNavigation();
document.addEventListener('keydown',e=>{
 if((e.metaKey||e.ctrlKey)&&e.key.toLowerCase()==='k'){
  e.preventDefault();e.stopImmediatePropagation();openSearch();
 }
 if(e.key==='Escape'&&(searchDialog?.open||notebookDialog?.open)){
  e.preventDefault();e.stopImmediatePropagation();closeDialog(searchDialog);closeDialog(notebookDialog);
 }
},true);
document.addEventListener('click',e=>{const b=e.target.closest('[data-g-search],[data-g-notebook],[data-g-close],[data-g-save],[data-g-remove]');if(!b)return;
 if(b.hasAttribute('data-g-search')){e.preventDefault();openSearch(b.dataset.gSearch||'')}
 if(b.hasAttribute('data-g-notebook')){e.preventDefault();openNotebook()}
 if(b.hasAttribute('data-g-close')){e.preventDefault();closeDialog(b.closest('dialog'))}
 if(b.hasAttribute('data-g-save')){e.preventDefault();const p=JSON.parse(document.body.dataset.gPerson||'null');if(p)savePerson(p)}
 if(b.hasAttribute('data-g-remove')){e.preventDefault();const p=saved().find(x=>x.id===b.dataset.gRemove);if(p)savePerson(p,true)}
});
window.addEventListener('storage',e=>{if(e.key===KEY||e.key===ATLAS)updateSaves()});
document.addEventListener('glasgow:atlas-saved',e=>{const id=e.detail?.id;if(!id)return;const has=atlasSaved().some(x=>x.toLowerCase()===id.toLowerCase());if(!has){store.write(KEY,saved().filter(p=>p.id.toLowerCase()!==id.toLowerCase()));updateSaves()}else reconcileAtlas()});
let current;try{current=JSON.parse(document.body.dataset.gPerson||'null')}catch{}
if(current){let h=store.read(HISTORY,[]);if(!Array.isArray(h))h=[];h=h.filter(x=>x.id!==current.id);h.unshift(current);store.write(HISTORY,h.slice(0,6))}
// Entity links lead to the local dossier; explicitly labelled source links stay external.
function resolveLinks(root){if(!window.GlasgowRoutes)return;
const own='a[href^="https://glasgow.phenotype.dev/"],a[href^="http://glasgow.phenotype.dev/"]';let internal=[];if(root.matches?.(own))internal.push(root);if(root.querySelectorAll)internal.push(...root.querySelectorAll(own));for(const a of internal){try{const u=new URL(a.href);let p=u.pathname;const m=p.match(/^\/people\/([^/.]+)\/?$/);if(m){const slug=window.GlasgowRoutes[decodeURIComponent(m[1]).toLowerCase()];if(typeof slug==='string')p='/people/'+slug+'.html'}p=p.replace(/^\/onetree\/glasgow-one-tree-polished-3\/(?:index.html)?$/,'/onetree/').replace(/^\/(catalogue|compare|candidate-matches|status|changes|feedback|ydna|timeline)\.html$/,'/$1/');a.href=p+u.search+u.hash;a.removeAttribute('target')}catch{}}
const story=document.body.classList.contains('g-kind-dna')||document.body.classList.contains('g-kind-timeline');const selector='.catalogue-relation a[href*="wikitree.com/wiki/"],a.person-link[href*="wikitree.com/wiki/"],a.profile-link[href*="wikitree.com/wiki/"]'+(story?',a[href*="wikitree.com/wiki/"]':'');const links=[];if(root.matches?.(selector))links.push(root);if(root.querySelectorAll)links.push(...root.querySelectorAll(selector));for(const a of links){if(story&&(/wikitree|source|citation/i.test(a.textContent)||a.closest('#sources,.source-list,.sources-list')))continue;let id;try{id=decodeURIComponent(new URL(a.href).pathname.split('/').pop()).toLowerCase()}catch{continue}const slug=window.GlasgowRoutes[id];if(typeof slug!=='string')continue;a.dataset.sourceUrl=a.href;a.href='/people/'+slug+'.html';a.removeAttribute('target');a.title='Open this person’s research dossier'}}
resolveLinks($('#g-page')||document);const observer=new MutationObserver(ms=>{for(const m of ms)for(const n of m.addedNodes)if(n.nodeType===1)resolveLinks(n)});const page=$('#g-page');if(page)observer.observe(page,{childList:true,subtree:true});
/* Preserve visible advanced filter state */
if(document.body.classList.contains('g-kind-catalogue')){const ps=new URLSearchParams(location.search);if([...ps.keys()].some(k=>!['q','view','sort'].includes(k))){const advanced=$('.catalogue-advanced');if(advanced)advanced.open=true}}
updateSaves();
window.GlasgowSite={openSearch,openNotebook,search,normalise:norm,loadPeople,save:savePerson,saved,toast,recent:()=>store.read(HISTORY,[])};
// Reveal deeply-linked timeline entries even when older ancestry is collapsed.
if(document.body.classList.contains('g-kind-timeline')){const reveal=()=>{const hash=decodeURIComponent(location.hash.slice(1));const target=document.getElementById(hash);if(!target)return;if(target.classList.contains('deep-hidden'))$('#deepToggle')?.click();setTimeout(()=>target.scrollIntoView({block:'start'}),80)};if(location.hash)reveal();window.addEventListener('hashchange',reveal);}
})();
