/* Static pages remain complete without JavaScript; search loads metadata on demand. */
(() => {
 const host=document.querySelector('.latest-findings-page'),body=document.getElementById('lf-rows');if(!host||!body)return;
 const form=document.getElementById('lf-controls'),query=document.getElementById('lf-query'),kind=document.getElementById('lf-kind'),status=document.getElementById('lf-status'),order=document.getElementById('lf-order'),study=document.getElementById('lf-study'),place=document.getElementById('lf-place'),count=document.getElementById('lf-count'),prev=document.getElementById('lf-prev'),next=document.getElementById('lf-next'),label=document.getElementById('lf-page'),empty=document.getElementById('lf-empty');
 let indexPromise,filtered=[],page=0,active=false,sequence=0,timer;const pages=new Map();
 pages.set(location.pathname,Promise.resolve(new Map([...body.children].map(row=>[row.id,row.cloneNode(true)]))));
 function index(){return indexPromise??=fetch('/data/latest-findings-index.json?v=3').then(r=>{if(!r.ok)throw Error('Finding index unavailable');return r.json()}).catch(e=>{indexPromise=null;throw e})}
 async function rows(url){if(!pages.has(url))pages.set(url,fetch(url).then(r=>{if(!r.ok)throw Error('Finding page unavailable');return r.text()}).then(text=>{const doc=new DOMParser().parseFromString(text,'text/html');return new Map([...doc.querySelectorAll('#lf-rows > tr')].map(r=>[r.id,r]))}).catch(e=>{pages.delete(url);throw e}));return pages.get(url)}
 function appendPromotionCount() {
  const sum = (field) => filtered.reduce((total, row) => total + Number(row[field]), 0);
  if (status.value === 'relationship-ungraded') {
   count.textContent += ` · ${sum('data-ungraded-count')} relationships became certain from an ungraded status`;
  } else if (['relationship-certain', 'father-certain'].includes(status.value)) {
   const fathersOnly = status.value === 'father-certain';
   const promotions = sum(fathersOnly ? 'data-father-count' : 'data-change-count');
   const ungraded = sum(fathersOnly ? 'data-father-ungraded-count' : 'data-ungraded-count');
   count.textContent += ` · ${promotions} ${fathersOnly ? 'father links' : 'relationships'} became certain (${promotions - ungraded} other prior statuses, ${ungraded} previously ungraded)`;
  }
 }
 async function render(){const n=++sequence,slice=filtered.slice(page*50,page*50+50);try{const documents=new Map(await Promise.all([...new Set(slice.map(r=>r.url))].map(async url=>[url,await rows(url)])));if(n!==sequence)return;body.replaceChildren(...slice.map(r=>documents.get(r.url).get(r.id).cloneNode(true)));count.textContent=filtered.length?`${page*50+1}–${page*50+slice.length} of ${filtered.length.toLocaleString()} findings (${Number(host.dataset.lfTotal).toLocaleString()} total)`:`0 of ${host.dataset.lfTotal} findings`;empty.hidden=filtered.length>0;const last=Math.max(0,Math.ceil(filtered.length/50)-1);prev.setAttribute('aria-disabled',String(page===0));next.setAttribute('aria-disabled',String(page>=last));label.textContent=`Page ${page+1} of ${last+1}`;appendPromotionCount();if(location.hash)document.getElementById(decodeURIComponent(location.hash.slice(1)))?.scrollIntoView({block:'start'});}catch(e){count.textContent=e.message+'. Change the search to retry, or use the page links.'}}
 async function apply(update=true){active=true;const n=++sequence;try{const all=await index();if(n!==sequence)return;const terms=query.value.toLocaleLowerCase().trim().split(/\s+/).filter(Boolean);filtered=all.filter(r=>(!kind.value||r['data-kind']===kind.value)&&(!study||!study.value||(r['data-studies']||'').split(' ').includes(study.value))&&(!place||!place.value||(r['data-places']||'').split(' ').includes(place.value))&&(!status.value||(status.value==='relationship-certain'?Boolean(r['data-relationship-upgrade']):status.value==='father-certain'?r['data-relationship-upgrade'].split(' ').includes('father'):status.value==='relationship-ungraded'?Number(r['data-ungraded-count'])>0:r['data-status']===status.value))&&terms.every(t=>r['data-search'].includes(t)));filtered.sort((a,b)=>{const d=a['data-date'].localeCompare(b['data-date']);return(order.value==='oldest'?d:-d)||a.id.localeCompare(b.id)});page=0;const target=location.hash&&filtered.findIndex(r=>'#'+r.id===location.hash);if(typeof target==='number'&&target>=0)page=Math.floor(target/50);if(update){const u=new URL(location.href);for(const[k,v]of[['q',query.value.trim()],['type',kind.value],['status',status.value],['order',order.value==='oldest'?'oldest':''],['study',study?study.value:''],['place',place?place.value:'']])v?u.searchParams.set(k,v):u.searchParams.delete(k);history.replaceState(null,'',u)}await render();}catch(e){count.textContent=e.message+'. Change the search to retry.';}}
 form.style.visibility="visible";form.addEventListener('submit',e=>{e.preventDefault();apply()});query.addEventListener('input',()=>{clearTimeout(timer);timer=setTimeout(()=>apply(),160)});for(const c of[kind,status,order,study,place].filter(Boolean))c.addEventListener('change',()=>apply());form.addEventListener('reset',()=>setTimeout(()=>apply(),0));
 for(const[b,step]of[[prev,-1],[next,1]])b.addEventListener('click',e=>{if(b.getAttribute('aria-disabled')==='true'){e.preventDefault();return}if(active){e.preventDefault();page+=step;render();document.getElementById('lf-table-title').scrollIntoView({block:'start'})}});
 const feed = document.getElementById('lf-feed');
 function revealLinkedFinding() {
  const id = location.hash.slice(1);
  const finding = id.startsWith('finding-');
  if (feed && (finding || feed.contains(document.getElementById(id)))) feed.open = true;
  return finding;
 }
 const params=new URLSearchParams(location.search);query.value=params.get('q')||'';for(const[c,k]of[[kind,'type'],[status,'status'],[order,'order'],[study,'study'],[place,'place']].filter(([c])=>c))if([...c.options].some(o=>o.value===params.get(k)))c.value=params.get(k);
 const hasFilters = ['q', 'type', 'status', 'order', 'study', 'place'].some(key => params.has(key));
 if (feed && hasFilters) feed.open = true;
 if (revealLinkedFinding() || hasFilters) apply(false);
 window.addEventListener('hashchange', () => { if (revealLinkedFinding()) apply(false); });
})();
