(()=>{
  function recordMatchesScope(record,scopeIds,canonical){
    if(!scopeIds) return true;
    return [record.catalogue_id,...String(record.profile_ids||'').split('|')]
      .some(value=>{const id=String(value||'').trim();return !!id&&scopeIds.has(canonical(id));});
  }
  if(typeof module!=='undefined'&&module.exports) module.exports={recordMatchesScope};
  if(typeof document==='undefined') return;
  const controls={
    query:document.querySelector('#record-query'),place:document.querySelector('#record-place'),from:document.querySelector('#record-from'),to:document.querySelector('#record-to'),
    region:document.querySelector('#record-region'),category:document.querySelector('#record-category'),
    quality:document.querySelector('#record-quality'),status:document.querySelector('#record-status,#r-record-citation'),sort:document.querySelector('#record-sort')
  };
  if(!controls.query) return;
  const count=document.querySelector('#record-count');
  const out=document.querySelector('#record-results'),reset=document.querySelector('#record-reset');
  if(!count||!out) return;
  const pageSize=50;
  const dataUrl=new URL('../data/records-index.json',document.currentScript?.src||location.href);
  const normalise=value=>String(value||'').normalize('NFD').replace(/[\u0300-\u036f]/g,'').toLowerCase().replace(/\b(?:glasco|glascow|glasgo|glascoe|glassco|glassgow|glasow|glasoe|glassgo|glasko)\b/g,'glasgow');
  const esc=value=>String(value==null?'':value).replace(/[&<>"]/g,char=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[char]));
  let params=new URLSearchParams(location.search);
  controls.query.value=params.get('q')||'';
  ['place','from','to','region','category','quality','status','sort'].forEach(key=>{if(controls[key])controls[key].value=params.get(key)||controls[key].value||'';});
  const countryRegions={scotland:['Scotland','Scotland / England'],ireland:['Ireland'],america:['United States'],canada:['Canada'],oceania:['Australia','New Zealand'],england:['England','Wales','Scotland / England'],australia:['Australia'],nz:['New Zealand'],'new-zealand':['New Zealand'],newzealand:['New Zealand'],'new zealand':['New Zealand'],wales:['Wales']};
  const selectedCountry=()=>String(params.get('country')||'').trim().toLowerCase();
  const knownRegions=new Set(Object.values(countryRegions).flat());
  const inheritedRegions=countryRegions[selectedCountry()];
  if(!params.has('region')&&inheritedRegions?.length===1)controls.region.value=inheritedRegions[0];
  let records=[],page=Math.max(0,(Number(params.get('page'))||1)-1),scopeIds=null,scopeLabel='',loaded=false,scopeSerial=0,scopeBusy=false;
  const canonical=value=>window.GlasgowResearch?.canonical?.(value)||String(value||'').toLowerCase();
  async function syncScope(){
    const serial=++scopeSerial,R=window.GlasgowResearch,context=R?.context();scopeBusy=true;scopeIds=new Set();
    params=new URLSearchParams(location.search);
    try{
      const ids=context&&['person','branch'].includes(context.kind)?await R.scopeIds(context):null;
      if(serial!==scopeSerial)return;
      scopeIds=ids;scopeLabel=ids ? context?.name || '' : '';
      const scope=document.querySelector('#records-scope');
      if(scope){scope.hidden=!scopeLabel;scope.textContent=scopeLabel?`Showing records for ${scopeLabel}.`:'';}
    }finally{if(serial===scopeSerial)scopeBusy=false;}
  }
  // Guide entries in /evidence/ (tools/evidence_labels.py): source quality keys, and the
  // record-link terms; any other record-link wording goes to that section's top.
  const QUALITY_ANCHORS=new Set(['original','derivative','secondary','tree_only','unknown']);
  const LINK_ANCHORS={'documented':'link-documented','probable':'link-probable','profile lead':'link-profile-lead','one-tree profile lead':'link-profile-lead','kin-inferred profile lead':'link-kin-inferred-profile-lead','kin-inferred one-tree profile lead':'link-kin-inferred-profile-lead','traditional':'link-traditional','estimated':'link-estimated'};
  function guideAnchor(value,kind){const key=String(value||'unknown');if(kind==='source')return QUALITY_ANCHORS.has(key)?'quality-'+key.replaceAll('_','-'):'';if(kind==='evidence')return LINK_ANCHORS[key.trim().toLowerCase()]||'record-links';return '';}
  function badge(value,kind='evidence'){const status=String(value||'unknown').replaceAll('_','-');const labels={unknown:kind==='evidence'?'Evidence unassessed':'Unclassified',derivative:'Index / transcription',tree_only:'Tree / profile only',candidate:'Possible source match',unresolved:'Citation needed',explicit:'Source cited',maintained_reading:'Maintained reading'};const text=esc(labels[value]||String(value||'unknown').replaceAll('_',' '));const anchor=guideAnchor(value,kind);return `<span class="evidence-badge evidence-${esc(status)}">${anchor?`<a class="ev-label-link" href="/evidence/#${anchor}">${text}</a>`:text}</span>`;}
  function pager(total){const pages=Math.ceil(total/pageSize);return pages<2?'':`<nav class="record-pagination" aria-label="Record result pages"><button type="button" data-record-page="${page-1}" ${page===0?'disabled':''}>Previous</button><span>Page ${page+1} of ${pages}</span><button type="button" data-record-page="${page+1}" ${page>=pages-1?'disabled':''}>Next</button></nav>`;}
  function updateUrl(){const next=new URLSearchParams();['person','branch','scope','country','fromPerson','fromName'].forEach(key=>{if(params.has(key))next.set(key,params.get(key));});Object.entries(controls).forEach(([key,control])=>{if(control?.value.trim())next.set(key==='query'?'q':key,control.value.trim());});if(page)next.set('page',page+1);history.replaceState(null,'',`${location.pathname}${next.size?`?${next}`:''}`);}
  const sourceCount = document.querySelector('#unified-source-count');
  const sourceResults = document.querySelector('#unified-source-results');
  const moreSources = document.querySelector('#more-source-results');
  let sourceRows, evidenceLabels, sourceError, sourceLimit = 6;
  let lastSourceFilter, sourceMatches, lastRecordFilter, recordMatches, searchTimer;

  async function loadReferences() {
    sourceError = false;
    sourceCount.textContent = 'Loading references…';
    const controller = new AbortController();
    const timeout = setTimeout(() => controller.abort(), 30000);
    try {
      const response = await fetch('/assets/sources/master-index.json', {signal: controller.signal, cache: 'no-cache'});
      if (!response.ok) throw Error('Reference index unavailable');
      const index = await response.json();
      lastSourceFilter = null;
      evidenceLabels = index.evidence;
      sourceRows = index.rows.map(row => {
        const people = (row.p || []).map(([name, href]) => [name, href?.split('/').pop()?.replace(/\.html$/, '') || '']);
        const places = normalise([...(row.pl || []), ...(row.co || [])].join(' '));
        const text = normalise([row.t, row.i, row.rf, row.cl, row.rt, row.pv, places,
          ...(row.n || []).flat(), ...people.flat(), ...(row.x || []).map(x => x[1])].join(' '));
        const href = row.hr || (row.i.startsWith('c-')
          ? '/sources/?id=' + encodeURIComponent(row.i) + '#source-list'
          : '/sources/' + encodeURIComponent(row.i) + '/');
        return {text, places, ids:people.map(p => canonical(p[1])), title:row.t,
          years:[row.y, ...(row.ys || [])].filter(Number.isFinite), evidence:row.a || 'c', href};
      });
    } catch {
      sourceError = true;
    } finally {
      clearTimeout(timeout);
    }
    render();
  }

  function renderReferences(terms, from, to) {
    if (!sourceResults) return;
    if (sourceError) {
      sourceCount.textContent = 'Reference index unavailable';
      sourceResults.innerHTML = '<button type="button" id="retry-references">Retry references</button>';
      sourceResults.firstElementChild.addEventListener('click', loadReferences);
      moreSources.hidden = true;
      return;
    }
    if (!sourceRows) return;
    const place = normalise(controls.place.value);
    const filter = JSON.stringify([terms, from, to, place, scopeSerial]);
    if (filter !== lastSourceFilter) {
      sourceLimit = 6;
      sourceMatches = sourceRows.filter(row =>
        (!scopeIds || row.ids.some(id => scopeIds.has(id))) &&
        ((from === null && to === null) || row.years.some(year =>
          (from === null || year >= from) && (to === null || year <= to))) &&
        row.places.includes(place) && terms.every(term => row.text.includes(term)));
      lastSourceFilter = filter;
    }
    const matches = sourceMatches;
    sourceCount.textContent = matches.length.toLocaleString();
    sourceResults.innerHTML = matches.length ? '<ul>' + matches.slice(0, sourceLimit).map(row =>
      '<li><a href="' + esc(row.href) + '">' + esc(row.title) + '</a> · ' +
      esc(evidenceLabels[row.evidence] || 'Citation only') + '</li>').join('') + '</ul>'
      : '<p>No collected reference matches this search.</p>';
    moreSources.hidden = matches.length <= sourceLimit;
  }
  moreSources?.addEventListener('click', () => { sourceLimit += 20; render(); });
  function render(){
    if(!loaded||scopeBusy)return;
    const country=selectedCountry(),regions=countryRegions[country];
    if(country&&country!=='other'&&!Object.hasOwn(countryRegions,country)){
      count.textContent='Unsupported country filter';
      const clear=new URL(location.href);clear.searchParams.delete('country');
      out.innerHTML=`<p class="notice">The country filter “${esc(params.get('country'))}” is not supported. <a href="${esc(clear.pathname+clear.search+clear.hash)}">Remove this filter</a>.</p>`;
      return;
    }
    const terms=normalise(controls.query.value).trim().split(/\s+/).filter(Boolean);
    let from=parseInt(controls.from.value,10),to=parseInt(controls.to.value,10);
    if(!Number.isFinite(from)) from=null;if(!Number.isFinite(to)) to=null;
    if(from!==null&&to!==null&&from>to){if(sourceResults){sourceResults.replaceChildren();sourceCount.textContent='Check year range';moreSources.hidden=true;}count.textContent='Start year must be before end year.';out.innerHTML='';return;}
    const place=controls.place?.value||'', placeQuery=normalise(place);
    const filter=JSON.stringify([terms,from,to,place,scopeSerial,country,controls.region.value,
      controls.category.value,controls.quality.value,controls.status.value,controls.sort?.value]);
    if(filter!==lastRecordFilter){
      recordMatches=records.filter(record=>{
        if(from!==null&&(record.filter_year===null||record.filter_year<from)) return false;
        if(to!==null&&(record.filter_year===null||record.filter_year>to)) return false;
        if(controls.region.value&&record.region!==controls.region.value) return false;
        if(country&&(regions?!regions.includes(record.region):country==='other'&&knownRegions.has(record.region))) return false;
        if(controls.category.value&&!String(record.record_category||'').includes(controls.category.value)) return false;
        if(controls.quality.value&&record.supporting_source_quality!==controls.quality.value) return false;
        if(controls.status.value&&record.supporting_source_status!==controls.status.value) return false;
        if(!recordMatchesScope(record,scopeIds,canonical)) return false;
        if(place){
          record._place??=normalise(record.record_location);
          if(!record._place.includes(placeQuery)&&!(record.place_url||'').includes('/places/'+place+'.html'))return false;
        }
        if(!terms.length)return true;
        record._text??=normalise([record.person,record.profile_ids,record.year,record.region,record.record_location,
          record.record_category,record.association,record.note,record.evidence,record.source_title,
          record.supporting_source_title].join(' '));
        return terms.every(term=>record._text.includes(term));
      }).sort((a,b)=>{
        if(controls.sort?.value==='name')return a.person.localeCompare(b.person);
        const ay=a.filter_year,by=b.filter_year;
        if(ay==null||by==null)return ay==null&&by==null?a.person.localeCompare(b.person):ay==null?1:-1;
        const date=ay-by;
        return controls.sort?.value==='date-desc'?-date:date||a.person.localeCompare(b.person);
      });
      lastRecordFilter=filter;
    }
    const found=recordMatches;
    renderReferences(terms, from, to);
    page=Math.min(page,Math.max(0,Math.ceil(found.length/pageSize)-1));
    const start=found.length?page*pageSize+1:0,end=Math.min((page+1)*pageSize,found.length);
    count.textContent=found.length?`${start.toLocaleString()}–${end.toLocaleString()} of ${found.length.toLocaleString()} record entries`:'No record matches those filters.';
    if(!found.length) window.dispatchEvent(new CustomEvent('catalogue:zero-results',{detail:{surface:'records',query:controls.query.value}}));
    const sortValue=controls.sort?.value||'date-asc';
    const head=`<table class="records-table"><thead><tr><th scope="col" class="rt-year" aria-sort="${sortValue==='date-asc'?'ascending':sortValue==='date-desc'?'descending':'none'}"><button type="button" data-record-sort="date">Year</button></th><th scope="col" class="rt-person" aria-sort="${sortValue==='name'?'ascending':'none'}"><button type="button" data-record-sort="name">Person</button></th><th scope="col" class="rt-type">Record type</th><th scope="col" class="rt-place">Place</th><th scope="col" class="rt-evidence">Evidence</th><th scope="col" class="rt-src">Source</th></tr></thead><tbody>`;
    const rows=found.slice(page*pageSize,(page+1)*pageSize).map(record=>{
      const place=record.place_url?`<a class="record-place" href="${esc(record.place_url)}">${esc(record.record_location||'Place not supplied')}</a>`:`<span class="record-place${record.record_location?'':' rt-dim'}">${esc(record.record_location||'—')}</span>`;
      const sourceUrl=record.supporting_source_url||record.source_url;
      const sourceTitle=record.supporting_source_title||record.source_title||'Source reference unavailable';
      const source=sourceUrl?`<a class="record-source" href="${esc(sourceUrl)}">${esc(sourceTitle)}</a>`:`<span class="record-source">${esc(sourceTitle)}</span>`;
      const reason=record.supporting_source_reason||record.source_status||'';
      return `<tr class="record-card record-result"><td class="rt-year record-date" data-label="Year">${esc(record.year||'Undated')}</td><td class="rt-person record-person" data-label="Person"><a href="/people/${encodeURIComponent(record.catalogue_id)}.html">${esc(record.person)}</a><span class="rt-assoc">${esc(record.association||'Recorded occurrence')}</span></td><td class="rt-type record-type" data-label="Type">${esc(record.record_category||'Other record')}</td><td class="rt-place" data-label="Place">${place}</td><td class="rt-evidence" data-label="Evidence"><div class="badge-row">${badge(record.evidence)}${badge(record.supporting_source_quality,'source')}${badge(record.supporting_source_status,'citation')}</div></td><td class="rt-src" data-label="Source"><details><summary>Details</summary>${record.note?`<p>${esc(record.note)}</p>`:''}<p>${source}</p>${reason?`<p>${esc(reason)}</p>`:''}</details></td></tr>`;
    }).join('');
    out.innerHTML=rows?head+rows+'</tbody></table>':'<p class="notice">No record matches those filters.</p>';
    out.querySelectorAll('[data-record-sort]').forEach(button=>button.addEventListener('click',()=>{if(!controls.sort)return;const k=button.dataset.recordSort;controls.sort.value=k==='name'?'name':(controls.sort.value==='date-asc'?'date-desc':'date-asc');page=0;render();}));
    out.insertAdjacentHTML('beforeend',pager(found.length));
    out.querySelectorAll('[data-record-page]').forEach(button=>button.addEventListener('click',()=>{page=Number(button.dataset.recordPage);render();count.scrollIntoView({block:'start'});}));
    updateUrl();
  }
  async function load(){
    loaded=false;count.textContent='Loading records…';out.innerHTML='';
    const controller=new AbortController(),timer=setTimeout(()=>controller.abort(),15000);
    const timed=promise=>Promise.race([promise,new Promise((_,reject)=>{
      if(controller.signal.aborted)reject(new DOMException('Timed out','AbortError'));
      else controller.signal.addEventListener('abort',()=>reject(new DOMException('Timed out','AbortError')),{once:true});
    })]);
    try{
      const R=window.GlasgowResearch;
      if(['person','branch'].some(key=>params.has(key))){
        if(!R)throw Error('The selected research scope could not be loaded.');
        await timed(R.ready);
        const context=R.context(),key=params.has('branch')?'branch':'person';
        if(!context||context.kind!==key||canonical(context.id)!==canonical(params.get(key)))throw Error('The selected research scope could not be found.');
      }
      await timed(syncScope());
      const response=await fetch(dataUrl,{signal:controller.signal});
      if(!response.ok)throw Error(`Record data could not be loaded (${response.status}).`);
      const data=await response.json();
      if(!Array.isArray(data))throw Error('Record data is malformed.');
      records=data;
      lastRecordFilter=null;
      loaded=true;render();
    }catch(error){
      count.textContent='Record search unavailable';
      out.innerHTML=`<p class="notice">${esc(error.name==='AbortError'?'Record data took too long to load.':error.message)} <button class="record-retry" type="button" id="record-retry">Retry</button></p>`;
      out.querySelector('#record-retry')?.addEventListener('click',load);
    }finally{clearTimeout(timer)}
  }
  document.addEventListener('glasgow:context',()=>{
    page=0;count.textContent='Updating record scope…';out.innerHTML='';
    const pending=syncScope(),serial=scopeSerial;
    pending.then(()=>{if(serial===scopeSerial)render();}).catch(error=>{if(serial!==scopeSerial)return;count.textContent='Record search unavailable';out.innerHTML=`<p class="notice">${esc(error.message)}</p>`;});
  });
  Object.values(controls).forEach(control=>{
    const select=control?.tagName==='SELECT';
    control?.addEventListener(select?'change':'input',()=>{
      clearTimeout(searchTimer);
      page=0;
      if(select)render();
      else searchTimer=setTimeout(render,100);
    });
  });
  reset?.addEventListener('click',()=>{clearTimeout(searchTimer);Object.values(controls).forEach(control=>{if(control)control.value='';});if(controls.sort)controls.sort.value='date-asc';page=0;render();controls.query.focus();});
  if (sourceResults) loadReferences();
  load();
})();
