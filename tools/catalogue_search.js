(()=>{
  const form=document.querySelector('#catalogue-search');
  if(!form) return;
  const panel=document.querySelector('#catalogue-search-panel');
  const advanced=document.querySelector('.catalogue-advanced');
  const out=document.querySelector('#catalogue-results');
  const count=document.querySelector('#catalogue-results-count');
  const clear=document.querySelector('#catalogue-search-clear');
  const viewResults=document.querySelector('#catalogue-view-results');
  const scriptUrl=document.currentScript&&document.currentScript.src;
  const indexUrl=new URL('../data/catalogue-search-fast.json?v=1',scriptUrl||window.location.href);
  const advancedUrl=new URL('../data/catalogue-search-advanced.json?v=1',scriptUrl||window.location.href);
  const mapPeopleUrl=new URL('../data/catalogue-map-people.json?v=1',scriptUrl||window.location.href);
  const areaUrl=new URL('../data/catalogue-areas.json?v=1',scriptUrl||window.location.href);
  const workerUrl=new URL('catalogue-worker.js?v=1',scriptUrl||window.location.href);
  // Geographic filters need the atlas. Plain location search remains available without it.
  const placeField=document.getElementById('catalogue-location');
  placeField.closest('label').insertAdjacentHTML('afterend',`
    <label><span>Match location</span><select id="catalogue-radius">
      <option value="">Text contains</option><option value="5">Within 5 km</option>
      <option value="10">Within 10 km</option><option value="25">Within 25 km</option><option value="50">Within 50 km</option>
    </select></label>
    <label><span>County / region</span><select id="catalogue-county"><option value="">Any county</option></select></label>
    <label><span>Civil parish</span><select id="catalogue-parish"><option value="">Any parish</option></select></label>
    <datalist id="catalogue-nearby-places"></datalist>`);
  const placeList=document.getElementById('catalogue-nearby-places');
  const placeNote=placeField.closest('.catalogue-filter-panel').querySelector('.catalogue-panel-note');
  const areaHint='Scotland and Ireland · Choose a mapped county or parish, or enter a mapped place and choose a distance. Distances use approximate points. Geography uses recorded places, not biography text.';
  placeNote.textContent=areaHint+' Separate excluded places with commas.';
  const ids={
    query:'catalogue-query',exact:'catalogue-exact-name',name:'catalogue-name',first:'catalogue-first-name',last:'catalogue-last-name',sibling:'catalogue-sibling-name',child:'catalogue-child-name',
    dateType:'catalogue-date-type',from:'catalogue-date-from',to:'catalogue-date-to',spouse:'catalogue-spouse-name',
    father:'catalogue-father-name',mother:'catalogue-mother-name',location:'catalogue-location',
    locationType:'catalogue-location-type',county:'catalogue-county',parish:'catalogue-parish',radius:'catalogue-radius',
    excludeDeath:'catalogue-death-exclude',region:'catalogue-region',cluster:'catalogue-cluster',
    recordType:'catalogue-record-type',sourceQuality:'catalogue-source-quality',
    changeRelationship:'catalogue-change-relationship',changeAction:'catalogue-change-action',changeConfidence:'catalogue-change-confidence',
    males:'catalogue-males-only',missingFather:'catalogue-missing-father',missingMother:'catalogue-missing-mother',
    missingProfile:'catalogue-missing-profile',needsUpdate:'catalogue-needs-wikitree-update',descendants:'catalogue-has-descendants',
    wives:'catalogue-women-married-glasgow',glasgowBirth:'catalogue-glasgow-at-birth',suffix:'catalogue-has-suffix'
  };
  const controls=Object.fromEntries(Object.entries(ids).map(([key,id])=>[key,document.getElementById(id)]));
  const lastScope=document.getElementById('catalogue-last-scope');
  const legacyGender=controls.males;
  let genderInputs=[...form.querySelectorAll('input[name="catalogue-gender"]')];
  if(legacyGender){const label=legacyGender.closest('label');if(label) label.outerHTML='<div class="catalogue-gender-toggle" aria-label="Gender" role="group"><span>Gender</span><label><input name="catalogue-gender" type="radio" value="male"><span>Male</span></label><label><input name="catalogue-gender" type="radio" value="female"><span>Female</span></label><label><input checked name="catalogue-gender" type="radio" value="both"><span>Both</span></label></div>';genderInputs=[...form.querySelectorAll('input[name="catalogue-gender"]')];}
  const selectedGender=()=>genderInputs.find(input=>input.checked)?.value||'both';
  const controlValue=control=>control?String(control.value||''):'';
  const textParams={q:'query',name:'name',first:'first',last:'last',sibling:'sibling',child:'child',dateType:'dateType',from:'from',to:'to',spouse:'spouse',father:'father',mother:'mother',locationType:'locationType',location:'location',county:'county',parish:'parish',radius:'radius',excludeLocation:'excludeDeath',region:'region',cluster:'cluster',recordType:'recordType',quality:'sourceQuality',changeRelationship:'changeRelationship',changeAction:'changeAction',changeConfidence:'changeConfidence'};
  const flagParams={exact:'exact',missingFather:'missingFather',missingMother:'missingMother',missingProfile:'missingProfile',needsUpdate:'needsUpdate',descendants:'descendants',wives:'wives',glasgowBirth:'glasgowBirth',suffix:'suffix'};
  // Search filters start expanded on desktop and mobile; visitors can collapse them.
  const normaliseLiteral=value=>String(value||'').normalize('NFD').replace(/[\u0300-\u036f]/g,'').toLowerCase().replace(/[^a-z0-9]+/g,' ').replace(/\s+/g,' ').trim();
  const normalise=value=>normaliseLiteral(value).replace(/\b(?:glasco|glascow|glasgo|glascoe|glassco|glassgow|glasow|glasoe|glassgo|glasko)\b/g,'glasgow');
  function catalogueQuery(value,exact){
    // A copied profile ID is literal. A space-separated surname and year remain free text.
    const raw=value.trim();
    const profileId=/^\p{L}[\p{L}\p{M}.'’_-]*-\d+$/u.test(raw)?raw.toLowerCase():'';
    const phrase=(exact?normaliseLiteral:normalise)(raw);
    return {profileId,phrase,exact,query:profileId?[]:phrase.split(' ').filter(Boolean)};
  }
  const canonicalMarriageSurname=value=>{
    const surname=normaliseLiteral(value),key=surname.replace(/[^a-z]/g,'');
    if(new Set(['unknown','notknown','detailswithheld','withheld','private','living']).has(key)) return '';
    return new Set(['cunningham','cuningham','cunninghame','cuninghame','cunyngham','cunynghame','conyngham','conynghame']).has(key)?'cunningham':surname;
  };
  const relationBirthSurname=relation=>{
    const id=String(relation.id||''),profile=id.match(/^(.+)-\d+$/);
    if(profile) return canonicalMarriageSurname(profile[1].replace(/_/g,' '));
    const name=String(relation.name||''),birth=name.match(/\(([^)]+)\)/);
    return canonicalMarriageSurname(birth?birth[1]:(name.split(/\s+/).pop()||''));
  };
  const normaliseDeath=value=>normalise(value).replace(/\bunited states of america\b|\bu s a\b|\busa\b/g,'united states');
  const relationText=relations=>(relations||[]).map(relation=>relation.name||relation.id||'').join(' ');
  const changeBand=change=>change.confidence_band||change.probability?.band||({proved:'confident',documented:'confident',certain:'confident',confirmed:'confident',strongly_supported:'confident',confident:'confident',dna_confirmed:'confident',probable:'probable',possible:'possible',uncertain:'uncertain',guess:'uncertain'})[String(change.status||change.after||'').toLowerCase().replaceAll('-','_')]||'unrated';
  const relationshipChanges=person=>!person.needs_wikitree_update?[]:(Array.isArray(person.wikitree_update_relationship_changes)?person.wikitree_update_relationship_changes:[]).map(change=>({...change,action:({upgrade:'regrade',confidence:'regrade'})[change.action]||change.action,relationship:({son:'child',daughter:'child',brother:'sibling',sister:'sibling'})[change.relationship]||change.relationship,confidence_band:changeBand(change)})).filter(c=>['add','replace','regrade'].includes(c.action)&&['father','mother','spouse','child','sibling'].includes(c.relationship));
  const probabilityText=rating=>rating?.value!=null?`${Math.round(rating.value*100)}%`:rating?'Not individually rated':'';
  const changePriority=change=>{
    const rank=({confident:4,probable:3,possible:2,uncertain:1,unrated:0})[changeBand(change)]||0;
    const point=change.probability?.value!=null?Math.round(change.probability.value*100):0;
    const added=['add','replace'].includes(change.action);
    return (added?(change.relationship==='father'?(4+rank)*1000000:3000000+rank*100000):1000000+rank*100000)+point*1000;
  };
  const esc=value=>String(value==null?'':value).replace(/[&<>"]/g,char=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[char]));
  const personUrl=person=>new URL(`${encodeURIComponent(person.id)}.html`,scriptUrl||window.location.href).href;
  const profileButton=(site,id,state,status,title)=>{
    const isWiki=site==='wikitree',name=isWiki?'WikiTree':'FamilySearch';
    const url=isWiki?`https://www.wikitree.com/wiki/${encodeURIComponent(id)}`:`https://www.familysearch.org/tree/person/details/${encodeURIComponent(id)}`;
    return `<a class="catalogue-profile-button catalogue-profile-${state}${isWiki?'':' catalogue-familysearch'}" href="${url}" target="_blank" rel="noopener noreferrer" title="${esc(title)}" aria-label="${esc(name+': '+id+' — '+status)}"><img src="/people/link-icons/${site}.${isWiki?'ico':'png'}" width="16" height="16" alt="" loading="lazy"><span><b>${esc(id)}</b><span class="catalogue-profile-status">${esc(status)}</span></span></a>`;
  };
  const familysearchLinks=person=>(person.familysearch_links||[]).map(match=>profileButton('familysearch',match.id,'unknown','Sync unverified',`${match.confidence==='high'?'Matched FamilySearch profile':'Probable FamilySearch match'}. Sync has not been verified.`)).join('');
  const wikiLinks=person=>(person.profile_ids||[]).map(id=>profileButton('wikitree',id,person.needs_wikitree_update?'pending':'unknown',person.needs_wikitree_update?`Needs update (${Number(person.wikitree_update_significance)||0})`:'No update queued',person.needs_wikitree_update?'Local research has a pending WikiTree update.':'No WikiTree update is queued; sync has not been verified.')).join('')+(person.profile_ids?.length?'':'No profile yet')+familysearchLinks(person);
  const relationConfidence=relation=>{
    const treeFallback={'5':'non_biological','10':'uncertain','20':'confident','30':'dna_confirmed'};
    const allowed=new Set(['proved','strongly_supported','probable','possible','disputed','contradicted','dna_confirmed','confident','uncertain','non_biological','unmarked']);
    let key=relation.certainty||treeFallback[String(relation.data_status||'')]||'unmarked';
    if(!allowed.has(key)) key='unmarked';
    // Canonical wording: tools/evidence_labels.py (explained at /evidence/).
    const labels={proved:'Documented',strongly_supported:'Strongly supported',probable:'Probable',possible:'Possible',disputed:'Disputed',contradicted:'Contradicted',dna_confirmed:'Tree-marked DNA confirmed',confident:'Tree-marked confident',uncertain:'Uncertain',non_biological:'Tree-marked non-biological',unmarked:'Unassessed'};
    return {key,label:labels[key],title:relation.certainty_label||labels[key]};
  };
  const relationHtml=(relations,showConfidence=false,pendingIds=[])=>{
    const values=(relations||[]).filter(relation=>relation.name||relation.id);
    if(!values.length) return '—';
    return values.map(relation=>{
      const id=relation.id||'';
      const name=relation.name||id;
      const confidence=relationConfidence(relation);
      const compact=confidence.key==='confident';
      // The label links to its entry in the evidence guide (/evidence/#state-<key>).
      const guideUrl=`/evidence/#state-${confidence.key.replaceAll('_','-')}`;
      const confidenceHtml=showConfidence&&!pendingIds.some(p=>String(p).toLowerCase()===String(id).toLowerCase())?`<span class="catalogue-relation-status confidence-${confidence.key}" title="${esc(confidence.title)}" > <a class="ev-label-link" href="${guideUrl}">${compact?'<span aria-hidden="true">✓</span><span class="sr-only">'+esc(confidence.label)+'</span>':esc(confidence.label)}</a>${relation.probability?` <small class="catalogue-probability" title="Individual probability estimate; see the evidence guide">${esc(probabilityText(relation.probability))}</small>`:''}</span>`:'';
      const classes=`catalogue-relation${showConfidence?` catalogue-parent confidence-${confidence.key}`:''}`;
      if(!id) return `<span class="${classes}">${esc(name)} ${confidenceHtml}</span>`;
      if(id.startsWith('record-')){
        const href=String(relation.url||'');
        const shown=href.startsWith('/')&&!href.startsWith('//')?`<a href="${esc(href)}">${esc(name)}</a>`:esc(name);
        return `<span class="${classes}">${shown} ${confidenceHtml}</span>`;
      }
      const idLabel=normalise(name)!==normalise(id)?`<small>${esc(id)}</small>`:'';
      return `<span class="${classes}"><a href="https://www.wikitree.com/wiki/${encodeURIComponent(id)}" target="_blank" rel="noopener noreferrer">${esc(name)}</a> ${confidenceHtml}${idLabel}</span>`;
    }).join('');
  };
  const fieldConfidence=(person,field)=>{
    const key=person.field_statuses?.[field]||'unmarked';
    const labels={certain:'Tree-marked certain',uncertain:'Uncertain',estimated:'Estimated',before:'Before this date',after:'After this date',disputed:'Disputed',contradicted:'Contradicted',unmarked:'Unassessed'};
    return {key:labels[key]?key:'unmarked',label:labels[key]||labels.unmarked};
  };
  const fieldAttributes=(person,field)=>{
    if(!person[field]) return ` data-field="${field}"`;
    const confidence=fieldConfidence(person,field);
    return ` data-field="${field}" class="catalogue-status-cell confidence-${confidence.key}" title="${esc(confidence.label)}"`;
  };
  const fieldHtml=(person,field)=>{
    const value=esc(person[field]||'—');
    return person[field]?`${value}<span class="sr-only"> · ${esc(fieldConfidence(person,field).label)}</span>`:value;
  };
  let people=[];
  let loadPromise;
  let renderNumber=0;
  let sortMode='relevance';
  let legacyNameFilter='';
  let legacyFirstFilter='';
  let legacyLastFilter='';
  let groupLocations=false;
  let groupFamilies=false;
  let groupOneTree=false;
  let mapExpanded=false,mapSplit='parish',mapRegion='';
  let showProfiles=false;
  let birthSurnameOnly='',marriageSurnameOnly='';
  let locationGroupSort='geography';
  let familyGroupSort='name:asc';
  const expandedGroups=new Set();
  const collapsedTreePeople=new Set();
  const expandedTreePeople=new Set();
  let treeAncestorDepth='0';
  let treeDescendantDepth='0';
  const treeMobile=window.matchMedia('(max-width: 650px)').matches;
  let treeExpansionDepth=treeMobile?'1':'2';
  let treeEvidenceMode='all';
  let treeFocusId='';
  let treeCompact=treeMobile;
  let treeMatchCursor=-1;
  let treePathMode=false;
  let treeParentPreference='strongest';
  let treeOverlay='none';
  let treeTimeline=false;
  let treeRenderLimit=600;
  const treeFocusHistory=[];
  let storedTreePins=[];try{storedTreePins=JSON.parse(localStorage.getItem('glasgow-tree-pins')||'[]');}catch(_error){}
  const treePinnedPeople=new Set(Array.isArray(storedTreePins)?storedTreePins:[]);
  let treePathCache={key:'',ids:null};
  let locationLevel='3';
  let catalogueMapDataPromise;
  let catalogueMapResizeObserver=null;
  function disconnectCatalogueMap(){
    if(catalogueMapResizeObserver){catalogueMapResizeObserver.disconnect();catalogueMapResizeObserver=null;}
  }
  // Pagination (ungrouped results) and history: committed actions push a
  // history entry; typing only replaces the current one.
  const pageSizes=[25,50,100,250];
  let page=1,perPage=50,pendingPush=false,autoBrowseSort=false;
  let timer;
  let restoreResultsAnchor=location.hash==='#catalogue-results';

  function setStatus(text,state='ready'){
    count.textContent=text;
    count.dataset.state=state;
  }
  // Keep the year controls mounted while filtering replaces the map and table.
  const resultsArea=document.createElement('div');
  resultsArea.className='catalogue-results-area';
  out.before(resultsArea);
  resultsArea.innerHTML=`<div class="catalogue-years" role="group" aria-label="Year range">
    <select aria-label="Year range applies to"><option value="birth">Birth years</option><option value="death">Death years</option><option value="">Any record</option></select>
    <div class="catalogue-year-track">
      <div class="catalogue-year-rail" aria-hidden="true"></div>
      <div class="catalogue-year-grip">
        <input type="range" aria-label="Earliest year">
        <span>From</span><input type="number" aria-label="Start year" placeholder="Any" inputmode="numeric">
      </div>
      <div class="catalogue-year-grip">
        <input type="range" aria-label="Latest year">
        <span>To</span><input type="number" aria-label="End year" placeholder="Any" inputmode="numeric">
      </div>
    </div>
    <button type="button" aria-label="Reset year range">Reset</button>
  </div>`;
  resultsArea.append(out);
  const yearsBar=resultsArea.firstElementChild,yearScope=yearsBar.querySelector('select');
  const track=yearsBar.querySelector('.catalogue-year-track');
  const grips=[...track.querySelectorAll('.catalogue-year-grip')];
  const handles=[...track.querySelectorAll('input[type=range]')],years=[...yearsBar.querySelectorAll('input[type=number]')];
  const dateFields=[controls.from,controls.to];
  const resetYears=yearsBar.querySelector('button');
  for(const field of years){field.min=controls.from.min;field.max=controls.to.max}
  function syncYears(){
    let [start,end]=dateFields.map(field=>field.valueAsNumber);
    if(start>end)[start,end]=[end,start];
    const empty=!Number.isFinite(start)&&!Number.isFinite(end);
    yearScope.value=controls.dateType.value||(empty?'birth':'');
    resetYears.disabled=empty;
    // Include dates typed outside the usual catalogue span.
    const min=Math.min(1200,start||1200),max=Math.max(2050,end||2050);
    handles.forEach((handle,i)=>{
      handle.min=min;handle.max=max;
      showYear(i,i?end:start);
    });
  }
  function showYear(i,value){
    const handle=handles[i],bounded=Number.isFinite(value);
    handle.value=bounded?value:i?handle.max:handle.min;
    handle.setAttribute('aria-valuetext',bounded?String(value):i?'No end year':'No start year');
    years[i].value=bounded?value:'';
    const fraction=(handle.valueAsNumber-handle.min)/(handle.max-handle.min);
    track.style.setProperty(i?'--end':'--start',100*fraction+'%');
  }
  function keepMapRegion(){
    // A slider change should also retain the region initially chosen by the map.
    if(mapExpanded&&!mapRegion)mapRegion=out.querySelector('[data-region][aria-pressed=true]')?.dataset.region||'';
  }
  function applyYears(){
    keepMapRegion();
    controls.dateType.value=yearScope.value;
    controls.from.value=years[0].value;
    controls.to.value=years[1].value;
    schedule();
  }
  function limitYear(i,value){
    const other=handles[1-i].valueAsNumber;
    return i?Math.max(other,value):Math.min(other,value);
  }
  handles.forEach((handle,i)=>{
    handle.addEventListener('input',()=>{
      showYear(i,limitYear(i,handle.valueAsNumber));
      applyYears();
    });
    const field=years[i];
    field.addEventListener('change',()=>{
      if(!field.checkValidity()){syncYears();return}
      if(field.value)showYear(i,limitYear(i,field.valueAsNumber));
      applyYears();
    });
    field.addEventListener('keydown',e=>{if(e.key==='Enter')field.blur()});
  });
  // The entire labelled grip is draggable. A tap on the number edits it.
  // Update the labels while dragging and refilter once on release.
  let drag=null;
  track.addEventListener('pointerdown',e=>{
    if(drag||e.button!==0)return;
    const i=grips.indexOf(e.target.closest('.catalogue-year-grip'));
    if(i<0||e.target===document.activeElement&&e.target===years[i])return;
    e.preventDefault();
    if(document.activeElement!==document.body)document.activeElement.blur();
    const handle=handles[i];
    drag={id:e.pointerId,i,x:e.clientX,value:handle.valueAsNumber,
      ratio:(handle.max-handle.min)/track.clientWidth,edit:e.target===years[i]};
    track.setPointerCapture(e.pointerId);
  });
  track.addEventListener('pointermove',e=>{
    if(!drag||e.pointerId!==drag.id)return;
    if(e.buttons===0){endDrag(e);return}
    const {i,x,value,ratio}=drag;
    if(!drag.moved&&Math.abs(e.clientX-x)<3)return;
    drag.moved=true;
    grips[i].classList.add('dragging');
    const next=Math.round(value+(e.clientX-x)*ratio);
    const handle=handles[i];
    showYear(i,limitYear(i,Math.max(handle.min,Math.min(handle.max,next))));
  });
  function endDrag(e){
    if(!drag||drag.id!==e.pointerId)return;
    const {i,moved,edit}=drag;
    drag=null;
    grips[i].classList.remove('dragging');
    if(e.type==='pointercancel'){syncYears();return}
    // Capture may end before pointerup, especially when released outside the grip.
    if(moved)applyYears();
    else if(edit){years[i].focus({preventScroll:true});years[i].select()}
    else handles[i].focus({preventScroll:true});
  }
  track.addEventListener('pointerup',endDrag);
  track.addEventListener('lostpointercapture',endDrag);
  track.addEventListener('pointercancel',endDrag);
  yearScope.addEventListener('change',applyYears);
  resetYears.addEventListener('click',()=>{
    keepMapRegion();
    controls.dateType.value=controls.from.value=controls.to.value='';
    schedule();
  });
  function hasActiveFilter(){
    return legacyNameFilter||legacyFirstFilter||legacyLastFilter||birthSurnameOnly||marriageSurnameOnly||selectedGender()!=='both'||Object.entries(controls).some(([key,control])=>control&&key!=='males'&&(control.type==='checkbox'?control.checked:Boolean(control.value.trim())));
  }
  function updateClear(){
    syncYears();
    if(controls.radius.value)placeField.setAttribute('list',placeList.id);
    else placeField.removeAttribute('list');
    clear.disabled=!hasActiveFilter();
    refreshFilterUi();
  }
  // Keep the initial filters and the detail-file order in lockstep.
  const defaultBirthYear=1451;
  function prepare(source){
    const parentGroups=new Map();
    source.forEach(person=>{
      const relations=[relationText(person.spouses),relationText(person.father),relationText(person.mother),relationText(person.children)];
      const identity=[person.name,...(person.profile_ids||[]),...(person.first_names||[]),
        ...(person.last_names_at_birth||[]),...(person.last_names_current||[]),...(person.suffixes||[])];
      person._search=normalise([
        person.name,...(person.profile_ids||[]),...(person.first_names||[]),...(person.last_names_at_birth||[]),
        ...(person.last_names_current||[]),...(person.suffixes||[]),person.birth,person.death,person.birth_location,
        person.death_location,...(person.locations||[]),...(person.location_aliases||[]),...(person.regions||[]),
        ...(person.recorded_in||[]),person.cluster,...(person.clusters||[]),...(person.evidence_terms||[]),person.wikitree_update_summary,
        ...((person.family_roots||[]).flatMap(root=>[root.name,root.id])),...relations
      ].join(' '));
      person._identity=normalise(identity.join(' '));
      person._identityExact=normaliseLiteral(identity.join(' '));
      person._identityExactTokens=new Set(person._identityExact.split(' ').filter(Boolean));
      person._name=normalise(person.name);
      person._nameExact=normaliseLiteral(person.name);
      person._first=normalise((person.first_names||[]).join(' ')||person.name);
      person._last=normalise([...(person.last_names_at_birth||[]),...(person.last_names_current||[])].join(' ')||person.name);
      person._lastBirth=normalise((person.last_names_at_birth||[]).join(' '));
      person._lastCurrent=normalise((person.last_names_current||[]).join(' '));
      person._birthLastNames=(person.last_names_at_birth||[]).map(normalise).filter(Boolean);
      person._marriageSurnames=(person.spouses||[]).map(relationBirthSurname).filter(Boolean);
      person._firstExact=normaliseLiteral((person.first_names||[]).join(' ')||person.name);
      person._lastExact=normaliseLiteral([...(person.last_names_at_birth||[]),...(person.last_names_current||[])].join(' ')||person.name);
      person._relations={spouse:normalise(relations[0]),father:normalise(relations[1]),mother:normalise(relations[2])};
      person._nameFilter=normalise([...(person.first_names||[]),...(person.last_names_at_birth||[]),...(person.last_names_current||[])].join(' '));
      person._children=normalise(relationText(person.children));
      person._parentIds=[...(person.father||[]),...(person.mother||[])].map(relation=>normaliseLiteral(relation.id)).filter(Boolean);
      person._parentIds.forEach(parentId=>{if(!parentGroups.has(parentId)) parentGroups.set(parentId,[]);parentGroups.get(parentId).push(person);});
      person._recordLocation=normaliseDeath([...(person.locations||[]),...(person.location_aliases||[]),...(person.regions||[])].join(' '));
      person._birthLocation=normaliseDeath(person.birth_location);
      person._deathLocation=normaliseDeath(person.death_location);
      person._marriageLocation=normaliseDeath([...(person.marriage_locations||[]),...(person.spouses||[]).map(spouse=>spouse.marriage_location)].join(' '));
      person._biography=normaliseDeath(person.biography_text);
      person._location=[person._recordLocation,person._birthLocation,person._deathLocation,person._marriageLocation,person._biography].join(' ');
      person._regions=normalise((person.regions||[]).join(' '));
      person._clusters=normalise((person.clusters||[]).join(' '));
      person._recordTypes=normalise((person.record_types||[]).join(' '));
      person._qualities=normalise((person.source_qualities||[]).join(' '));
    });
    source.forEach(person=>{const siblings=new Map();person._parentIds.forEach(parentId=>(parentGroups.get(parentId)||[]).forEach(sibling=>{if(sibling!==person) siblings.set(sibling.id,sibling);}));person._siblings=normalise([...siblings.values()].flatMap(sibling=>[sibling.name,...(sibling.last_names_current||[]),...(sibling.last_names_at_birth||[])].join(' ')));});
    return source;
  }
  let searchWorker=null,workerSequence=0;
  const workerJobs=new Map(),detailCache=new Map();
  let workerPeople,treeData;
  function stopWorker(){
    searchWorker?.terminate();
    searchWorker=null;
    if(workerPeople){
      // The worker sends lightweight rows that cannot run the fallback predicate.
      workerPeople=treeData=loadPromise=null;
    }
    for(const job of workerJobs.values()){
      clearTimeout(job.timer);
      job.reject(Error('Search worker unavailable'));
    }
    workerJobs.clear();
  }
  function workerRequest(type,payload={}){
    return new Promise((resolve,reject)=>{
      if(!searchWorker){
        searchWorker=new Worker(workerUrl);
        searchWorker.onmessage=({data})=>{
          const job=workerJobs.get(data.id);
          if(!job)return;
          clearTimeout(job.timer);
          workerJobs.delete(data.id);
          if(data.error)job.reject(Error(data.error));
          else job.resolve(data.result);
        };
        searchWorker.onerror=stopWorker;
      }
      const id=++workerSequence;
      const timer=setTimeout(()=>{
        workerJobs.delete(id);
        reject(Error('Search timed out. Please retry.'));
      },15000);
      workerJobs.set(id,{resolve,reject,timer});
      try{searchWorker.postMessage({id,type,...payload})}
      catch(error){clearTimeout(timer);workerJobs.delete(id);reject(error)}
    });
  }
  function unpackSearch(value,strings){if(typeof value==='number'&&value<0)return strings[-value-1];if(Array.isArray(value))return value.map(x=>unpackSearch(x,strings));if(value&&typeof value==='object'){if('number'in value)return value.number;return Object.fromEntries(Object.entries(value).map(([k,v])=>[k,unpackSearch(v,strings)]))}return value}
  async function preparedPeople(useWorker=true){
    if(useWorker&&typeof Worker!=='undefined'){
      try{return await workerRequest('load',{url:indexUrl.href,advancedUrl:advancedUrl.href})}
      catch{stopWorker()}
    }
    const response=await fetch(indexUrl);if(!response.ok)throw Error(`Search index returned ${response.status}`);
    const payload=await response.json();if(payload.schema_version!==1||!Array.isArray(payload.rows))throw Error('Invalid search index');
    const records=payload.rows.map(row=>{const p=Object.fromEntries(payload.fields.map((k,i)=>[k,unpackSearch(row[i],payload.strings)]));p._identityExactTokens=new Set(p._identityExactTokens);p._sortValues=Object.fromEntries(payload.sort_keys.map((k,i)=>[k,p._sortValues[i]]));p._search='';return p});
    for(const [word,deltas]of Object.entries(payload.search)){let i=0;for(const delta of deltas){i+=delta;records[i]._search+=word+' '}}
    const extra=await fetch(advancedUrl);if(!extra.ok)throw Error('Advanced search unavailable');(await extra.json()).forEach((row,i)=>Object.assign(records[i],row));return records;
  }
  async function fetchDetails(url){
    const response=await fetch(url);
    if(!response.ok)throw Error('Person details unavailable');
    const rows=await response.json();
    return new Map(rows.map(row=>[row.id,row]));
  }
  function detailsFor(url){
    if(!detailCache.has(url)){
      detailCache.set(url,fetchDetails(url).catch(error=>{detailCache.delete(url);throw error}));
    }
    return detailCache.get(url);
  }
  async function hydrateDetails(rows,stillNeeded){
    const pending=new Map();
    for(const row of rows){
      if(!row._detailShard||row._hydrated)continue;
      if(!pending.has(row._detailShard))pending.set(row._detailShard,[]);
      pending.get(row._detailShard).push(row);
    }
    // A whole-tree view can span every file. Limit simultaneous requests.
    const files=pending.entries();
    async function hydrateNext(){
      for(const [url,people] of files){
        // Let shared in-flight requests finish, but stop fetching for superseded views.
        if(!stillNeeded())return;
        const details=await detailsFor(url);
        for(const person of people){
          const data=details.get(person.id);
          if(!data)throw Error('Missing person details');
          Object.assign(person,data);
          person._hydrated=true;
        }
      }
    }
    await Promise.all(Array.from({length:Math.min(6,pending.size)},hydrateNext));
  }
  async function geographicRows(rows,url,stillNeeded){
    // The geographic files cost about 10–15 ordinary detail files. Reuse cached details
    // for small searches and keep partial map data out of the full profile cache.
    const missing=new Set();
    for(const row of rows){
      if(!row._hydrated&&row._detailShard&&!detailCache.has(row._detailShard))missing.add(row._detailShard);
    }
    if(detailCache.has(url)||missing.size>15){
      try{
        const index=await detailsFor(url);
        const selected=rows.map(row=>index.get(row.id));
        if(selected.every(Boolean))return selected;
      }catch{
        // A previous release can still supply the full detail files.
      }
    }
    await hydrateDetails(rows,stillNeeded);
    return rows;
  }
  function loadPeople(useWorker=true){
    if(loadPromise) return loadPromise;
    setStatus('Loading searchable index…','busy');
    panel.setAttribute('aria-busy','true');
    form.classList.add('is-loading');
    loadPromise=(async()=>{
      const embedded=Array.isArray(window.glasgowPeopleIndex)?window.glasgowPeopleIndex:null;
      if(embedded) return prepare(embedded);
      return preparedPeople(useWorker);
    })().then(data=>{
      people=data;
      workerPeople=searchWorker?new Map(data.map(p=>[p.id,p])):null;
      treeData=null;
      panel.setAttribute('aria-busy','false');
      form.classList.remove('is-loading');
      return data;
    }).catch(error=>{
      panel.setAttribute('aria-busy','false');
      form.classList.remove('is-loading');
      setStatus('Search unavailable','error');
      out.innerHTML=`<p class="notice"><strong>The catalogue search could not load.</strong><br>${esc(error.message)}. Try refreshing the page.</p>`;
      loadPromise=null;
      throw error;
    });
    return loadPromise;
  }
  function criteria(){
    let from=parseInt(controls.from.value,10),to=parseInt(controls.to.value,10);
    if(!Number.isFinite(from)) from=null;
    if(!Number.isFinite(to)) to=null;
    if(from!==null&&to!==null&&from>to) [from,to]=[to,from];
    return {
      ...catalogueQuery(controls.query.value,controls.exact.checked),
      name:normalise(controlValue(controls.name)||legacyNameFilter),first:normalise(controlValue(controls.first)||legacyFirstFilter),last:normalise(controlValue(controls.last)||legacyLastFilter),lastScope:lastScope?lastScope.value:'',sibling:normalise(controlValue(controls.sibling)),child:normalise(controlValue(controls.child)),
      birthSurname:normalise(birthSurnameOnly),
      spouse:marriageSurnameOnly?'':normalise(controls.spouse.value),marriageSurname:canonicalMarriageSurname(marriageSurnameOnly),father:normalise(controls.father.value),mother:normalise(controls.mother.value),
      dateType:controls.dateType.value,locationType:controls.locationType.value,
      location:normaliseDeath(controls.location.value),region:normalise(controls.region.value),cluster:normalise(controls.cluster.value),
      recordType:normalise(controls.recordType.value),sourceQuality:normalise(controls.sourceQuality.value),
      changeRelationship:controlValue(controls.changeRelationship),changeAction:controlValue(controls.changeAction),changeConfidence:controlValue(controls.changeConfidence),
      excluded:String(controls.excludeDeath.value||'').split(/[,;]+/).map(normaliseDeath).map(term=>/^(?:us|america)$/.test(term)?'united states':term).filter(Boolean),from,to
    };
  }
  function matches(person,filters){
    if(filters.profileId&&person.id.toLowerCase()!==filters.profileId&&
        !(person.profile_ids||[]).some(id=>id.toLowerCase()===filters.profileId))return false;
    if((filters.changeRelationship||filters.changeAction||filters.changeConfidence)&&!relationshipChanges(person).some(c=>(!filters.changeRelationship||c.relationship===filters.changeRelationship)&&(!filters.changeAction||(filters.changeAction==='topology'?['add','replace'].includes(c.action):c.action===filters.changeAction))&&(!filters.changeConfidence||c.confidence_band===filters.changeConfidence))) return false;
    if(filters.exact){
      if(filters.query.some(term=>!person._identityExactTokens.has(term))) return false;
    }else if(filters.query.some(term=>!person._search.includes(term))) return false;
    if(filters.name&&!filters.name.split(' ').every(term=>person._nameFilter.includes(term))) return false;
    if(filters.first&&!filters.first.split(' ').every(term=>person._first.includes(term))) return false;
    if(filters.last){
      // Surname scope is additive: unset ('') keeps the original birth-or-current match.
      const surnames=filters.lastScope==='birth'?person._lastBirth:filters.lastScope==='current'?person._lastCurrent:person._last;
      if(!filters.last.split(' ').every(term=>surnames.includes(term))) return false;
    }
    if(filters.sibling&&!filters.sibling.split(' ').every(term=>person._siblings.includes(term))) return false;
    if(filters.child&&!filters.child.split(' ').every(term=>person._children.includes(term))) return false;
    if(filters.birthSurname&&!person._birthLastNames.includes(filters.birthSurname)) return false;
    if(filters.spouse&&!person._relations.spouse.includes(filters.spouse)) return false;
    if(filters.marriageSurname&&(!person._birthLastNames.includes('glasgow')||!person._marriageSurnames.includes(filters.marriageSurname))) return false;
    if(filters.father&&!person._relations.father.includes(filters.father)) return false;
    if(filters.mother&&!person._relations.mother.includes(filters.mother)) return false;
    const locationText=({birth:person._birthLocation,death:person._deathLocation,marriage:person._marriageLocation,bio:person._biography,record:person._recordLocation})[filters.locationType]??person._location;
    if(filters.location&&!locationText.includes(filters.location)) return false;
    if(filters.region&&!person._regions.includes(filters.region)) return false;
    if(filters.cluster&&!person._clusters.includes(filters.cluster)) return false;
    if(filters.recordType&&!person._recordTypes.includes(filters.recordType)) return false;
    if(filters.sourceQuality&&!person._qualities.includes(filters.sourceQuality)) return false;
    if(filters.excluded.some(term=>locationText.includes(term))) return false;
    const dateYears=filters.dateType==='birth'?[person.birth_year]:filters.dateType==='death'?[person.death_year]:(person.date_years||[]);
    if((filters.from!==null||filters.to!==null)&&!dateYears.some(year=>Number.isFinite(year)&&(filters.from===null||year>=filters.from)&&(filters.to===null||year<=filters.to))) return false;
    if(selectedGender()!=='both'&&String(person.gender).toLowerCase()!==selectedGender()) return false;
    if(controls.missingFather.checked&&!person.missing_father) return false;
    if(controls.missingMother.checked&&!person.missing_mother) return false;
    if(controls.missingProfile.checked&&!person.missing_profile) return false;
    if(controls.needsUpdate.checked&&!person.needs_wikitree_update) return false;
    if(controls.descendants.checked&&!(person.descendants>0)) return false;
    if(controls.wives.checked&&!person.woman_married_glasgow) return false;
    if(controls.glasgowBirth.checked&&!person._birthLastNames.includes('glasgow')) return false;
    if(controls.suffix.checked&&!person.has_suffix) return false;
    return true;
  }
  function relevance(person,filters){
    if(!filters.query.length) return 0;
    let scores=relevanceScores.get(filters);
    if(!scores)relevanceScores.set(filters,scores=new Map());
    if(scores.has(person))return scores.get(person);
    let score=0;
    const profileIds=(filters.exact?normaliseLiteral:normalise)((person.profile_ids||[]).join(' '));
    if(profileIds===filters.phrase) score+=180;
    const identity=filters.exact?person._identityExact:person._identity;
    const name=filters.exact?person._nameExact:person._name;
    const first=filters.exact?person._firstExact:person._first;
    const last=filters.exact?person._lastExact:person._last;
    if(name===filters.phrase) score+=120;
    else if(name.includes(filters.phrase)) score+=70;
    filters.query.forEach(term=>{
      const numeric=/^\d{3,4}$/.test(term);
      if(identity.includes(term)) score+=numeric?8:24;
      if(first.includes(term)||last.includes(term)) score+=10;
      if(numeric){
        const year=Number(term);
        if(String(person.birth||'').includes(term)) score+=48;
        else if(String(person.death||'').includes(term)) score+=18;
        else if((person.date_years||[]).includes(year)) score+=10;
      }
      if(person._relations.spouse.includes(term)||person._relations.father.includes(term)||person._relations.mother.includes(term)) score+=12;
      if(person._location.includes(term)) score+=8;
      if(person._clusters.includes(term)) score+=4;
    });
    score+=Math.min(Number(person.record_count)||0,6);
    if(person.has_original_record) score+=4;
    if(person.has_profile) score+=1;
    scores.set(person,score);
    return score;
  }
  function relationSurname(relations){
    return (relations||[]).map(relation=>{
      const name=relation.name||relation.id||'';
      const birthSurname=name.match(/\(([^)]+)\)/);
      return normalise(birthSurname?birthSurname[1]:(name.split(/\s+/).pop()||''));
    }).filter(Boolean).sort()[0]||'';
  }
  function sortValue(person,key){
    if(person._sortValues&&key in person._sortValues)return person._sortValues[key];
    if(key==='name') return person._name;
    if(key==='birth'||key==='death'){
      const text=String(person[key]||'');
      const year=text.match(/\b\d{4}\b/);
      return year?`${year[0]} ${normalise(text)}`:'';
    }
    if(key==='birthLocation') return normalise(person.birth_location);
    if(key==='deathLocation') return normalise(person.death_location);
    if(key==='spouse') return relationSurname(person.spouses);
    if(key==='father') return relationSurname(person.father);
    if(key==='mother') return relationSurname(person.mother);
    if(key==='recorded') return normalise((person.recorded_in||[]).join(' '));
    if(key==='cluster') return normalise(person.cluster);
    if(key==='profile') return normalise((person.profile_ids||[]).join(' '));
    if(key==='changeConfidence'||key==='fatherConfidence'){const changes=relationshipChanges(person).filter(c=>key!=='fatherConfidence'||c.relationship==='father');return changes.length?String(Math.max(...changes.map(c=>(c.probability?.rank??({confident:4,probable:3,possible:2,uncertain:1,unrated:0})[c.confidence_band]??0)*100+(c.probability?.value!=null?Math.round(c.probability.value*100):0)))):'';}
    if(key==='updatePriority') return person.needs_wikitree_update?String((relationshipChanges(person).length?Math.max(...relationshipChanges(person).map(changePriority)):2000000)+(Number(person.wikitree_update_significance)||0)):'';
    if(key==='significance') return String(Number(person.wikitree_update_significance)||0).padStart(3,'0');
    return '';
  }
  // Scores belong to one query. An expired filter must not retain its result set.
  const relevanceScores=new WeakMap();
  const naturalOrder=new Intl.Collator(undefined,{numeric:true,sensitivity:'base'});
  function comparePeople(a,b,filters){
    if(sortMode==='relevance'){
      const order=relevance(b,filters)-relevance(a,filters);
      if(order) return order;
      const records=(Number(b.record_count)||0)-(Number(a.record_count)||0);
      if(records) return records;
      return naturalOrder.compare(a._name,b._name);
    }
    const [key,direction]=sortMode.split(':');
    const left=sortValue(a,key),right=sortValue(b,key);
    if(!left&&!right) return a._name.localeCompare(b._name);
    if(!left) return 1;
    if(!right) return -1;
    const order=naturalOrder.compare(left,right);
    return (direction==='desc'?-order:order)||a._name.localeCompare(b._name);
  }
  function sortHeader(key,label){
    const active=sortMode.startsWith(`${key}:`);
    const direction=active?(sortMode.endsWith(':asc')?'ascending':'descending'):'none';
    const arrow=active?(sortMode.endsWith(':asc')?'↑':'↓'):'↕';
    return `<th aria-sort="${direction}"><button class="catalogue-sort" type="button" data-sort="${key}">${label}<span aria-hidden="true">${arrow}</span></button></th>`;
  }
  function filterParams(){
    const params=new URLSearchParams();
    Object.entries(textParams).forEach(([param,key])=>{const control=controls[key];if(control&&control.value.trim()) params.set(param,control.value.trim());});
    if(lastScope&&lastScope.value&&controlValue(controls.last).trim()) params.set('lastScope',lastScope.value);
    if(legacyNameFilter&&!controls.name) params.set('name',legacyNameFilter);
    if(legacyFirstFilter&&!controls.first) params.set('first',legacyFirstFilter);
    if(legacyLastFilter&&!controls.last) params.set('last',legacyLastFilter);
    if(birthSurnameOnly) params.set('birthSurname',birthSurnameOnly);
    if(marriageSurnameOnly) params.set('marriageSurname',marriageSurnameOnly);
    Object.entries(flagParams).forEach(([param,key])=>{const control=controls[key];if(control&&control.checked) params.set(param,'1');});
    if(selectedGender()!=='both') params.set('gender',selectedGender());
    if(sortMode!=='relevance') params.set('sort',sortMode);
    if(groupLocations) params.set('groupLocation','1');
    if(groupFamilies) params.set('groupFamily','1');
    if(groupOneTree) params.set('groupTree','1');
    if(groupOneTree&&treeAncestorDepth!=='0') params.set('treeAncestors',treeAncestorDepth);
    if(groupOneTree&&treeDescendantDepth!=='0') params.set('treeDescendants',treeDescendantDepth);
    if(groupOneTree&&treeExpansionDepth!==(treeMobile?'1':'2')) params.set('treeExpand',treeExpansionDepth);
    if(groupOneTree&&treeEvidenceMode!=='all') params.set('treeEvidence',treeEvidenceMode);
    if(groupOneTree&&treeFocusId) params.set('treeFocus',treeFocusId);
    if(groupOneTree&&treeCompact) params.set('treeCompact','1');
    if(groupOneTree&&treePathMode) params.set('treePaths','1');
    if(groupOneTree&&treeParentPreference!=='strongest') params.set('treeParent',treeParentPreference);
    if(groupOneTree&&treeOverlay!=='none') params.set('treeOverlay',treeOverlay);
    if(groupOneTree&&treeTimeline) params.set('treeTimeline','1');
    if(mapExpanded){
      params.set('view','map');
      if(mapSplit==='county')params.set('mapSplit','county');
      if(mapRegion)params.set('mapRegion',mapRegion);
    }
    if(groupOneTree&&expandedTreePeople.size) params.set('treeExpanded',[...expandedTreePeople].slice(0,40).join(','));
    if(groupOneTree&&collapsedTreePeople.size) params.set('treeCollapsed',[...collapsedTreePeople].slice(0,40).join(','));
    if(groupLocations&&locationGroupSort!=='geography') params.set('locationSort',locationGroupSort);
    if(groupFamilies&&familyGroupSort!=='name:asc') params.set('familySort',familyGroupSort);
    if(groupLocations&&locationLevel!=='3') params.set('locationLevel',locationLevel);
    if(page>1) params.set('page',String(page));
    if(perPage!==50) params.set('perPage',String(perPage));
    if(autoBrowseSort) params.delete('sort');
    return params;
  }
  function updateUrl(){
    if(location.protocol==='file:')return;
    const params=filterParams();
    // A bare URL opens the default research cohort, so bookmark the unfiltered view explicitly.
    const query=params.toString()||'all=1';
    const next=`${location.pathname}?${query}${location.hash}`;
    if(pendingPush&&next!==`${location.pathname}${location.search}${location.hash}`) history.pushState(null,'',next);
    else history.replaceState(null,'',next);
    pendingPush=false;
    dispatchEvent(new Event('catalogue:filters-changed'));
  }
  const defaultFilters={glasgowBirth:'1',dateType:'birth',from:String(defaultBirthYear),sort:'birth:asc'};
  function restoreUrl(){
    const params=new URLSearchParams(location.search||defaultFilters);
    Object.entries(textParams).forEach(([param,key])=>{const control=controls[key];if(!control) return;const value=params.get(param);if(value!==null){
      if((key==='county'||key==='parish')&&![...control.options].some(o=>o.value===value))control.add(new Option(value,value));
      control.value=value;
    }});
    // Restore older death-exclusion bookmarks using their original scope.
    if(params.has('excludeDeath')&&!params.has('excludeLocation')){controls.excludeDeath.value=params.get('excludeDeath');if(!params.has('locationType')) controls.locationType.value='death';}
    if(!controls.name&&params.get('name')&&!params.has('first')&&!params.has('last')) legacyNameFilter=normalise(params.get('name')||'');
    if(!controls.first&&params.get('first')) legacyFirstFilter=normalise(params.get('first')||'');
    if(!controls.last&&params.get('last')) legacyLastFilter=normalise(params.get('last')||'');
    if(lastScope) lastScope.value=['birth','current'].includes(params.get('lastScope'))?params.get('lastScope'):'';
    birthSurnameOnly=params.get('birthSurname')||'';
    marriageSurnameOnly=params.get('marriageSurname')||'';
    if(marriageSurnameOnly&&controls.spouse) controls.spouse.value=marriageSurnameOnly;
    Object.entries(flagParams).forEach(([param,key])=>{const control=controls[key];if(control) control.checked=/^(?:1|true|yes)$/i.test(params.get(param)||'');});
    const requestedGender=params.get('gender')||(params.has('males')?'male':'both');
    genderInputs.forEach(input=>{input.checked=input.value===requestedGender;});
    const requestedPage=parseInt(params.get('page')||'1',10);
    page=Number.isFinite(requestedPage)&&requestedPage>0?requestedPage:1;
    perPage=pageSizes.includes(Number(params.get('perPage')))?Number(params.get('perPage')):50;
    const requestedSort=params.get('sort');
    if(requestedSort==='family:asc'){
      groupFamilies=true;
      sortMode='birth:asc';
    }else if(requestedSort) sortMode=requestedSort;
    groupLocations=/^(?:1|true|yes)$/i.test(params.get('groupLocation')||'');
    groupFamilies=groupFamilies||/^(?:1|true|yes)$/i.test(params.get('groupFamily')||'');
    groupOneTree=/^(?:1|true|yes)$/i.test(params.get('groupTree')||'');
    mapSplit=params.get('mapSplit')==='county'?'county':'parish';
    mapExpanded=params.get('view')==='map';
    mapRegion=['ie','sct','all'].includes(params.get('mapRegion'))?params.get('mapRegion'):'';
    if(groupOneTree){groupLocations=false;groupFamilies=false;}
    else if(groupFamilies) groupLocations=false;
    if(['geography','name:asc','name:desc','count:desc','count:asc'].includes(params.get('locationSort'))) locationGroupSort=params.get('locationSort');
    if(['name:asc','count:desc','count:asc','birth:asc','birth:desc'].includes(params.get('familySort'))) familyGroupSort=params.get('familySort');
    if(['1','2','3'].includes(params.get('locationLevel'))) locationLevel=params.get('locationLevel');
    if(['0','1','2','3','4','all'].includes(params.get('treeAncestors'))) treeAncestorDepth=params.get('treeAncestors');
    if(['0','1','2','3','4','all'].includes(params.get('treeDescendants'))) treeDescendantDepth=params.get('treeDescendants');
    if(['0','1','2','3','4','all'].includes(params.get('treeExpand'))) treeExpansionDepth=params.get('treeExpand');
    if(['all','supported','documented'].includes(params.get('treeEvidence'))) treeEvidenceMode=params.get('treeEvidence');
    treeFocusId=params.get('treeFocus')||'';
    if(params.has('treeCompact')) treeCompact=/^(?:1|true|yes)$/i.test(params.get('treeCompact')||'');
    treePathMode=/^(?:1|true|yes)$/i.test(params.get('treePaths')||'');
    if(['strongest','father','mother'].includes(params.get('treeParent'))) treeParentPreference=params.get('treeParent');
    if(['none','sourced','unsourced','questions','missing-parent','uncertain','update'].includes(params.get('treeOverlay'))) treeOverlay=params.get('treeOverlay');
    treeTimeline=/^(?:1|true|yes)$/i.test(params.get('treeTimeline')||'');
    String(params.get('treeExpanded')||'').split(',').filter(Boolean).slice(0,40).forEach(id=>expandedTreePeople.add(id));
    String(params.get('treeCollapsed')||'').split(',').filter(Boolean).slice(0,40).forEach(id=>collapsedTreePeople.add(id));
  }
  function resultSort(label){
    return `<label>${label} <select id="catalogue-result-sort">${sortOptions()}</select></label>`;
  }
  function sortOptions(){
    const options=[['relevance','Best match'],['updatePriority:desc','Update priority: new fathers first'],['significance:desc','Update significance'],['fatherConfidence:desc','Father changes: highest confidence'],['changeConfidence:desc','Relationship changes: highest confidence'],['changeConfidence:asc','Relationship changes: lowest confidence'],['name:asc','Name A–Z'],['birth:asc','Birth: oldest first'],['birth:desc','Birth: newest first'],['death:asc','Death: oldest first'],['death:desc','Death: newest first']];
    return options.map(([value,label])=>`<option value="${value}"${sortMode===value?' selected':''}>${label}</option>`).join('');
  }
  function familySortOptions(){
    const options=[['name:asc','Ancestor name A–Z'],['count:desc','Branch size: most people'],['count:asc','Branch size: fewest people'],['birth:asc','Earliest ancestor: oldest first'],['birth:desc','Earliest ancestor: newest first']];
    return options.map(([value,label])=>`<option value="${value}"${familyGroupSort===value?' selected':''}>${label}</option>`).join('');
  }
  function locationSortOptions(){
    const options=[['geography','Geographic order'],['name:asc','Location A–Z'],['name:desc','Location Z–A'],['count:desc','Most people'],['count:asc','Fewest people']];
    return options.map(([value,label])=>`<option value="${value}"${locationGroupSort===value?' selected':''}>${label}</option>`).join('');
  }
  function treeDepthOptions(selected,zeroLabel='None'){
    return [['0',zeroLabel],['1','1 generation'],['2','2 generations'],['3','3 generations'],['4','4 generations'],['all','All available']]
      .map(([value,label])=>`<option value="${value}"${selected===value?' selected':''}>${label}</option>`).join('');
  }
  function treeEvidenceOptions(){
    return [['all','All exported links'],['supported','Supported or stronger'],['documented','Documented only']]
      .map(([value,label])=>`<option value="${value}"${treeEvidenceMode===value?' selected':''}>${label}</option>`).join('');
  }
  function treeRelationAllowed(relation){
    if(treeEvidenceMode==='all') return true;
    const key=relationConfidence(relation).key;
    const documented=new Set(['proved','strongly_supported','dna_confirmed']);
    if(treeEvidenceMode==='documented') return documented.has(key);
    return documented.has(key)||new Set(['probable','confident']).has(key);
  }
  function treeConfidenceRank(relation){
    return ({dna_confirmed:7,proved:6,strongly_supported:5,confident:4,probable:3,unmarked:2,possible:1,uncertain:1,non_biological:1,disputed:0,contradicted:-1})[relationConfidence(relation).key]||0;
  }
  function treeResearchState(person){
    const sourced=Boolean(person.has_original_record)||(person.source_qualities||[]).some(value=>normalise(value).includes('original'));
    const states={sourced,unsourced:!sourced,questions:Boolean(person.has_open_questions),'missing-parent':Boolean(person.missing_father||person.missing_mother),uncertain:Boolean(person.uncertain_identity),update:Boolean(person.needs_wikitree_update)};
    const labels=[];
    if(sourced) labels.push(['sourced','Sourced']);else labels.push(['unsourced','No original source']);
    if(states.questions) labels.push(['questions','Open question']);
    if(states['missing-parent']) labels.push(['missing-parent','Missing parent']);
    if(states.uncertain) labels.push(['uncertain','Identity uncertain']);
    if(states.update) labels.push(['update','WikiTree update']);
    return {states,labels,hit:treeOverlay==='none'||Boolean(states[treeOverlay])};
  }
  function treePathGraph(allPeople){
    const aliases=new Map();
    allPeople.forEach(person=>[person.id,...(person.profile_ids||[])].forEach(id=>{if(id) aliases.set(normaliseLiteral(id),person.id);}));
    const graph=Object.fromEntries(allPeople.map(person=>[person.id,[]]));
    const link=(a,b)=>{if(!a||!b||a===b||!graph[a]||!graph[b]) return;if(!graph[a].includes(b)) graph[a].push(b);if(!graph[b].includes(a)) graph[b].push(a);};
    allPeople.forEach(person=>{
      [...(person.father||[]),...(person.mother||[])].forEach(relation=>{if(!relation.outside_export&&treeRelationAllowed(relation)) link(person.id,aliases.get(normaliseLiteral(relation.id)));});
      (person.spouses||[]).forEach(relation=>{if(!relation.outside_export) link(person.id,aliases.get(normaliseLiteral(relation.id)));});
    });
    return graph;
  }
  function connectTreeTargets(graph,targets){
    const kept=new Set(targets.slice(0,1));
    targets.slice(1).forEach(target=>{
      if(kept.has(target)) return;
      const queue=[target],previous=new Map([[target,'']]);let hit='';
      for(let cursor=0;cursor<queue.length&&!hit;cursor++){
        const current=queue[cursor];
        for(const next of graph[current]||[]){
          if(previous.has(next)) continue;
          previous.set(next,current);
          if(kept.has(next)){hit=next;break;}
          queue.push(next);
        }
      }
      kept.add(target);
      if(hit){let current=hit;while(current){kept.add(current);current=previous.get(current)||'';}}
    });
    return [...kept];
  }
  async function connectedTreePathIds(matches,allPeople,filters){
    if(!treePathMode) return null;
    const direct=matches.filter(person=>directTreeIdentityMatch(person,filters));
    const targets=(direct.length>1?direct:matches).slice(0,100).map(person=>person.id);
    const key=`${treeEvidenceMode}|${targets.join('|')}`;
    if(treePathCache.key===key) return treePathCache.ids;
    const graph=treePathGraph(allPeople);
    let ids;
    if(window.Worker&&window.Blob&&window.URL){
      try{
        const source=`onmessage=e=>{const g=e.data.graph,t=e.data.targets,k=new Set(t.slice(0,1));t.slice(1).forEach(s=>{if(k.has(s))return;const q=[s],p=new Map([[s,'']]);let h='';for(let i=0;i<q.length&&!h;i++){const c=q[i];for(const n of g[c]||[]){if(p.has(n))continue;p.set(n,c);if(k.has(n)){h=n;break}q.push(n)}}k.add(s);if(h){let c=h;while(c){k.add(c);c=p.get(c)||''}}});postMessage([...k])}`;
        ids=await new Promise((resolve,reject)=>{const url=URL.createObjectURL(new Blob([source],{type:'text/javascript'})),worker=new Worker(url);const timeout=setTimeout(()=>{worker.terminate();URL.revokeObjectURL(url);reject(new Error('Path worker timed out'));},8000);worker.onmessage=event=>{clearTimeout(timeout);worker.terminate();URL.revokeObjectURL(url);resolve(event.data);};worker.onerror=error=>{clearTimeout(timeout);worker.terminate();URL.revokeObjectURL(url);reject(error);};worker.postMessage({graph,targets});});
      }catch(_error){ids=connectTreeTargets(graph,targets);}
    }else ids=connectTreeTargets(graph,targets);
    treePathCache={key,ids:new Set(ids)};return treePathCache.ids;
  }
  function locationKey(group,level=locationLevel){
    if(level==='1') return group.country;
    if(level==='2') return `${group.country}|${group.area}`;
    return `${group.country}|${group.area}|${group.locality}`;
  }
  // These place names have a reviewed area in the catalogue. Only use this
  // table for a bare locality with no conflicting area or finer jurisdiction.
  const scottishGroupingAreas={
    Ayrshire:['Ardrossan','Ayr','Dundonald','Irvine','Kilbirnie','Kilwinning','Saltcoats','Stevenston'],
    Argyll:['Campbeltown'],Berwickshire:['Gordon'],Fife:['Torryburn'],Lanarkshire:['Glasgow'],
    Midlothian:['Edinburgh','Inveresk','Leith'],Roxburghshire:['Cavers'],
    'West Lothian':['Linlithgow','Livingston','Mid Calder']
  };
  const stateSpelling={AR:'Arkansas',NC:'North Carolina',PA:'Pennsylvania',SC:'South Carolina',TN:'Tennessee',
    LA:'Louisiana','NEW YORK':'New York','DISTRICT OF COLUMBIA':'District of Columbia'};
  // Keys retain all the locality components left after removing the matching
  // country and area. Never match a town by its first word or by map pin alone.
  const placeHeadingAliases={
    Scotland:{
      'Midcalder':['West Lothian','Mid Calder'],'Midcalder, Midlothian':['West Lothian','Mid Calder'],
      '59 McKechnie St, Calton, Glasgow.':['Lanarkshire','59 McKechnie St, Glasgow.'],
      '59 McKechnie St, Glasgow.':['Lanarkshire','59 McKechnie St, Glasgow.']
    },
    Ireland:{
      'Dublin':['County Dublin','Dublin'],'Drumgreenagh townland County Armagh':['County Armagh','Drumgreenagh townland'],
      'Drumgreenagh':['County Armagh','Drumgreenagh townland'],
      'Dublin, Ireland (court venue; residence not stated)':['County Dublin','Dublin (court venue; residence unstated)'],
      'Dublin, Ireland (court venue; residence unstated)':['County Dublin','Dublin (court venue; residence unstated)'],
      'Inishrush, Tamlaght O\'Crilly':['County Londonderry','Inishrush'],
      "Tamlaght O'Crilly":['County Londonderry',"Tamlaght O'Crilly civil parish"],
      'Oritor':['County Tyrone','Oritor townland'],'Oritor townland County Tyrone':['County Tyrone','Oritor townland'],
      'Killycurragh, Derryloran':['County Tyrone','Killycurragh townland — Oritor/Derryloran'],
      'Tullyveagh townland County Tyrone':['County Tyrone','Tullyveagh townland'],
      'Glenleslie':['County Antrim','Glenleslie townland']
    },
    Canada:{
      'St. John':['New Brunswick','Saint John'],'Saint John, St. John':['New Brunswick','Saint John'],
      'Halifax, Halifax':['Nova Scotia','Halifax'],'Edmonton, Edmonton Metropolitan Region':['Alberta','Edmonton'],
      'Montreal':['Quebec','Montreal',['Canada East']],'Prescott Ontario':['Ontario','Prescott',['Prescott Ontario']],'Prescott':['Ontario','Prescott',['Canada West']],
      'Stamford, Welland':['Canada West','Stamford',['Upper Canada']],'Stamford':['Canada West','Stamford',['Upper Canada']]
    },
    'New Zealand':{
      'Awhitu':['Auckland','Āwhitu'],'Turakina':['Manawatū-Whanganui','Turakina',['Rangitikei', 'Turakina']],
      'Turakina, Rangitikei':['Manawatū-Whanganui','Turakina',['Manawatu-Wanganui']],'Waihi, Hauraki':['Waikato','Waihi'],
      'Wanganui':['Manawatū-Whanganui','Whanganui',['Wanganui']],'Wanganui Manawatu-Wanganui':['Manawatū-Whanganui','Whanganui',['Wanganui Manawatu-Wanganui']]
    },
    'United States':{
      'New York, New York':['New York','New York City'],'Saint Louis':['Missouri','St. Louis'],
      'St. Louis, St. Louis':['Missouri','St. Louis'],'Antis, Blair':['Pennsylvania','Antis Township, Blair'],
      'Denver, City and County of Denver':['Colorado','Denver'],'Los Angeles, Los Angeles':['California','Los Angeles'],
      'Brooklyn, Kings':['New York','Brooklyn'],'Cleveland, Cuyahoga':['Ohio','Cleveland'],
      'Cobden, Union':['Illinois','Cobden'],'Fincastle, Botetourt':['Virginia','Fincastle'],
      'Lexington, Rockbridge':['Virginia','Lexington'],'Memphis, Shelby':['Tennessee','Memphis'],
      'Omaha, Douglas':['Nebraska','Omaha'],'Philadelphia, Philadelphia':['Pennsylvania','Philadelphia'],
      'Richmond, Richmond City':['Virginia','Richmond'],'Tyrone, Blair':['Pennsylvania','Tyrone'],
      'Wichita, Sedgwick':['Kansas','Wichita'],'Warren, Bradley':['Arkansas','Warren'],
      'Tranquility, Scott Township, Adams':['Ohio','Tranquility, Adams'],
      'Bakerstown, Richland Township, Allegheny':['Pennsylvania','Bakerstown, Allegheny']
    },
    Portugal:{'Funchal':['Madeira','Funchal',['Funchal']]}
  };
  const usHeadingSpellings={
    'Pittsburg Allegheny Co Pennsylvania':'Pittsburgh, Allegheny, Pennsylvania',
    'Newberry South Carolina':'Newberry, South Carolina','Rector (Clay) Arkansas, USA':'Rector, Clay, Arkansas',
    'Pulaski County Virginia':'Pulaski County, Virginia','Wythe County Virginia':'Wythe County, Virginia',
    'Edwards County Illinois':'Edwards County, Illinois','Texas. USA':'Texas, USA'
  };
  function catalogueLocationHeading(group){
    let {country,area,locality}=group;
    if(!locality) return group;
    if(country==='United States' && Object.hasOwn(usHeadingSpellings,locality)) locality=usHeadingSpellings[locality];
    let parts=locality.split(/\s*,\s*|\s+—\s+/).filter(Boolean);
    // An explicit country suffix resolves the handful of misfiled headings.
    if(/^(United States|USA)$/i.test(parts.at(-1)) || (country==='Ireland' && locality==='Tyrone, PA')) country='United States';
    if(locality==='Drumgreenagh, County Armagh, Ireland') country='Ireland';
    const parentSuffix=part=>part===country || (country==='United States' && /^(USA|United States(?: of America)?)$/i.test(part))
      || (['England','Scotland','Wales'].includes(country) && part==='United Kingdom');
    while(parts.length && parentSuffix(parts.at(-1))) parts.pop();
    if(!parts.length) return {...group,country,area:'Area not specified',locality:country};

    if(country==='United States'){
      const state=parts.at(-1);
      const canonicalState=stateSpelling[state.replace(/\./g,'').toUpperCase()] || state;
      if(!locality.includes(' — ') && (parts.length>1 || canonicalState!==state || state===area || locality!==group.locality)) area=canonicalState;
      parts[parts.length-1]=canonicalState;
      parts=parts.map((part,index)=>{
        if(index===0) return part.replace(/\s+Co\.$/i,' County');
        return part.replace(/\s+(?:County|Co\.)$/i,'');
      });
    }
    const repeatedArea=country==='United States' && parts.length===2 && parts.every(part=>part===area);
    if(country==='Ireland'){
      const county=parts.at(-1);
      if(/^County [A-Z]/.test(county)) area=county;
    }
    if(country==='England' && area==='Durham') area='County Durham';
    if(country==='Australia' && area==='Queensland (Australia)'){
      area='Queensland';
      if(parts.at(-1)==='Queensland (Australia)') parts[parts.length-1]=area;
    }
    const tail=parts.at(-1);
    if(!repeatedArea && parts.length>1 && (tail===area || (area==='County Durham' && tail==='Durham') ||
        (area==='East Lothian' && tail==='Haddingtonshire') || (area==='Lanarkshire' && tail==='Lanark'))) parts.pop();
    // Preserve qualifiers, compound places and street addresses as written.
    locality=parts.join(', ');
    if(group.locality.includes(' — ') && group.locality.split(' — ').at(-1)!==area) locality=group.locality;
    if(country==='Scotland' && area==='Area not specified'){
      for(const [county,names] of Object.entries(scottishGroupingAreas)){
        if(names.includes(locality)){area=county;break;}
      }
    }
    const alias=placeHeadingAliases[country]?.[locality];
    if(Array.isArray(alias)){
      const [newArea,newLocality,otherAreas=[]]=alias;
      if(area===newArea || /not specified$/i.test(area) || otherAreas.includes(area)){
        area=newArea;
        locality=newLocality;
      }
    }
    return {...group,country,area,locality};
  }
  const locationHeadings=new WeakMap();
  function personLocationGroups(person){
    const groups=person.location_groups;
    if(!groups?.length) return [{
      country:(person.regions||[])[0]||'Region not specified',area:'Area not specified',locality:'Location not specified'
    }];
    if(!locationHeadings.has(groups)) locationHeadings.set(groups,groups.map(catalogueLocationHeading));
    return locationHeadings.get(groups);
  }
  function locationRepeat(person,currentKey){
    if(!groupLocations||!currentKey) return '';
    const memberships=new Map();
    personLocationGroups(person).forEach(group=>memberships.set(locationKey(group),group));
    const others=[...memberships.entries()].filter(([key])=>key!==currentKey);
    if(!others.length) return '';
    const label=locationLevel==='1'?'country or region':locationLevel==='2'?'county or area':'locality';
    const title=others.map(([,group])=>[group.country,locationLevel!=='1'&&group.area,locationLevel==='3'&&group.locality].filter(Boolean).join(' · ')).join(' / ');
    return `<small class="catalogue-location-repeat" title="${esc(title)}">Also recorded in ${others.length} other ${label}${others.length===1?'':'s'}</small>`;
  }
  function relationshipUpdateTags(person,relationships=null,compact=false){
    const tags=new Map();
    relationshipChanges(person).filter(change=>!relationships||relationships.includes(change.relationship)).sort((a,b)=>changePriority(b)-changePriority(a)).forEach(change=>{
      const relationship=change.relationship,band=change.confidence_band;
      const grade={confident:'confident',probable:'probable',possible:'possible',uncertain:'uncertain',unrated:'unrated'}[band]||'unrated';
      const label=change.action==='add'?`new ${grade} ${relationship}`:change.action==='replace'?`replacement ${grade} ${relationship}`:`${relationship} now ${grade}`;
      const relative=String(change.relative_id||'');
      const isWikiTree=relative&&!relative.startsWith('record-')&&/^[\p{L}][\p{L}\p{N}_'-]*-\d+$/u.test(relative);
      const account=String(change.relative_wikitree_url||'');
      const href=isWikiTree?`https://www.wikitree.com/wiki/${encodeURIComponent(relative)}`:(/^https:\/\/www\.wikitree\.com\/wiki\/Space:[^\s<>"']+$/.test(account)?account:'');
      const range=compact&&change.probability?.value==null?'':probabilityText(change.probability);
      const namedRelative=[...(person.children||[]),...(person.siblings||[])].find(r=>String(r.id).toLowerCase()===relative.toLowerCase());
      const display=compact&&['child','sibling'].includes(relationship)?`${namedRelative?.name||relative||relationship} · ${grade}`:compact&&change.action==='regrade'?`Update: ${grade}`:label;
      const text=esc(display)+(range?` <small>${esc(range)}</small>`:'');
      const attrs=`class="catalogue-relationship-badge change-${esc(band)}" data-change-action="${esc(change.action)}" data-change-confidence="${esc(band)}"`;
      const tag=href
        ?`<a ${attrs} href="${esc(href)}" target="_blank" rel="noopener noreferrer" title="View proposed ${esc(relationship)}: ${esc(relative)}${change.scope?' · '+esc(change.scope):''}" aria-label="${esc(label)}: ${esc(relative)} on WikiTree${range?' · '+esc(range):''}">${text}</a>`
        :`<span ${attrs}${change.scope?` title="${esc(change.scope)}"`:''}>${text}</span>`;
      tags.set(`${change.action}:${relationship}:${relative}`,tag);
    });
    return [...tags.values()].join(' ');
  }
  function fatherWorkSummary(source){
    if(!controls.needsUpdate.checked) return '';
    const changes=source.flatMap(person=>relationshipChanges(person).filter(c=>c.relationship==='father'));
    const added=changes.filter(c=>['add','replace'].includes(c.action));
    const graded=changes.filter(c=>c.action==='regrade');
    const href=(action,confidence='')=>{const url=new URL(location.href);url.searchParams.set('needsUpdate','1');url.searchParams.set('changeRelationship','father');url.searchParams.set('changeAction',action);url.searchParams.set('sort','updatePriority:desc');if(confidence)url.searchParams.set('changeConfidence',confidence);else url.searchParams.delete('changeConfidence');url.hash='catalogue-filters';return esc(url.pathname+url.search+url.hash);};
    const bands=['confident','probable','possible','uncertain'].map(band=>`<a href="${href('topology',band)}">${added.filter(c=>c.confidence_band===band).length} ${band}</a>`).join(' · ');
    return `<nav class="catalogue-father-work" aria-label="Father amendment totals"><strong>All pending father work</strong><span><a href="${href('topology')}"><b>${added.length} new / replaced fathers</b></a>: ${bands}</span><span><a href="${href('regrade')}">${graded.length} confidence changes to existing fathers</a></span></nav>`;
  }
  function updateBadge(person){
    if(!person.needs_wikitree_update) return '';
    const tag=relationshipUpdateTags(person);
    return `<small class="catalogue-update-badge">Needs WikiTree update · significance ${Number(person.wikitree_update_significance)||0}${tag?' '+tag:''}</small>`;
  }
  function resultRow(person,currentKey='',groupKind='',familyKey='',collapsed=false){
    const rowClass=groupKind?` class="catalogue-${groupKind}-child"`:'';
    const familyAttributes=familyKey?` data-family-member="${esc(familyKey)}"${collapsed?' hidden':''}`:'';
    const family=(relations,kind)=>relationHtml(relations,true,relationshipChanges(person).filter(c=>c.relationship===kind&&c.action==='regrade').map(c=>c.relative_id));
    const amendments=relationships=>{const tags=relationshipUpdateTags(person,relationships,true);return tags?`<div class="catalogue-update-badge">${tags}</div>`:'';};
    return `<tr${rowClass}${familyAttributes}><td><a href="${esc(personUrl(person))}"><strong>${esc(person.name)}</strong></a>${locationRepeat(person,currentKey)}</td><td class="catalogue-profiles-cell"${showProfiles?'':' hidden'}><small class="catalogue-wikitree-id catalogue-profile-links">${wikiLinks(person)}</small>${otherRelationshipUpdates(person)}</td><td${fieldAttributes(person,'birth')}>${fieldHtml(person,'birth')}</td><td${fieldAttributes(person,'birth_location')}>${fieldHtml(person,'birth_location')}</td><td${fieldAttributes(person,'death')}>${fieldHtml(person,'death')}</td><td${fieldAttributes(person,'death_location')}>${fieldHtml(person,'death_location')}</td><td class="catalogue-family-cell${relationshipCellClass(person.spouses)}">${family(person.spouses,'spouse')}${amendments(['spouse'])}</td><td class="catalogue-family-cell${relationshipCellClass(person.father)}">${family(person.father,'father')}${amendments(['father'])}</td><td class="catalogue-family-cell${relationshipCellClass(person.mother)}">${family(person.mother,'mother')}${amendments(['mother'])}</td></tr>`;
  }
  function otherRelationshipUpdates(person){
    const changes=relationshipChanges(person).filter(c=>['child','sibling'].includes(c.relationship));
    if(!changes.length)return '';
    const kinds=[...new Set(changes.map(c=>c.relationship))];
    const label=kinds.length===1?`${changes.length} ${kinds[0]} update${changes.length===1?'':'s'}`:`${changes.length} family updates`;
    return `<details class="catalogue-other-updates"><summary>${esc(label)}</summary><div class="catalogue-update-badge">${relationshipUpdateTags(person,['child','sibling'],true)}</div></details>`;
  }
  function relationshipCellClass(relations){
    const statuses=[...new Set((relations||[]).map(relation=>relationConfidence(relation).key))];
    return statuses.length===1?` catalogue-parent-cell confidence-${statuses[0]}`:'';
  }
  function resultCard(person,currentKey='',groupKind='',familyKey='',collapsed=false){
    const parents=[...(person.father||[]),...(person.mother||[])];
    const familyAttributes=familyKey?` data-family-member="${esc(familyKey)}"${collapsed?' hidden':''}`:'';
    const update=updateBadge(person);
    return `<article class="catalogue-result-card${groupKind?` catalogue-${groupKind}-child`:''}"${familyAttributes}><h3><a href="${esc(personUrl(person))}">${esc(person.name)}</a></h3>${update}<p class="result-vitals"><span${fieldAttributes(person,'birth')}>${fieldHtml(person,'birth')}</span> – <span${fieldAttributes(person,'death')}>${fieldHtml(person,'death')}</span></p>${locationRepeat(person,currentKey)}<dl><dt>Birth location</dt><dd${fieldAttributes(person,'birth_location')}>${fieldHtml(person,'birth_location')}</dd><dt>Death location</dt><dd${fieldAttributes(person,'death_location')}>${fieldHtml(person,'death_location')}</dd><dt>Parents</dt><dd>${relationHtml(parents,true)}</dd><dt>Spouse</dt><dd>${relationHtml(person.spouses,true)}</dd></dl><details><summary>More catalogue details</summary><dl><dt>Recorded in</dt><dd>${esc((person.recorded_in||[]).join(' / ')||'—')}</dd><dt>Cluster</dt><dd>${esc(person.cluster||'—')}</dd><dt>WikiTree</dt><dd>${wikiLinks(person)}</dd><dt>Evidence</dt><dd>${esc((person.source_qualities||[]).join(', ')||'Unclassified')}</dd></dl></details></article>`;
  }
  function locationBuckets(source){
    const buckets=new Map();
    source.forEach(person=>personLocationGroups(person).forEach(group=>{
      const key=locationKey(group);
      if(!buckets.has(key)) buckets.set(key,{key,country:group.country,area:group.area,locality:group.locality,people:new Map()});
      buckets.get(key).people.set(person.id,person);
    }));
    const countryOrder=['Ireland','Scotland','England','Wales','United Kingdom'];
    return [...buckets.values()].sort((a,b)=>{
      if(locationGroupSort==='count:desc'||locationGroupSort==='count:asc'){
        const order=a.people.size-b.people.size;
        if(order) return locationGroupSort==='count:desc'?-order:order;
      }
      if(locationGroupSort==='name:asc'||locationGroupSort==='name:desc'){
        const order=a.key.localeCompare(b.key,undefined,{numeric:true,sensitivity:'base'});
        if(order) return locationGroupSort==='name:desc'?-order:order;
      }
      const ai=countryOrder.indexOf(a.country),bi=countryOrder.indexOf(b.country);
      return (ai<0?999:ai)-(bi<0?999:bi)||a.country.localeCompare(b.country)||a.area.localeCompare(b.area)||a.locality.localeCompare(b.locality);
    });
  }
  function groupToggle(key,label,collapsed,content,classes=''){
    return `<button type="button" class="${classes}" data-family-toggle="${esc(key)}" data-family-label="${esc(label)}" aria-expanded="${!collapsed}" aria-label="${collapsed?'Expand':'Collapse'} ${esc(label)}"><span aria-hidden="true">${collapsed?'▸':'▾'}</span> ${content}</button>`;
  }
  function groupedResults(source){
    const rows=[],cards=[];
    locationBuckets(source).forEach(bucket=>{
      const parts=[bucket.country,locationLevel!=='1'&&bucket.area,locationLevel==='3'&&bucket.locality].filter(Boolean);
      const label=parts.join(' › '), count=bucket.people.size;
      const key='location:'+bucket.key, collapsed=!expandedGroups.has(key);
      const toggle=groupToggle(key,label,collapsed,`${esc(label)} · ${count} individual${count===1?'':'s'}`);
      rows.push(`<tr class="catalogue-location-group catalogue-location-path-group"><th colspan="${showProfiles?9:8}">${toggle}</th></tr>`);
      cards.push(`<h3 class="catalogue-location-card-heading catalogue-location-path-group">${toggle}</h3>`);
      bucket.people.forEach(person=>{
        rows.push(resultRow(person,bucket.key,'location',key,collapsed));
        cards.push(resultCard(person,bucket.key,'location',key,collapsed));
      });
    });
    return {rows:rows.join(''),cards:cards.join('')};
  }
  function familyRoot(person){
    return person.family_root||{id:'',name:'Unconnected profiles',catalogue_id:'',birth:'',birth_location:''};
  }
  function familyHeading(kind,root,count,key,collapsed){
    const familyLabel=root.name||'unconnected profiles';
    const toggle=groupToggle(key,familyLabel+' branch',collapsed,'','catalogue-family-toggle');
    if(!root.id){
      const note=`<small>${count} individual${count===1?'':'s'} · no shared exported ancestor; not a family branch</small>`;
      const copy=`<div class="catalogue-family-heading-copy"><span>Unconnected profiles</span>No shared exported parent chain ${note}</div>`;
      if(kind==='table') return `<tr class="catalogue-location-group catalogue-family-group catalogue-family-unconnected" data-family-heading="${esc(key)}"><th colspan="${showProfiles?9:8}">${toggle}${copy}</th></tr>`;
      return `<section class="catalogue-location-card-heading catalogue-family-group catalogue-family-unconnected" data-family-heading="${esc(key)}">${toggle}${copy}</section>`;
    }
    const name=root.catalogue_id?`<a href="${esc(personUrl({id:root.catalogue_id}))}">${esc(root.name)}</a>`:esc(root.name);
    const birth=[familyRootYear(root),root.birth_location?.split(',')[0]].filter(Boolean).join(', ');
    const wiki=`<a href="https://www.wikitree.com/wiki/${encodeURIComponent(root.id)}" target="_blank" rel="noopener noreferrer" aria-label="${esc(root.name)} on WikiTree (opens in a new tab)"><img src="/people/link-icons/wikitree.ico" width="16" height="16" alt=""> WT</a>`;
    const copy=`<div class="catalogue-family-heading-copy">${name}${birth?` <abbr title="${esc([root.birth,root.birth_location].filter(Boolean).join(' · '))}">(${esc(birth)})</abbr>`:''} - ${wiki} - ${count} descendant${count===1?'':'s'}</div>`;
    if(kind==='table') return `<tr class="catalogue-location-group catalogue-family-group" data-family-heading="${esc(key)}"><th colspan="${showProfiles?9:8}">${toggle}${copy}</th></tr>`;
    return `<section class="catalogue-location-card-heading catalogue-family-group" data-family-heading="${esc(key)}">${toggle}${copy}</section>`;
  }
  function familyRootYear(root){
    const match=String(root.birth||'').match(/\b(?:1[0-9]|20)\d{2}\b/);
    return match?Number(match[0]):null;
  }
  function compareFamilyGroups(a,b){
    const disconnected=Number(!a.root.id)-Number(!b.root.id);
    if(disconnected) return disconnected;
    const [key,direction]=familyGroupSort.split(':');
    let order=0;
    if(key==='count') order=a.people.length-b.people.length;
    else if(key==='birth'){
      const left=familyRootYear(a.root),right=familyRootYear(b.root);
      if(left===null&&right!==null) return 1;
      if(left!==null&&right===null) return -1;
      order=(left||0)-(right||0);
    }else order=a.root.name.localeCompare(b.root.name,undefined,{numeric:true,sensitivity:'base'});
    if(direction==='desc') order=-order;
    return order||a.root.name.localeCompare(b.root.name,undefined,{numeric:true,sensitivity:'base'})||a.root.id.localeCompare(b.root.id);
  }
  function groupedFamilyResults(source){
    const groups=new Map();
    source.forEach(person=>{
      const root=familyRoot(person),key=root.id||'__unlinked__';
      if(!groups.has(key)) groups.set(key,{root,people:[]});
      groups.get(key).people.push(person);
    });
    const rows=[],cards=[];
    [...groups.values()].sort(compareFamilyGroups).forEach(group=>{
      const key=group.root.id||'__unlinked__',collapsed=!expandedGroups.has(key);
      rows.push(familyHeading('table',group.root,group.people.length,key,collapsed));
      cards.push(familyHeading('card',group.root,group.people.length,key,collapsed));
      group.people.forEach(person=>{rows.push(resultRow(person,'','family',key,collapsed));cards.push(resultCard(person,'','family',key,collapsed));});
    });
    return {rows:rows.join(''),cards:cards.join('')};
  }
  function treePersonKey(person){
    return normaliseLiteral((person.profile_ids||[])[0]||person.id);
  }
  function directTreeIdentityMatch(person,filters){
    if(!filters.query.length) return true;
    return filters.exact?filters.query.every(term=>person._identityExactTokens.has(term)):filters.query.every(term=>person._identity.includes(term));
  }
  function treeContextResults(matches,allPeople,pathIds=null){
    const lookup=new Map();
    allPeople.forEach(person=>[person.id,...(person.profile_ids||[])].forEach(id=>{if(id) lookup.set(normaliseLiteral(id),person);}));
    let seeds=matches,focused=null;
    if(treeFocusId){focused=lookup.get(normaliseLiteral(treeFocusId))||null;if(focused) seeds=[focused];}
    if(pathIds) return {source:allPeople.filter(person=>pathIds.has(person.id)),focused};
    const included=new Map(seeds.map(person=>[person.id,person])),children=new Map();
    allPeople.forEach(person=>[...(person.father||[]),...(person.mother||[])].forEach(relation=>{
      if(relation.outside_export||!treeRelationAllowed(relation)) return;
      const parent=lookup.get(normaliseLiteral(relation.id));
      if(!parent) return;
      if(!children.has(parent.id)) children.set(parent.id,new Map());
      children.get(parent.id).set(person.id,person);
    }));
    const expand=(direction,setting)=>{
      if(setting==='0') return;
      const limit=setting==='all'?Number.POSITIVE_INFINITY:Number(setting);
      let frontier=[...seeds],depth=0;
      const visited=new Set(frontier.map(person=>person.id));
      while(frontier.length&&depth<limit){
        const next=[];
        frontier.forEach(person=>{
          const relatives=direction==='up'
            ?[...(person.father||[]),...(person.mother||[])].filter(relation=>!relation.outside_export&&treeRelationAllowed(relation)).map(relation=>lookup.get(normaliseLiteral(relation.id))).filter(Boolean)
            :[...(children.get(person.id)||new Map()).values()];
          relatives.forEach(relative=>{if(!visited.has(relative.id)){visited.add(relative.id);included.set(relative.id,relative);next.push(relative);}});
        });
        frontier=next;depth+=1;
      }
    };
    expand('up',treeAncestorDepth);expand('down',treeDescendantDepth);
    return {source:[...included.values()],focused};
  }
  function oneTreeResults(matches,allPeople,filters,pathIds=null){
    const context=treeContextResults(matches,allPeople,pathIds),source=context.source;
    const matchedIds=new Set(matches.map(person=>person.id));
    const directIds=new Set(matches.filter(person=>directTreeIdentityMatch(person,filters)).map(person=>person.id));
    const nodes=new Map(source.map(person=>[person.id,{person,parent:null,parentRelation:null,children:[]}]));
    const lookup=new Map(),allLookup=new Map(),secondaryParents=new Map();
    allPeople.forEach(person=>[person.id,...(person.profile_ids||[])].forEach(id=>{if(id) allLookup.set(normaliseLiteral(id),person);}));
    nodes.forEach(node=>[node.person.id,...(node.person.profile_ids||[])].forEach(id=>{if(id) lookup.set(normaliseLiteral(id),node);}));
    nodes.forEach(node=>{
      const relations=[...(node.person.father||[]).map(relation=>({relation,role:'father'})),...(node.person.mother||[]).map(relation=>({relation,role:'mother'}))];
      relations.sort((a,b)=>{
        if(treeParentPreference==='father'||treeParentPreference==='mother') return Number(b.role===treeParentPreference)-Number(a.role===treeParentPreference)||treeConfidenceRank(b.relation)-treeConfidenceRank(a.relation);
        return treeConfidenceRank(b.relation)-treeConfidenceRank(a.relation)||Number(a.role==='father')-Number(b.role==='father');
      });
      for(const {relation,role} of relations){
        if(relation.outside_export||!treeRelationAllowed(relation)) continue;
        const parent=lookup.get(normaliseLiteral(relation.id));
        if(!parent||parent===node) continue;
        if(node.parent){
          if(!secondaryParents.has(node.person.id)) secondaryParents.set(node.person.id,[]);
          secondaryParents.get(node.person.id).push({parent,relation,role});continue;
        }
        let ancestor=parent,cyclic=false;
        while(ancestor){if(ancestor===node){cyclic=true;break;}ancestor=ancestor.parent;}
        if(cyclic) continue;
        node.parent=parent;node.parentRelation=relation;parent.children.push(node);
      }
    });
    const isGlasgowLine=person=>(person.last_names_at_birth||[]).some(name=>normalise(name)==='glasgow');
    const absorbedBy=new Map(),foldedPartners=new Map();
    nodes.forEach(node=>(node.person.spouses||[]).forEach(relation=>{
      const spouse=lookup.get(normaliseLiteral(relation.id));
      if(!spouse||spouse===node) return;
      const nodeIsGlasgow=isGlasgowLine(node.person),spouseIsGlasgow=isGlasgowLine(spouse.person);
      if(nodeIsGlasgow===spouseIsGlasgow) return;
      const anchor=nodeIsGlasgow?node:spouse,partner=nodeIsGlasgow?spouse:node;
      if(absorbedBy.has(partner.person.id)) return;
      absorbedBy.set(partner.person.id,anchor);
      if(!foldedPartners.has(anchor.person.id)) foldedPartners.set(anchor.person.id,[]);
      foldedPartners.get(anchor.person.id).push(partner);
    }));
    absorbedBy.forEach((anchor,partnerId)=>{
      const partner=nodes.get(partnerId);
      if(partner.parent) partner.parent.children=partner.parent.children.filter(child=>child!==partner);
      partner.children.forEach(child=>{if(child.parent===partner){child.parent=anchor;if(!anchor.children.includes(child)) anchor.children.push(child);}});
      partner.children=[];
    });
    const compareNodes=(a,b)=>comparePeople(a.person,b.person,filters);
    nodes.forEach(node=>node.children.sort(compareNodes));
    const roots=[...nodes.values()].filter(node=>!absorbedBy.has(node.person.id)&&!node.parent).sort(compareNodes);
    const descendantCount=(node,seen=new Set())=>{
      if(seen.has(node.person.id)) return 0;
      const branch=new Set(seen);branch.add(node.person.id);
      return node.children.reduce((total,child)=>total+1+descendantCount(child,branch),0);
    };
    const years=source.map(person=>Number(person.birth_year)).filter(Number.isFinite),minYear=years.length?Math.min(...years):0,maxYear=years.length?Math.max(...years):0,yearSpan=Math.max(1,maxYear-minYear);
    let tabAssigned=false,domRendered=0,virtualOmitted=0;
    const renderNode=(node,position,depth=0,lineage=[],siblingCount=1)=>{
      if(domRendered>=treeRenderLimit){virtualOmitted+=1+descendantCount(node);return '';}
      domRendered+=1;
      const person=node.person,key=treePersonKey(person),hasChildren=node.children.length>0;
      const automaticCollapse=treeExpansionDepth!=='all'&&depth+1>=Number(treeExpansionDepth);
      const collapsed=hasChildren&&(collapsedTreePeople.has(key)||(!expandedTreePeople.has(key)&&automaticCollapse));
      const descendants=hasChildren?descendantCount(node):0;
      const toggle=hasChildren?`<button class="catalogue-tree-toggle" type="button" data-tree-toggle="${esc(key)}" aria-expanded="${collapsed?'false':'true'}" aria-label="${collapsed?'Expand':'Collapse'} ${descendants} descendant${descendants===1?'':'s'} of ${esc(person.name)}"><span aria-hidden="true">${collapsed?'＋':'−'}</span><small>${descendants}</small></button>`:'<span class="catalogue-tree-leaf" aria-hidden="true"></span>';
      const profile=(person.profile_ids||[])[0];
      const wiki=profile?`<a class="catalogue-tree-wikitree" href="https://www.wikitree.com/wiki/${encodeURIComponent(profile)}" target="_blank" rel="noopener noreferrer">${esc(profile)}</a>`:'';
      const life=person.birth&&person.death?`${person.birth} – ${person.death}`:person.birth?`b. ${person.birth}`:person.death?`d. ${person.death}`:'',place=person.birth_location||person.death_location||'';
      const spouseRelations=[...(person.spouses||[])];
      (foldedPartners.get(person.id)||[]).forEach(partner=>{
        const profileId=(partner.person.profile_ids||[])[0]||'';
        if(!spouseRelations.some(relation=>relation.id===profileId)){
          const reverse=(partner.person.spouses||[]).find(relation=>normaliseLiteral(relation.id)===normaliseLiteral(profile||(person.profile_ids||[])[0]||person.id))||{};
          spouseRelations.push({id:profileId,name:partner.person.name,marriage_date:reverse.marriage_date||'',marriage_location:reverse.marriage_location||''});
        }
      });
      const spouseEntries=spouseRelations.filter(relation=>relation.name||relation.id).map(relation=>{
        const spouse=lookup.get(normaliseLiteral(relation.id)),spousePerson=spouse?spouse.person:allLookup.get(normaliseLiteral(relation.id)),folded=spouse&&absorbedBy.get(spouse.person.id)===node;
        const link=folded?`<a class="catalogue-tree-folded-spouse" data-folded-spouse="${esc(spouse.person.id)}" href="${esc(personUrl(spouse.person))}">${esc(relation.name||spouse.person.name)}</a>`:spousePerson?`<a class="catalogue-tree-spouse-link" data-tree-spouse-id="${esc(spousePerson.id)}" href="${esc(personUrl(spousePerson))}">${esc(relation.name||spousePerson.name)}</a>`:relation.id?`<a href="https://www.wikitree.com/wiki/${encodeURIComponent(relation.id)}" target="_blank" rel="noopener noreferrer">${esc(relation.name||relation.id)}</a>`:esc(relation.name);
        const event=[relation.marriage_date?esc(relation.marriage_date):'',relation.marriage_location?esc(relation.marriage_location):''].filter(Boolean).join(' · ');
        const cross=spouse&&!folded&&!absorbedBy.has(spouse.person.id)?'<em>also appears in this tree</em>':'';
        return {relation,spouse,link,event,cross};
      });
      const confidence=node.parentRelation?relationConfidence(node.parentRelation):null;
      const confidenceHtml=confidence?`<span class="catalogue-sr-only">Parent link: ${esc(confidence.label)}</span>`:'';
      const secondary=(secondaryParents.get(person.id)||[]).filter(item=>!absorbedBy.has(item.parent.person.id)).map(item=>`<small class="catalogue-tree-cross-link">Also linked through ${esc(item.role)} <a href="${esc(personUrl(item.parent.person))}">${esc(item.parent.person.name)}</a> · ${esc(relationConfidence(item.relation).label)} <button type="button" data-tree-parent="${esc(item.role)}">Display this parent</button></small>`).join('');
      const childGroups=new Map(),unassigned=[];
      spouseEntries.forEach(entry=>childGroups.set(normaliseLiteral(entry.relation.id),[]));
      node.children.forEach(child=>{
        const parentIds=[...(child.person.father||[]),...(child.person.mother||[])].map(relation=>normaliseLiteral(relation.id));
        const entry=spouseEntries.find(item=>parentIds.includes(normaliseLiteral(item.relation.id)));
        if(entry) childGroups.get(normaliseLiteral(entry.relation.id)).push(child);else unassigned.push(child);
      });
      const nextLineage=[...lineage,person.name];
      const renderChildren=(items,label='')=>items.length?`${label?`<li class="catalogue-tree-union" role="none"><div>${label}</div><ol role="group">`:''}${items.map((child,index)=>renderNode(child,index+1,depth+1,nextLineage,items.length)).join('')}${label?'</ol></li>':''}`:'';
      let childContent='';
      spouseEntries.forEach(entry=>{
        const items=childGroups.get(normaliseLiteral(entry.relation.id))||[];
        if(!items.length) return;
        const event=[entry.relation.marriage_date?esc(entry.relation.marriage_date):'',entry.relation.marriage_location?esc(entry.relation.marriage_location):''].filter(Boolean).join(' · ');
        childContent+=renderChildren(items,spouseEntries.length>1||unassigned.length?`Children with ${esc(entry.relation.name||entry.relation.id)}${event?` · married ${event}`:''}`:'');
      });
      childContent+=renderChildren(unassigned,spouseEntries.length?'Other children':'');
      const children=hasChildren&&!collapsed?`<ol role="group" data-tree-children="${esc(key)}">${childContent}</ol>`:'';
      const expanded=hasChildren?` aria-expanded="${String(!collapsed)}"`:'';
      const relationClass=confidence&&['possible','uncertain','disputed','contradicted'].includes(confidence.key)?' catalogue-tree-uncertain-link':'';
      const matchClass=directIds.has(person.id)?' catalogue-tree-direct-match':matchedIds.has(person.id)?' catalogue-tree-related-match':' catalogue-tree-context';
      const research=treeResearchState(person),overlayClass=treeOverlay==='none'?'':research.hit?' catalogue-tree-overlay-hit':' catalogue-tree-overlay-muted';
      const status=research.labels.map(([,label])=>esc(label)).join(' · ');
      const deepClass=depth>=5?' catalogue-tree-deep':'',tabIndex=tabAssigned?'-1':'0';tabAssigned=true;
      const yearOffset=treeTimeline&&Number.isFinite(Number(person.birth_year))?Math.round(((Number(person.birth_year)-minYear)/yearSpan)*240):0;
      const branchActions=`<details class="catalogue-tree-branch-actions"><summary aria-label="More options for ${esc(person.name)}">•••</summary><div><button type="button" data-tree-focus="${esc(person.id)}">Focus here</button><button type="button" data-tree-branch="ancestors" data-person="${esc(person.id)}">Show ancestors</button><button type="button" data-tree-branch="descendants" data-person="${esc(person.id)}">Show descendants</button><button type="button" data-tree-branch="isolate" data-person="${esc(person.id)}">Show local branch</button><button type="button" data-tree-pin="${esc(person.id)}">${treePinnedPeople.has(person.id)?'Unpin':'Pin'}</button><button type="button" data-tree-copy-branch="${esc(person.id)}">Copy link</button><p class="catalogue-tree-research-note">${confidence?`Parent link: ${esc(confidence.label)}<br>`:''}${status}</p>${secondary}</div></details>`;
      const spouses=spouseEntries.length?`<span class="catalogue-tree-spouses"><span class="catalogue-tree-spouse-label">Spouse${spouseEntries.length>1?'s':''}</span><span class="catalogue-tree-spouse-list">${spouseEntries.map(entry=>`<span class="catalogue-tree-spouse-inline"${entry.event||entry.cross?` title="${entry.event}${entry.cross?' · also appears in this tree':''}"`:''}>${entry.link}${entry.relation.marriage_date?` <small>m. ${esc(entry.relation.marriage_date)}</small>`:''}</span>`).join('')}</span></span>`:'';
      const vitals=life||place?`<span class="catalogue-tree-vitals">${life?`<span class="catalogue-tree-dates">${esc(life)}</span>`:''}${place?`<span class="catalogue-tree-place">${esc(place)}</span>`:''}</span>`:'';
      const couple=`<div class="catalogue-tree-couple-node" role="group" aria-label="${esc(person.name)}${spouseEntries.length?' and partner':''}"><div class="catalogue-tree-person-copy"><span class="catalogue-tree-person-main"><strong><a href="${esc(personUrl(person))}">${esc(person.name)}</a></strong>${wiki}</span>${vitals}${spouses}${confidenceHtml}</div><div class="catalogue-tree-person-actions">${branchActions}</div></div>`;
      return `<li class="catalogue-tree-person${relationClass}${matchClass}${deepClass}${overlayClass}" data-tree-person="${esc(person.id)}" data-parent-confidence="${confidence?confidence.key:'root'}" data-tree-name="${esc(normaliseLiteral(person.name))}" data-lineage="${esc(nextLineage.join(' › '))}" data-birth-year="${esc(person.birth_year||'')}" role="treeitem" aria-level="${depth+1}" aria-posinset="${position}" aria-setsize="${siblingCount}" tabindex="${tabIndex}" style="--tree-year-offset:${yearOffset}px"${depth===0?' data-tree-root="true"':''}${expanded}><div class="catalogue-tree-line">${toggle}${couple}</div>${children}</li>`;
    };
    const tree=roots.map((root,index)=>renderNode(root,index+1,0,[],roots.length)).join('');
    const visibleNodes=source.length-absorbedBy.size,folded=absorbedBy.size;
    const focusLabel=context.focused&&treeFocusId?`<button class="catalogue-tree-clear-focus" type="button">Clear focus on ${esc(context.focused.name)}</button>`:'';
    const pinned=[...treePinnedPeople].map(id=>allPeople.find(person=>person.id===id)).filter(Boolean);
    const pinnedBar=pinned.length?`<div class="catalogue-tree-pins"><strong>Pinned</strong>${pinned.map(person=>`<button type="button" data-tree-focus="${esc(person.id)}">${esc(person.name)}</button>`).join('')}${pinned.length===2?`<a href="${esc(new URL(`../compare.html?a=${encodeURIComponent((pinned[0].profile_ids||[])[0]||pinned[0].id)}&b=${encodeURIComponent((pinned[1].profile_ids||[])[0]||pinned[1].id)}`,scriptUrl||location.href))}">Compare pinned people</a>`:''}</div>`:'';
    const history=treeFocusHistory.length?`<div class="catalogue-tree-history"><button type="button" data-tree-action="back-focus">Back to previous focus</button><span>Recent: ${treeFocusHistory.slice(-4).reverse().map(item=>esc(item.name)).join(' · ')}</span></div>`:'';
    const minimap=roots.length?`<nav class="catalogue-tree-minimap" aria-label="Tree branch overview">${roots.slice(0,80).map((root,index)=>`<button type="button" data-tree-root-jump="${esc(root.person.id)}" style="--branch-size:${Math.min(12,2+Math.ceil(Math.sqrt(descendantCount(root))))}px" aria-label="Jump to ${esc(root.person.name)} branch"><span></span></button>`).join('')}</nav>`:'';
    const timeline=treeTimeline?`<div class="catalogue-tree-timeline-axis" aria-label="Birth-year range"><span>${minYear||'Unknown'}</span><i></i><span>${maxYear||'Unknown'}</span></div>`:'';
    const virtual=virtualOmitted?`<div class="catalogue-tree-virtual-notice" role="status">${virtualOmitted.toLocaleString()} people deferred for performance. <button type="button" data-tree-action="load-more">Load 600 more</button></div>`:'';
    const legend='<details class="catalogue-tree-help"><summary>Legend</summary><div class="catalogue-tree-legend"><span class="direct">Name match</span><span class="related">Related match</span><span class="context">Family context</span><span class="uncertain">Uncertain link</span><span class="parent-high">Documented or tree-marked confident</span><span class="parent-caution">Probable or uncertain</span><span class="parent-disputed">Disputed or contradicted</span><span class="parent-unassessed">Unassessed, non-biological, or root</span><small>Row colour describes the displayed parent link, not overall confidence in the person.</small></div></details>';
    const navigation=pinnedBar||history||minimap?`<details class="catalogue-tree-navigation"><summary>Branch navigation</summary><div>${pinnedBar}${history}${minimap}</div></details>`:'';
    const moreTools=`<details class="catalogue-tree-more"><summary>More</summary><div><button type="button" data-tree-action="previous-match">Previous match</button><button type="button" data-tree-action="next-match">Next match</button><label class="catalogue-tree-compact"><input id="catalogue-tree-compact" type="checkbox"${treeCompact?' checked':''}> Hide details</label><details class="catalogue-tree-export"><summary>Share / export</summary><div><button type="button" data-tree-export="share">Copy view link</button><button type="button" data-tree-export="html">HTML</button><button type="button" data-tree-export="svg">SVG</button><button type="button" data-tree-export="gedcom">GEDCOM</button><button type="button" data-tree-export="print">Print / PDF</button></div></details></div></details>`;
    const treeContextControls=`<div class="catalogue-tree-context-controls catalogue-group-settings" role="group" aria-label="One tree options">${resultSort('Sort each generation')}<label>Ancestors <select id="catalogue-tree-ancestors"${treePathMode?' disabled':''}>${treeDepthOptions(treeAncestorDepth)}</select></label><label>Descendants <select id="catalogue-tree-descendants"${treePathMode?' disabled':''}>${treeDepthOptions(treeDescendantDepth)}</select></label><label>Evidence <select id="catalogue-tree-evidence">${treeEvidenceOptions()}</select></label><details class="catalogue-tree-display-options"><summary>Display options</summary><div><label>Primary parent <select id="catalogue-tree-parent"><option value="strongest"${treeParentPreference==='strongest'?' selected':''}>Strongest evidence</option><option value="father"${treeParentPreference==='father'?' selected':''}>Father first</option><option value="mother"${treeParentPreference==='mother'?' selected':''}>Mother first</option></select></label><label>Research overlay <select id="catalogue-tree-overlay"><option value="none"${treeOverlay==='none'?' selected':''}>None</option><option value="sourced"${treeOverlay==='sourced'?' selected':''}>Sourced</option><option value="unsourced"${treeOverlay==='unsourced'?' selected':''}>No original source</option><option value="questions"${treeOverlay==='questions'?' selected':''}>Open questions</option><option value="missing-parent"${treeOverlay==='missing-parent'?' selected':''}>Missing parents</option><option value="uncertain"${treeOverlay==='uncertain'?' selected':''}>Uncertain identity</option><option value="update"${treeOverlay==='update'?' selected':''}>WikiTree update</option></select></label><label class="catalogue-group-toggle"><input id="catalogue-tree-paths" type="checkbox"${treePathMode?' checked':''}> Connecting paths</label><label class="catalogue-group-toggle"><input id="catalogue-tree-timeline" type="checkbox"${treeTimeline?' checked':''}> Timeline</label></div></details></div>`;
    return {tree:`<section class="catalogue-one-tree${treeCompact?' is-compact':''}${treeTimeline?' is-timeline':''}" data-tree-people="${source.length}" data-tree-nodes="${visibleNodes}" data-folded-spouses="${folded}" aria-label="Nested family tree">${treeContextControls}<div class="catalogue-one-tree-summary"><div><strong>${treePathMode?'Connecting paths':'One tree'}</strong><span>${visibleNodes.toLocaleString()} people · ${roots.length.toLocaleString()} root${roots.length===1?'':'s'}${folded?` · ${folded.toLocaleString()} partner${folded===1?'':'s'} inline`:''}</span></div><div class="catalogue-tree-breadcrumb" aria-live="polite">Select a person to see their branch path</div></div><div id="catalogue-tree-announcer" class="catalogue-sr-only" aria-live="polite">Tree rendered with ${domRendered} visible people</div><div class="catalogue-tree-tools"><button type="button" data-tree-action="expand-all">Expand</button><button type="button" data-tree-action="collapse-all">Collapse</button><label>Levels <select id="catalogue-tree-expand-depth">${treeDepthOptions(treeExpansionDepth,'Roots only')}</select></label><label class="catalogue-tree-jump">Find <input id="catalogue-tree-jump" type="search" placeholder="Person name"></label>${moreTools}${focusLabel}</div>${navigation}${timeline}${legend}<ol class="catalogue-tree-roots" role="tree">${tree}</ol>${virtual}</section>`};
  }
  function treeViewUrl(personId=''){
    const url=new URL(location.href),params=url.searchParams;
    params.set('groupTree','1');
    if(personId||treeFocusId) params.set('treeFocus',personId||treeFocusId);else params.delete('treeFocus');
    const settings={treeAncestors:[treeAncestorDepth,'0'],treeDescendants:[treeDescendantDepth,'0'],treeExpand:[treeExpansionDepth,treeMobile?'1':'2'],treeEvidence:[treeEvidenceMode,'all'],treeParent:[treeParentPreference,'strongest'],treeOverlay:[treeOverlay,'none']};
    Object.entries(settings).forEach(([key,[value,defaultValue]])=>{if(value!==defaultValue) params.set(key,value);else params.delete(key);});
    treePathMode?params.set('treePaths','1'):params.delete('treePaths');
    treeTimeline?params.set('treeTimeline','1'):params.delete('treeTimeline');
    treeCompact?params.set('treeCompact','1'):params.delete('treeCompact');
    expandedTreePeople.size?params.set('treeExpanded',[...expandedTreePeople].slice(0,40).join(',')):params.delete('treeExpanded');
    collapsedTreePeople.size?params.set('treeCollapsed',[...collapsedTreePeople].slice(0,40).join(',')):params.delete('treeCollapsed');
    return url.href;
  }
  async function copyTreeText(value,message='Copied'){
    try{await navigator.clipboard.writeText(value);}catch(_error){const area=document.createElement('textarea');area.value=value;area.style.position='fixed';area.style.opacity='0';document.body.append(area);area.select();document.execCommand('copy');area.remove();}
    const live=out.querySelector('#catalogue-tree-announcer');if(live) live.textContent=message;
  }
  function downloadTreeFile(name,type,content){
    const url=URL.createObjectURL(new Blob([content],{type})),link=document.createElement('a');link.href=url;link.download=name;document.body.append(link);link.click();link.remove();setTimeout(()=>URL.revokeObjectURL(url),1000);
  }
  function visibleTreePeople(){
    const ids=new Set([...out.querySelectorAll('[data-tree-person]')].filter(item=>item.offsetParent!==null).map(item=>item.dataset.treePerson));
    out.querySelectorAll('[data-folded-spouse],[data-tree-spouse-id]').forEach(item=>ids.add(item.dataset.foldedSpouse||item.dataset.treeSpouseId));
    return people.filter(person=>ids.has(person.id));
  }
  function treeGedcom(source){
    const ids=new Map(source.map((person,index)=>[person.id,`@I${index+1}@`]));
    const aliases=new Map();source.forEach(person=>[person.id,...(person.profile_ids||[])].forEach(id=>aliases.set(normaliseLiteral(id),person.id)));
    const families=new Map();
    const addFamily=(father,mother,child='')=>{
      if(!father&&!mother) return;
      const key=`${father||''}|${mother||''}`;
      if(!families.has(key)) families.set(key,{father,mother,children:new Set()});
      if(child) families.get(key).children.add(child);
    };
    source.forEach(person=>{
      const father=(person.father||[]).map(relation=>aliases.get(normaliseLiteral(relation.id))).find(id=>ids.has(id))||'';
      const mother=(person.mother||[]).map(relation=>aliases.get(normaliseLiteral(relation.id))).find(id=>ids.has(id))||'';
      addFamily(father,mother,person.id);
      (person.spouses||[]).forEach(relation=>{const spouse=aliases.get(normaliseLiteral(relation.id));if(!spouse||!ids.has(spouse)||person.id>spouse) return;const personMale=normalise(person.gender).startsWith('m');addFamily(personMale?person.id:spouse,personMale?spouse:person.id);});
    });
    const familyIds=new Map([...families.keys()].map((key,index)=>[key,`@F${index+1}@`]));
    const lines=['0 HEAD','1 SOUR Glasgow-Surname-Project','1 GEDC','2 VERS 5.5.1','1 CHAR UTF-8'];
    source.forEach(person=>{
      const surname=[...(person.last_names_at_birth||[]),...(person.last_names_current||[])][0]||'',given=surname?person.name.replace(new RegExp(`${surname.replace(/[.*+?^${}()|[\]\\]/g,'\\$&')}$`,'i'),'').trim():person.name;
      lines.push(`0 ${ids.get(person.id)} INDI`,`1 NAME ${given} /${surname}/`);
      if(person.gender) lines.push(`1 SEX ${String(person.gender).charAt(0).toUpperCase()}`);
      if(person.birth){lines.push('1 BIRT',`2 DATE ${person.birth}`);if(person.birth_location) lines.push(`2 PLAC ${person.birth_location}`);}
      if(person.death){lines.push('1 DEAT',`2 DATE ${person.death}`);if(person.death_location) lines.push(`2 PLAC ${person.death_location}`);}
      families.forEach((family,key)=>{if(family.children.has(person.id)) lines.push(`1 FAMC ${familyIds.get(key)}`);if(family.father===person.id||family.mother===person.id) lines.push(`1 FAMS ${familyIds.get(key)}`);});
    });
    families.forEach((family,key)=>{lines.push(`0 ${familyIds.get(key)} FAM`);if(family.father) lines.push(`1 HUSB ${ids.get(family.father)}`);if(family.mother) lines.push(`1 WIFE ${ids.get(family.mother)}`);family.children.forEach(child=>lines.push(`1 CHIL ${ids.get(child)}`));});
    lines.push('0 TRLR');return lines.join('\r\n')+'\r\n';
  }
  function exportTree(format){
    const tree=out.querySelector('.catalogue-one-tree'),source=visibleTreePeople();if(!tree) return;
    if(format==='share'){copyTreeText(treeViewUrl(),'Shareable tree link copied');return;}
    if(format==='print'){window.print();return;}
    if(format==='gedcom'){downloadTreeFile('glasgow-tree.ged','text/plain;charset=utf-8',treeGedcom(source));return;}
    if(format==='html'){
      const cssUrl=new URL('catalogue.css',scriptUrl||location.href).href;
      downloadTreeFile('glasgow-tree.html','text/html;charset=utf-8',`<!doctype html><html><head><meta charset="utf-8"><title>Glasgow family tree</title><link rel="stylesheet" href="${esc(cssUrl)}"></head><body><main>${tree.outerHTML}</main></body></html>`);return;
    }
    if(format==='svg'){
      const items=[...tree.querySelectorAll('[data-tree-person]')].filter(item=>item.offsetParent!==null),height=Math.max(120,items.length*24+50);
      const rows=items.map((item,index)=>`<text x="${20+(Number(item.getAttribute('aria-level'))||1)*22}" y="${35+index*24}" fill="#eef4f1" font-family="sans-serif" font-size="14">${esc(item.dataset.lineage)}</text>`).join('');
      downloadTreeFile('glasgow-tree.svg','image/svg+xml;charset=utf-8',`<svg xmlns="http://www.w3.org/2000/svg" width="1400" height="${height}" viewBox="0 0 1400 ${height}"><rect width="100%" height="100%" fill="#07100e"/><text x="20" y="20" fill="#d4af37" font-family="serif" font-size="16">Glasgow family tree</text>${rows}</svg>`);
    }
  }
  // Project once. The same paths provide parish containment, outlines and hit tests.
  function mapPoint(lat,lon){
    const sin=Math.sin(Math.max(-85,Math.min(85,lat))*Math.PI/180);
    return {x:(lon+180)/360,y:.5-Math.log((1+sin)/(1-sin))/(4*Math.PI)};
  }
  function decodeCatalogueAtlas(layers){
    const shapes=[];
    for(const {transform,arcs,shapes:features} of layers){
      const lines=arcs.map(arc=>{
        let x=0,y=0;
        return arc.map(([dx,dy])=>mapPoint((y+=dy)*transform.scale[1]+transform.translate[1],
                                          (x+=dx)*transform.scale[0]+transform.translate[0]));
      });
      for(const feature of features){
        if(!feature.arcs)continue;
        const polygons=feature.type==='Polygon'?[feature.arcs]:feature.arcs;
        const path=new Path2D();
        let left=1,top=1,right=0,bottom=0;
        for(const polygon of polygons)for(const ring of polygon){
          let first=true;
          for(const id of ring){
            const line=lines[id<0?~id:id];
            for(let i=0;i<line.length;i++){
              const {x,y}=line[id<0?line.length-i-1:i];
              left=Math.min(x,left);right=Math.max(x,right);top=Math.min(y,top);bottom=Math.max(y,bottom);
              if(first)path.moveTo(x,y);else path.lineTo(x,y);
              first=false;
            }
          }
          path.closePath();
        }
        shapes.push({...feature.properties,path,left,top,right,bottom});
      }
    }
    return shapes;
  }
  // Log spacing keeps differences among small groups visible alongside large ones.
  function mapAreaColour(count,maximum){
    const t=maximum>1?Math.log(count)/Math.log(maximum):0;
    return 'rgb('+[201,234,214].map((v,i)=>Math.round(v+([24,112,80][i]-v)*t)).join(',')+')';
  }
  // Search a small cached county silhouette for an uninterrupted label-sized
  // rectangle. Transparent cells include water, holes and gaps between islands.
  function countyLabelBox(shape,w,h,scale,project,free){
    const size=160,unit=Math.max(shape.right-shape.left,shape.bottom-shape.top)/size;
    const step=unit*scale;
    if((shape.right-shape.left)*scale<w+4||(shape.bottom-shape.top)*scale<h+4)return null;
    if(!shape.mask){
      const canvas=document.createElement('canvas');
      canvas.width=canvas.height=size;
      const ctx=canvas.getContext('2d');
      ctx.setTransform(1/unit,0,0,1/unit,-shape.left/unit,-shape.top/unit);
      ctx.fill(shape.path,'evenodd');
      const pixels=ctx.getImageData(0,0,size,size).data;
      shape.mask=new Uint8Array(size*size);
      for(let i=0;i<shape.mask.length;i++)shape.mask[i]=pixels[i*4+3]===255;
    }
    const origin=project({x:shape.left,y:shape.top});
    const heights=new Uint8Array(size);
    const rows=Math.ceil((h+4)/step),cols=Math.ceil((w+4)/step);
    let best=null,score=-Infinity;
    for(let y=0;y<size;y++){
      let run=0;
      for(let x=0;x<size;x++){
        heights[x]=shape.mask[y*size+x]?heights[x]+1:0;
        run=heights[x]>=rows?run+1:0;
        if(run<cols||x+1<size&&shape.mask[y*size+x+1]&&heights[x+1]>=rows-1)continue;
        const cx=(x+1-run/2)*step,cy=(y+1-rows/2)*step;
        const rank=run*step-Math.hypot(cx-(shape.right-shape.left)*scale/2,cy-(shape.bottom-shape.top)*scale/2);
        const box={x:origin.x+cx-w/2,y:origin.y+cy-h/2,w,h};
        if(rank>score&&free(box)){best=box;score=rank}
      }
    }
    return best;
  }
  function mapGroups(markers,shapes,contains,split='parish'){
    const groups=new Map();
    for(const marker of markers){
      const {x,y}=mapPoint(marker.lat,marker.lon);
      const region={ireland:'ie',scotland:'sct'}[marker.country];
      // Some legacy county and country centroids are tagged as localities.
      const wider=marker.broad||marker.level!=='locality'||
        /^(?:County [^,]+, Ireland|Northern Ireland,|Scotland,|England, United Kingdom|[^,]+shire, Scotland,|Outer Hebrides,|Ulster —)/i.test(marker.name)||
        /county-level|regional|electoral-division|province-level|inferred|profile-associated|holding point|fallback/i.test(marker.precision);
      const kind=split==='county'?'county':region;
      // County-only records can match a named boundary without relying on a centroid.
      let boundary;
      if(split==='county'&&wider&&!marker.broad){
        const explicit=marker.name.match(/^(?:County ([^,]+), Ireland|([^,]+shire), (?:Scotland|England|Wales))(?:, United Kingdom)?$/i);
        const countyOnly=/^County-level representative point/i.test(marker.precision)&&
          marker.name.match(/^(?:County )?(.+?) — exact locality unproved/);
        const names=countyOnly?countyOnly[1].split(' / '):explicit?[explicit[1]||explicit[2]]:[];
        if(names.length)boundary=shapes.find(s=>s.kind==='county'&&names.includes(s.name));
      }else if(kind&&!wider){
        // A uniquely named parish outranks an approximate locality pin near a border.
        const explicit=split==='parish'&&marker.name.match(/(?:^|, | — )([^,·—]+?) (?:civil )?parish\b/i);
        if(explicit){
          const named=shapes.filter(s=>s.kind===kind&&s.name.toLowerCase()===explicit[1].trim().toLowerCase());
          if(named.length===1)boundary=named[0];
        }
        if(!boundary)boundary=shapes.find(s=>s.kind===kind&&x>=s.left&&x<=s.right&&y>=s.top&&y<=s.bottom&&contains(s,x,y));
      }
      const key=boundary||marker;
      if(!groups.has(key))groups.set(key,{boundary,region,wider:wider&&!boundary,name:boundary?boundary.name:marker.name,places:[],people:new Set()});
      const group=groups.get(key);
      group.places.push({...marker,x,y});
      marker.people.forEach((_,id)=>group.people.add(id));
    }
    const rows=[...groups.values()];
    for(const row of rows){
      row.places.sort((a,b)=>b.people.size-a.people.size);
      // Keep the label anchored at a supplied point even in a concave area.
      const {x,y}=row.places[0];
      Object.assign(row,{x,y});
    }
    return rows.sort((a,b)=>Number(a.wider)-Number(b.wider)||Number(!!b.boundary)-Number(!!a.boundary)||b.people.size-a.people.size||a.name.localeCompare(b.name));
  }
  function distanceKm(a,b){
    const rad=Math.PI/180;
    const h=Math.sin((b.lat-a.lat)*rad/2)**2+
      Math.cos(a.lat*rad)*Math.cos(b.lat*rad)*Math.sin((b.lon-a.lon)*rad/2)**2;
    return 12742*Math.asin(Math.sqrt(Math.min(1,h)));
  }
  function placeIndex(data,contains){
    const markers=data.points.filter(p=>['ireland','scotland'].includes(p.country)&&
      !p.broad&&Number.isFinite(p.lat)&&Number.isFinite(p.lon)).map((p,i)=>({...p,people:new Map([[i,true]])}));
    const areas=markers.map(p=>({point:p,country:p.country}));
    for(const split of ['county','parish']){
      for(const group of mapGroups(markers,data.atlas,contains,split)){
        for(const i of group.people){
          if(group.boundary)areas[i][split]=group.boundary.name;
          if(group.wider)areas[i].broad=true;
        }
      }
    }
    const names=new Map(),links=new Map(),labels=new Map();
    function add(map,key,value){
      if(!map.has(key))map.set(key,new Set());
      map.get(key).add(value);
    }
    const countyNames=new Map(),parishNames=new Map();
    for(const area of areas){
      const {point,country,county,parish}=area;
      if(county)countyNames.set(normaliseLiteral(county),{county,country});
      if(parish)add(parishNames,normaliseLiteral(parish).replace(/ civil parish$/,''),parishLabel(area));
      if(!county&&!parish)continue;
      for(const [,id] of point.items||[])add(links,id,area);
      if(area.broad)continue;
      for(const label of [point.name,...(point.source_places||[])]){
        const name=label.split(/,| — | · /)[0].replace(/ (?:civil parish|townland|parish)$/i,'');
        if(!name||/^(Ireland|Scotland|Northern Ireland)$/i.test(name))continue;
        add(names,normaliseLiteral(name),area);
        labels.set(normaliseLiteral(name),name);
      }
    }
    // Resolve complete place components, never arbitrary fragments or biography text.
    const cache=new Map();
    function resolve(text){
      if(cache.has(text))return cache.get(text);
      const parts=text.split(/,| — | · /).map(normaliseLiteral);
      const country=parts.includes('scotland')?'scotland':parts.some(p=>p==='ireland'||p==='northern ireland')?'ireland':'';
      const named=parts.map(p=>countyNames.get(p.replace(/^county /,''))).find(a=>a&&(!country||a.country===country));
      const results=[];
      if(country||named){
        const compatible=a=>(!country||country===a.country)&&(!named||a.county===named.county);
        for(const part of parts){
          if(part.startsWith('county '))continue;
          const name=part.replace(/ (?:civil parish|townland|parish)$/,'');
          const options=[...(names.get(name)||[])].filter(compatible);
          if(options.length===1){results.push(options[0]);break}
          // A named parish alone supplies no centrepoint for radius searches.
          const labels=parishNames.get(name);
          if(labels){
            const candidates=areas.filter(a=>compatible(a)&&labels.has(parishLabel(a)));
            if(new Set(candidates.map(parishLabel)).size===1){
              const {county,country,parish}=candidates[0];
              results.push({county,country,parish});break;
            }
          }
        }
        if(!results.length&&named)results.push(named);
      }
      cache.set(text,results);
      return results;
    }
    function associations(person,scope){
      const births=[person.birth_location],deaths=[person.death_location];
      const marriages=[...(person.marriage_locations||[]),...(person.spouses||[]).map(s=>s.marriage_location)];
      const locations=({birth:births,death:deaths,marriage:marriages,record:person.locations||[]})[scope]||
        [...births,...deaths,...marriages,...(person.locations||[])];
      const matches=locations.filter(Boolean).flatMap(resolve);
      if(!scope||scope==='record')for(const g of person.location_groups||[]){
        const country=g.country?.toLowerCase();
        if(country==='scotland'||country==='ireland'){
          const named=countyNames.get(normaliseLiteral(g.area).replace(/^county /,''));
          if(named?.country===country)matches.push(named);
        }
      }
      if(!scope||scope==='record')matches.push(...(links.get(person.id)||[]));
      return matches;
    }
    return {areas,names,labels,associations};
  }
  let placeIndexPromise;
  function loadPlaceIndex(){
    if(!placeIndexPromise)placeIndexPromise=loadCatalogueMapData().then(data=>{
      const ctx=document.createElement('canvas').getContext('2d');
      const index=placeIndex(data,(s,x,y)=>ctx.isPointInPath(s.path,x,y,'evenodd'));
      placeList.replaceChildren(...[...index.labels.values()].sort().map(name=>new Option(name,name)));
      return index;
    }).catch(error=>{placeIndexPromise=null;throw error});
    return placeIndexPromise;
  }
  function countyLabel(area){
    return area.county?area.county+', '+(area.country==='ireland'?'Ireland':'Scotland'):'';
  }
  function parishLabel(area){
    return area.parish?[area.parish,countyLabel(area)].filter(Boolean).join(', '):'';
  }
  function showAreas(index){
    const region=controls.region.value.toLowerCase();
    const areas=index.areas.filter(a=>!['ireland','scotland'].includes(region)||a.country===region);
    function options(select,first,values){
      const selected=select.value;
      const sorted=[...new Set(values.filter(Boolean))].sort((a,b)=>a.localeCompare(b));
      select.replaceChildren(new Option(first,''),...sorted.map(name=>new Option(name,name)));
      if(selected&&!sorted.includes(selected))select.add(new Option(selected,selected));
      select.value=selected;
    }
    options(controls.county,'Any county',areas.map(countyLabel));
    options(controls.parish,'Any parish',areas.filter(a=>!controls.county.value||countyLabel(a)===controls.county.value).map(parishLabel));
  }
  function geographicTest(index,scope,county,parish,centre,radius){
    const near=radius?[...(index.names.get(normaliseLiteral(centre))||[])]:[];
    if(radius&&near.length!==1)throw Error('Choose a single mapped location from the suggestions for a distance search.');
    return person=>index.associations(person,scope).some(area=>
      (!county||countyLabel(area)===county)&&(!parish||parishLabel(area)===parish)&&
      (!radius||area.point&&!area.broad&&distanceKm(near[0].point,area.point)<=radius));
  }
  function loadCatalogueMapData(){
    if(catalogueMapDataPromise) return catalogueMapDataPromise;
    const base=scriptUrl||window.location.href;
    const asset=path=>new URL(path,base).href;
    catalogueMapDataPromise=Promise.all([
      fetch(asset('../assets/research/map-points.json'),{headers:{Accept:'application/json'}}).then(response=>{if(!response.ok) throw new Error(`Map points returned ${response.status}`);return response.json();}),
      fetch(asset('../assets/v3/map-country-associations.json'),{headers:{Accept:'application/json'}}).then(response=>response.ok?response.json():[]).catch(()=>[]),
      fetch(asset('catalogue-atlas.json?v=1')).then(response=>{
        if(!response.ok)throw new Error('Map boundaries unavailable');
        return response.json();
      })
    ]).then(([points,broad,atlas])=>({
      points:[...points,...broad.map(point=>({...point,broad:true}))],
      atlas:decodeCatalogueAtlas(atlas)
    })).catch(error=>{catalogueMapDataPromise=null;throw error});
    return catalogueMapDataPromise;
  }
  async function catalogueMapModel(source,dataOverride=null){
    const data=dataOverride||await loadCatalogueMapData(),byId=new Map(source.map(person=>[String(person.id),person])),markers=new Map(),mappedPeople=new Set();
    data.points.forEach(point=>{
      if(point.lat===null||point.lat===undefined||point.lon===null||point.lon===undefined||String(point.lat).trim()===''||String(point.lon).trim()==='') return;
      const lat=Number(point.lat),lon=Number(point.lon);
      if(!Number.isFinite(lat)||!Number.isFinite(lon)||lat<-90||lat>90||lon<-180||lon>180) return;
      const matches=new Map();
      (point.items||[]).forEach(item=>{const person=byId.get(String(Array.isArray(item)?item[1]:'') );if(person) matches.set(person.id,person);});
      if(!matches.size) return;
      const key=[lat,lon,point.name||'',point.precision||'',point.country,point.level,!!point.broad].join('|');
      const suppliedPrecision=String(point.precision||'').trim();
      const precision=point.broad&&!/fallback|approximate|representative|country[- ]?level/i.test(suppliedPrecision)
        ?`Approximate country-level representative point · ${suppliedPrecision||'country association'}`
        :(suppliedPrecision||'Supplied representative point');
      if(!markers.has(key)) markers.set(key,{lat,lon,country:point.country,level:point.level,name:point.name||'Supplied location',precision,people:new Map(),broad:Boolean(point.broad)});
      const marker=markers.get(key);matches.forEach((person,id)=>{marker.people.set(id,person);mappedPeople.add(id);});
    });
    const rows=[...markers.values()].sort((a,b)=>a.name.localeCompare(b.name,undefined,{sensitivity:'base'}));
    return {atlas:data.atlas,markers:rows,mappedPeople,unmapped:source.length-mappedPeople.size,total:source.length};
  }
  // Build a forest from this area's filtered people only. Prefer the strongest
  // recorded link when both parents are visible, so every person appears once.
  function mapFamilies(people){
    const nodes=[...people.values()].map(person=>({person,children:[]}));
    nodes.sort((a,b)=>(a.person.birth_year||Infinity)-(b.person.birth_year||Infinity)||
      a.person.name.localeCompare(b.person.name));
    const lookup=new Map();
    for(const node of nodes){
      for(const id of [node.person.id,...(node.person.profile_ids||[])]){
        if(id)lookup.set(normaliseLiteral(id),node);
      }
    }
    for(const node of nodes){
      const links=[...(node.person.father||[]),...(node.person.mother||[])]
        .filter(link=>link.id&&!link.outside_export&&treeConfidenceRank(link)>0&&relationConfidence(link).key!=='non_biological')
        .sort((a,b)=>treeConfidenceRank(b)-treeConfidenceRank(a));
      for(const link of links){
        const parent=lookup.get(normaliseLiteral(link.id));
        if(!parent)continue;
        let ancestor=parent;
        while(ancestor&&ancestor!==node)ancestor=ancestor.parent;
        if(ancestor)continue;
        node.parent=parent;
        node.evidence=relationConfidence(link);
        parent.children.push(node);
        break;
      }
    }
    return nodes.filter(node=>!node.parent);
  }
  function mapPeopleList(people,locations=null,compact=false){
    const year=date=>String(date||'').replace(/(\d{4})-\d\d-\d\d/g,'$1')
      .replace('before ','bef. ').replace('after ','aft. ');
    const render=nodes=>`<ul class="atlas-people">${nodes.map(({person,evidence,children})=>{
      const years=[person.birth,person.death].filter(Boolean).join(' – ');
      const places=locations?.get(person.id);
      const note=evidence&&!['proved','dna_confirmed'].includes(evidence.key)?evidence.label:'';
      const birth=year(person.birth||person.birth_year);
      const death=year(person.death||person.death_year);
      const date=birth||(death?'d. '+death:'year unknown');
      const title=[person.name,years,note].filter(Boolean).join(' · ');
      const detail=[person.birth!==birth&&person.birth,person.death&&(birth||person.death!==death)?'d. '+person.death:'',note,places?.join(', ')].filter(Boolean).join(' · ');
      return `<li><a href="${esc(personUrl(person))}" title="${esc(title)}"${compact?' style="display:flex;gap:3px"':''}>${compact?`<b style="font-weight:inherit;overflow:hidden;text-overflow:ellipsis">${esc(person.name)}</b>`:esc(person.name)} <span style="flex:none;white-space:nowrap">(${esc(date)})${compact&&note?' ?':''}</span></a>${compact||!detail?'':`
        <small>${esc(detail)}</small>`}
        ${children.length?render(children):''}</li>`;
    }).join('')}</ul>`;
    return render(mapFamilies(people));
  }
  function catalogueMapMarkup(model){
    const summary=`All regions · ${model.mappedPeople.size.toLocaleString()} of ${model.total.toLocaleString()} people mapped · ${model.unmapped.toLocaleString()} unmapped`;
    return `<section class="catalogue-map-view" aria-label="Map of filtered people">
      <div class="catalogue-map-summary">
        <div class="atlas-regions" role="group" aria-label="Map region">
          <button type="button" data-region="ie">Ireland</button><button type="button" data-region="sct">Scotland</button><button type="button" data-region="all">Worldwide</button>
        </div>
        <div class="atlas-regions" role="group" aria-label="Split map by">
          <button type="button" data-split="parish">Parish</button><button type="button" data-split="county">County / Region</button>
        </div>
        <strong>${summary}</strong>
      </div>
      <div class="catalogue-map-layout">
        <div class="catalogue-map-stage">
          <canvas class="catalogue-map-canvas" id="catalogue-map-canvas" tabindex="0" role="img" aria-label="Mapped places. Use arrow keys to pan, plus and minus to zoom, or choose a place in the list."></canvas>
          <div class="atlas-labels"></div>
          <div class="catalogue-map-tooltip" hidden></div>
          <div class="catalogue-map-controls" role="group" aria-label="Map controls">
            <button type="button" data-action="plus" aria-label="Zoom in">+</button><button type="button" data-action="minus" aria-label="Zoom out">−</button><button type="button" data-action="fit" aria-label="Fit current view">Fit</button><button type="button" data-action="overview" hidden>‹ All results</button>
          </div>
          <div class="atlas-key" style="display:grid;gap:5px">
            <div style="display:flex;align-items:center;gap:8px"><span>Civil parish</span><span>Place</span><span>Broad or uncertain</span></div>
            <div data-colour-key></div>
          </div>
          <p class="catalogue-map-boot" hidden>No mapped places in this selection.</p>
        </div>
        <aside class="catalogue-map-sidebar" aria-label="Mapped locations">
          <input type="search" aria-label="Find a parish or place" placeholder="Find a parish or place">
          <div class="atlas-directory"></div>
        </aside>
      </div>
      <div class="atlas-notes">Darker greens show more distinct people on a logarithmic scale. The scale covers the filtered region. Indented names are children of the person above. For links marked ?, see the evidence rating in the list. Choose civil parishes in Scotland and Ireland or historic counties in Britain and Ireland. Places outside these boundaries stay separate. Coordinates and precision are inherited from the research map. A point may be approximate and does not establish residence.
        <details><summary>Map sources</summary>Irish boundaries and water © <a href="https://www.openstreetmap.org/copyright">OpenStreetMap contributors</a> (ODbL), via Townlands.ie and Geofabrik.
        Scottish civil parishes (1930) © Crown copyright, National Records of Scotland, <a href="https://www.nationalarchives.gov.uk/doc/open-government-licence/version/3/">OGL</a>.
        British counties from the Historic County Borders Project. World outlines from Natural Earth.
        <a href="${esc(new URL('catalogue-atlas.json',scriptUrl).href)}">Download boundary data</a>.</details>
      </div></section>`;
  }
  function installCatalogueMap(model,browsing){
    const root=out.querySelector('.catalogue-map-view'),canvas=root.querySelector('canvas'),ctx=canvas.getContext('2d');
    const sidebar=root.querySelector('aside'),directory=sidebar.querySelector('.atlas-directory'),search=sidebar.querySelector('input');
    const tooltip=root.querySelector('.catalogue-map-tooltip'),empty=root.querySelector('.catalogue-map-boot');
    const labelsLayer=root.querySelector('.atlas-labels'),cards=new WeakMap();
    const shapes=model.atlas;
    const regroup=()=>mapGroups(model.markers,shapes,(s,x,y)=>ctx.isPointInPath(s.path,x,y,'evenodd'),mapSplit);
    let groups=regroup();
    const available=code=>groups.some(group=>group.region===code);
    // A single overseas association shouldn't pull a local search out to world scale.
    const dominant=['ie','sct'].filter(code=>{
      const ids=new Set(groups.filter(g=>g.region===code).flatMap(g=>[...g.people]));
      return ids.size&&ids.size>=model.mappedPeople.size*.8;
    });
    let region=mapRegion||(browsing&&available('ie')?'ie':dominant.length===1?dominant[0]:'all');
    const overviewButton=root.querySelector('[data-action="overview"]');
    let neighbours=[],areaColours=new Map();
    let visible=[],selected=null,place=null,hits=[],pointer=null,pending=false;
    let width,height,dpr,cx,cy,scale;
    const shortName=name=>name.split(/,| · | — | (?:civil parish|townland|County)\b/i)[0];
    const queue=()=>{
      if(pending)return;
      pending=true;
      requestAnimationFrame(()=>{pending=false;if(canvas.isConnected)draw()});
    };
    const project=({x,y})=>({x:width/2+(x-cx)*scale,y:height/2+(y-cy)*scale});
    function zoom(factor,x=width/2,y=height/2){
      const next=Math.max(230,Math.min(8000000,scale*factor));
      cx+=(x-width/2)*(1/scale-1/next);cy+=(y-height/2)*(1/scale-1/next);
      scale=next;
      tooltip.hidden=true;queue();
    }
    function fit(){
      let points=visible.flatMap(g=>g.places);
      const filtered=search.value||(!browsing&&visible.length<=15);
      if(filtered&&region!=='all'&&visible.some(g=>g.boundary)){
        points=visible.filter(g=>!g.wider).flatMap(g=>g.places);
      }
      if(filtered)for(const {boundary:s} of visible){
        if(s)points.push({x:s.left,y:s.top},{x:s.right,y:s.bottom});
      }
      const focus=selected||(filtered&&visible.length===1?visible[0]:null);
      if(focus){
        const s=focus.boundary;
        points=s?[{x:s.left,y:s.top},{x:s.right,y:s.bottom}]:focus.places;
      }else if((!filtered||!points.length)&&region==='ie')points=[mapPoint(55.5,-10.65),mapPoint(51.38,-5.4)];
      else if((!filtered||!points.length)&&region==='sct')points=[mapPoint(60.9,-8.65),mapPoint(54.6,-.7)];
      if(!points.length)points=[mapPoint(65,-145),mapPoint(-48,175)];
      const xs=points.map(p=>p.x),ys=points.map(p=>p.y);
      const left=Math.min(...xs),right=Math.max(...xs),top=Math.min(...ys),bottom=Math.max(...ys);
      cx=(left+right)/2;cy=(top+bottom)/2;
      scale=Math.min(focus?.wider?36000:1700000,(width-68)/Math.max(right-left,.00001),(height-82)/Math.max(bottom-top,.00001));
      zoom(1);
    }
    let expandedPoints=null,returnView=null;
    function list(){
      expandedPoints=null;
      const term=normaliseLiteral(search.value);
      visible=groups.filter(g=>(region==='all'||g.region===region)&&(!term||
        [g.name,...g.places.map(p=>p.name)].some(name=>normaliseLiteral(name).includes(term))));
      const hint=mapSplit==='county'?'Find a county, region or place':'Find a parish or place';
      search.placeholder=hint;
      search.setAttribute('aria-label',hint);
      root.querySelector('.atlas-key span').textContent=mapSplit==='county'?'County / Region':'Civil parish';
      root.querySelectorAll('[data-split]').forEach(button=>button.setAttribute('aria-pressed',String(button.dataset.split===mapSplit)));
      neighbours=selected?groups.filter(g=>g!==selected&&(region==='all'||g.region===region)):[];
      // Base the scale on the filtered region, independent of camera and drill-down.
      const areas=groups.filter(g=>g.boundary&&(region==='all'||g.region===region));
      const maximum=areas.reduce((n,g)=>Math.max(n,g.people.size),0);
      areaColours=new Map(areas.map(g=>[g.boundary,mapAreaColour(g.people.size,maximum)]));
      const key=root.querySelector('[data-colour-key]');
      key.hidden=!maximum;
      const ramp=maximum>1?'linear-gradient(to right,'+mapAreaColour(1,maximum)+','+mapAreaColour(maximum,maximum)+')':mapAreaColour(1,1);
      key.innerHTML=`<div style="display:flex;align-items:center;gap:6px">People · 1
        <i style="flex:1;height:9px;border-radius:3px;background:${ramp}"></i>
        ${maximum>1?maximum.toLocaleString():''}</div>`;
      overviewButton.hidden=!selected;
      search.hidden=!!selected;
      empty.hidden=!!visible.length;
      if(!visible.length)empty.textContent=search.value?'No places match this map search.':
        region==='all'?'No mapped places in this selection.':`No mapped places in ${region==='ie'?'Ireland':'Scotland'} for these filters.`;
      renderDirectory(visible,false);
      root.querySelectorAll('[data-region]').forEach(button=>{
        button.disabled=button.dataset.region!==region&&button.dataset.region!=='all'&&!available(button.dataset.region);
        button.setAttribute('aria-pressed',String(button.dataset.region===region));
      });
      fit();
    }
    // Camera updates must never refit the map or replace a focused list on
    // every animation frame. Update only when the visible set changes.
    function followMap(points){
      if(points===expandedPoints||points&&expandedPoints&&points.length===expandedPoints.length&&
        points.every((p,i)=>p===expandedPoints[i]))return;
      expandedPoints=points;
      if(!points){renderDirectory(visible,false);return}
      const inView=new Set(points);
      const areas=[];
      for(const group of visible){
        const places=group.places.filter(p=>inView.has(p));
        if(!places.length)continue;
        const people=new Map(),locations=new Map();
        for(const point of places)for(const [id,person] of point.people){
          people.set(id,person);
          if(!locations.has(id))locations.set(id,[]);
          locations.get(id).push(shortName(point.name));
        }
        areas.push({...group,places,people,locations,group});
      }
      renderDirectory(areas,true);
    }
    function renderDirectory(areas,expanded){
      const count=areas.filter(g=>g.boundary).length;
      const peopleHere=new Set(areas.flatMap(g=>[...g.people.keys()])).size;
      const totalPlaces=areas.reduce((n,g)=>n+g.places.length,0);
      const heading=selected?`<button class="atlas-back" type="button" data-back>‹ ${place&&selected.boundary?esc(selected.name):'All results'}</button>`:
        `<h3>${expanded?'In view':count?count+(mapSplit==='county'?(count===1?' county':' counties'):(count===1?' civil parish':' civil parishes')):'Locations'}</h3><p>${totalPlaces} location${totalPlaces===1?'':'s'} · ${peopleHere.toLocaleString()} ${peopleHere===1?'person':'people'}</p>`;
      let body='';
      if(place){
        body=`<h3>${esc(place.name)}</h3><p>${esc(place.precision)}<br>${place.lat.toFixed(4)}, ${place.lon.toFixed(4)}</p>
          ${mapPeopleList(place.people)}`;
      }else{
        if(selected)body=`<h3>${esc(selected.name)}</h3><p>${mapSplit==='county'?'County / Region':'Civil parish'} · ${selected.people.size.toLocaleString()} ${selected.people.size===1?'person':'people'}</p>`;
        const rows=selected?selected.places:areas;
        if(expanded&&!rows.length)body='<p>Pan or zoom out to find mapped places.</p>';
        body+='<div class="catalogue-map-location-list">'+rows.map((row,i)=>{
          const detail=row.boundary?row.places.map(m=>shortName(m.name)).join(', '):row.precision||row.places[0].precision;
          const section=selected||row.boundary?'':row.wider?'Broad or uncertain':'Other places';
          const first=section&&(!i||rows[i-1].boundary||rows[i-1].wider!==row.wider);
          const index=expanded?visible.indexOf(row.group):i;
          const names=expanded||selected?mapPeopleList(row.people,row.places?.length>1?row.locations:null):'';
          return `${first?`<h3>${section}</h3>`:''}<button type="button" class="catalogue-map-location" data-item="${index}"><strong>${esc(row.name)}</strong><small>${esc(detail)}</small><b>${row.people.size.toLocaleString()}</b></button>${names}`;
        }).join('')+'</div>';
      }
      directory.innerHTML=heading+body;
      sidebar.scrollTop=0;
    }
    function select(row,fromMap=false){
      if(!row)return;
      if(!selected)returnView={cx,cy,scale};
      if(row.places&&!visible.includes(row)){
        search.value='';
        returnView=null;
      }
      if(row.places){
        selected=row;place=row.boundary?null:row.places[0];
      }else{
        if(!selected)selected=visible.find(group=>group.places.includes(row));
        place=row;
      }
      list();
      const back=directory.querySelector('[data-back]');
      back.focus({preventScroll:true});
      if(fromMap&&sidebar.getBoundingClientRect().top>innerHeight-180)sidebar.scrollIntoView({block:'nearest'});
    }
    function overviewMap(){
      selected=place=null;
      tooltip.hidden=true;
      list();
      if(returnView){
        ({cx,cy,scale}=returnView);returnView=null;queue();
      }
      canvas.focus({preventScroll:true});
    }
    root.addEventListener('click',e=>{
      const button=e.target.closest('button');
      if(!button)return;
      const data=button.dataset;
      if(data.split&&data.split!==mapSplit){
        mapSplit=data.split;
        root.closest('.catalogue-map-panel').dataset.split=mapSplit;
        groups=regroup();
        selected=place=returnView=null;
        search.value='';
        list();
        updateUrl();
      }
      if(data.region){
        mapRegion=region=data.region;
        root.closest('.catalogue-map-panel').dataset.regionChoice=region;
        selected=place=returnView=null;search.value='';
        list();updateUrl();
      }
      if(data.action==='plus')zoom(1.6);
      if(data.action==='minus')zoom(1/1.6);
      if(data.action==='fit')fit();
      if(data.action==='overview')overviewMap();
      if('item' in data)select((selected?selected.places:visible)[Number(data.item)]);
      if('back' in data){
        if(!place||!selected.boundary)overviewMap();
        else{place=null;list()}
        (selected?directory.querySelector('[data-back]'):search).focus({preventScroll:true});
      }
    });
    search.addEventListener('input',list);
    function nameCard(row,people){
      if(!cards.has(row)){
        const el=document.createElement('div');
        el.className='atlas-names';
        el.setAttribute('role','group');el.setAttribute('aria-label',row.name);
        el.innerHTML=mapPeopleList(people,null,true);
        // Measure once, including indentation and any dates for namesakes.
        labelsLayer.append(el);
        cards.set(row,{el,width:el.offsetWidth+2,height:el.offsetHeight});
        el.remove();
      }
      return cards.get(row);
    }
    function draw(){
      const water='#d5e9eb',land='#faf6e8';
      ctx.setTransform(dpr,0,0,dpr,0,0);
      ctx.fillStyle=water;ctx.fillRect(0,0,width,height);
      const onScreen=s=>s.right>=cx-width/2/scale&&s.left<=cx+width/2/scale&&s.bottom>=cy-height/2/scale&&s.top<=cy+height/2/scale;
      const layers=shapes.filter(onScreen);
      const showPlaces=mapSplit==='parish'&&scale>115000&&!selected;
      const rows=selected?[...selected.places,...neighbours.filter(g=>!g.boundary)]:showPlaces?visible.flatMap(g=>g.boundary?g.places:[g]):visible;
      const boundaries=new Set((selected?[selected,...neighbours]:visible).map(g=>g.boundary).filter(Boolean));
      ctx.save();ctx.translate(width/2,height/2);ctx.scale(scale,scale);ctx.translate(-cx,-cy);
      ctx.lineJoin='round';
      function paint(s,fill,line,weight){
        if(fill){ctx.fillStyle=fill;ctx.fill(s.path,'evenodd')}
        if(line){ctx.strokeStyle=line;ctx.lineWidth=weight/scale;ctx.stroke(s.path)}
      }
      for(const s of layers)if(s.kind==='world')paint(s,land,'#adbdb1',.7);
      const counties=layers.filter(s=>s.kind==='county');
      for(const s of counties)paint(s,null,'#b6d5d8',5);
      for(const s of counties)paint(s,land,'#a9b7a6',.8);
      for(const s of layers){
        if(mapSplit==='parish'&&(s.kind==='ie'||s.kind==='sct')&&scale>14000)
          paint(s,null,scale>42000?'#bec9b7':'#dedfcd',scale>42000 ? .7 : .45);
        if(boundaries.has(s)){
          paint(s,areaColours.get(s),null,0);
        }
      }
      // A light seam separates adjacent dark fills with similar totals.
      for(const s of layers)if(boundaries.has(s))paint(s,null,'#edf8ef',2.5);
      for(const s of layers)if(boundaries.has(s))paint(s,null,'#367b68',.8);
      if(selected?.boundary){
        paint(selected.boundary,null,'#fff',5);
        paint(selected.boundary,null,'#103f34',2.5);
      }
      for(const s of layers)if(s.kind==='lake')paint(s,water,'#99bec2',.8);
      ctx.restore();

      hits=[];
      const used=[{x:0,y:0,w:selected?220:132,h:58},{x:0,y:height-70,w:285,h:70},{x:width-82,y:height-44,w:82,h:44}];
      const free=box=>box.x>4&&box.y>4&&box.x+box.w<width-4&&box.y+box.h<height-4&&
        !used.some(b=>box.x<b.x+b.w+4&&box.x+box.w+4>b.x&&box.y<b.y+b.h+4&&box.y+box.h+4>b.y);
      const pins=rows.map(row=>({row,...project(row)})).filter(p=>p.x>=0&&p.y>=0&&p.x<=width&&p.y<=height);
      followMap(showPlaces?pins.map(({row})=>row.places?.[0]||row):null);
      const labels=[];
      const overview=!selected&&pins.length>15;
      const labelOrder=scale<4500?[...pins].sort((a,b)=>b.row.people.size-a.row.people.size):pins;
      ctx.textBaseline='middle';ctx.textAlign='left';ctx.font='600 12px system-ui';
      // Reserve interior labels before placing callouts for smaller counties.
      const inside=new Set();
      if(mapSplit==='county'&&!selected)for(const pin of labelOrder){
        const {row}=pin;
        if(!row.boundary)continue;
        const name=row.name,count=row.people.size.toLocaleString();
        const badge=Math.max(20,ctx.measureText(count).width+10);
        const w=Math.ceil(ctx.measureText(name).width)+badge+14;
        const box=countyLabelBox(row.boundary,w,24,scale,project,free);
        if(!box)continue;
        inside.add(row);
        used.push(box);
        labels.push({pin,box,name,count,badge});
        hits.push({...box,row});
      }
      // Keep small counties' callouts clear of neighbouring highlighted areas.
      function overlapsNeighbour(box,row){
        if(mapSplit!=='county'||!row.boundary)return false;
        const y=cy+(box.y+box.h/2-height/2)/scale;
        for(const s of boundaries){
          if(s===row.boundary||y<s.top||y>s.bottom)continue;
          for(const offset of [6,box.w/2,box.w-6]){
            const x=cx+(box.x+offset-width/2)/scale;
            if(x>=s.left&&x<=s.right&&ctx.isPointInPath(s.path,x,y,'evenodd'))return true;
          }
        }
        return false;
      }
      // Prefer large groups. Move only the label, keeping each pin on its point.
      for(const pin of labelOrder){
        if(inside.has(pin.row))continue;
        const {row,x,y}=pin;
        const name=shortName(row.name);
        if(overview&&!showPlaces){
          if(name==='Country-level location')continue;
          const near=labels.filter(l=>Math.hypot(l.pin.x-x,l.pin.y-y)<(width<480?41:49));
          if(near.length>=(width<480?1:2)||labels.length>=(width<480?10:20))continue;
        }
        const count=row.people.size.toLocaleString();
        const badge=Math.max(20,ctx.measureText(count).width+10);
        const headingWidth=Math.ceil(ctx.measureText(name).width)+badge+14;
        const people=row.places?row.places[0].people:row.people;
        // Reserve a collision-free rectangle for the whole list. At crowded
        // points fall back to the label; the directory always has every name.
        const preview=(showPlaces||selected&&!row.places)&&people.size*20<height*.45?nameCard(row,people):null;
        const offsets=overview?[0,-35,35,-70,70]:[0,-29,29,-58,58,-87,87];
        let box=null,card=null;
        for(const rich of preview?[true,false]:[false]){
          const w=rich?Math.max(headingWidth,preview.width):headingWidth;
          const h=24+(rich?preview.height:0);
          placement:for(const extra of rich?[0,32,64,96]:[0])for(const dy of offsets){
            const gap=(overview?15:9)+Math.abs(dy)*.5+extra;
            const choices=[x+gap,x-gap-w];
            if(x<width/2)choices.reverse();
            if(!extra&&Math.abs(dy)>h/2+6)choices.push(x-w/2);
            box=choices.map(left=>({x:left,y:y+dy-h/2,w,h})).find(b=>free(b)&&!overlapsNeighbour(b,row)&&
              (!(rich||overview&&labels.length>=2)||!pins.some(p=>p.x>b.x-3&&p.x<b.x+b.w+3&&p.y>b.y-3&&p.y<b.y+b.h+3)));
            if(box)break placement;
          }
          if(!box)continue;
          if(rich){
            card=preview.el;
            card.style.cssText=`left:${box.x}px;top:${box.y+24}px;width:${w}px`;
          }
          used.push({x:box.x-4,y:box.y-3,w:w+8,h:h+6});
          labels.push({pin,box,name,count,badge,card});hits.push({...box,row});
          break;
        }
      }
      const active=new Set(labels.map(l=>l.card).filter(Boolean));
      for(const el of [...labelsLayer.children])if(!active.has(el))el.remove();
      for(const el of active)if(!el.isConnected)labelsLayer.append(el);
      function context(text,point,color,font){
        ctx.font=font;
        const w=ctx.measureText(text).width;
        const box={x:point.x-w/2,y:point.y-8,w,h:16};
        if(free(box)){ctx.fillStyle=color;ctx.fillText(text,box.x,point.y);used.push(box)}
      }
      if(scale>13000){
        for(const [name,lat,lon] of [['Atlantic Ocean',53.8,-11.6],['Irish Sea',53.6,-4.95],['North Channel',55.15,-5.5],['North Sea',57,-1],['Celtic Sea',51.55,-6.9]]){
          context(name,project(mapPoint(lat,lon)),'#497b86','italic 15px Georgia');
        }
        for(const s of counties){
          if(boundaries.has(s)||(s.right-s.left)*scale<65)continue;
          const x=(s.left+s.right)/2,y=(s.top+s.bottom)/2;
          const point=project({x,y});
          if(ctx.isPointInPath(s.path,x,y,'evenodd')&&!pins.some(p=>Math.abs(p.x-point.x)<36&&Math.abs(p.y-point.y)<12))
            context(s.name.toUpperCase(),point,'#798475','500 10px system-ui');
        }
      }
      if(mapSplit==='parish'&&scale>150000){
        for(const s of layers){
          if(!['ie','sct'].includes(s.kind)||boundaries.has(s)||(s.right-s.left)*scale<85)continue;
          const x=(s.left+s.right)/2,y=(s.top+s.bottom)/2;
          if(ctx.isPointInPath(s.path,x,y,'evenodd'))context(s.name,project({x,y}),'#687c69','italic 14px Georgia');
        }
      }
      const color=row=>row.wider?'#975718':row.boundary?'#125f50':'#275a85';
      ctx.lineWidth=1;
      for(const {pin,box} of labels){
        if(inside.has(pin.row))continue;
        ctx.strokeStyle=color(pin.row);ctx.beginPath();ctx.moveTo(pin.x,pin.y);
        ctx.lineTo(Math.max(box.x,Math.min(pin.x,box.x+box.w)),box.y+box.h/2);ctx.stroke();
      }
      for(const {row,x,y} of pins.reverse()){
        if(inside.has(row))continue;
        ctx.fillStyle=color(row);ctx.strokeStyle='#fff';ctx.lineWidth=1.5;
        ctx.beginPath();ctx.arc(x,y,row===place?7:overview?3.5:4.5,0,2*Math.PI);ctx.fill();ctx.stroke();
        hits.push({row,x:x-6,y:y-6,w:12,h:12});
      }
      for(const {pin,box:{x,y,w},name,count,badge,card} of labels){
        const h=24;
        const ink=color(pin.row);
        ctx.fillStyle='#fffffc';ctx.strokeStyle='#99b4aa';ctx.lineWidth=.7;
        ctx.shadowColor='#183c3528';ctx.shadowBlur=4;ctx.shadowOffsetY=1;
        ctx.beginPath();ctx.roundRect(x,y,w,h,card?[6,6,0,0]:6);ctx.fill();ctx.shadowColor='transparent';ctx.stroke();
        ctx.fillStyle=ink;ctx.beginPath();ctx.roundRect(x+w-badge,y,badge,h,[0,6,card?0:6,0]);ctx.fill();
        ctx.font='600 12px system-ui';ctx.fillText(name,x+7,y+h/2);
        ctx.fillStyle='white';ctx.textAlign='center';ctx.fillText(count,x+w-badge/2,y+h/2);ctx.textAlign='left';
      }
      const pixelsPerKm=scale*Math.cosh((.5-cy)*2*Math.PI)/40075;
      const km=[.1,.2,.5,1,2,5,10,20,50,100,200,500,1000,2000,5000].filter(n=>n*pixelsPerKm<65).pop();
      if(km&&width>340){
        ctx.textAlign='right';ctx.fillStyle='#254c52';ctx.font='600 11px system-ui';
        ctx.fillText(km+' km',width-15,height-25);ctx.fillRect(width-15-km*pixelsPerKm,height-16,km*pixelsPerKm,2);
      }
    }
    const local=e=>{const rect=canvas.getBoundingClientRect();return {x:e.clientX-rect.left,y:e.clientY-rect.top}};
    function hit({x,y}){
      const pin=hits.find(b=>x>=b.x&&x<=b.x+b.w&&y>=b.y&&y<=b.y+b.h);
      if(pin)return pin.row;
      const px=cx+(x-width/2)/scale,py=cy+(y-height/2)/scale;
      return (selected?neighbours:visible).find(({boundary:s})=>s&&px>=s.left&&px<=s.right&&py>=s.top&&py<=s.bottom&&ctx.isPointInPath(s.path,px,py,'evenodd'));
    }
    canvas.parentElement.addEventListener('wheel',e=>{
      e.preventDefault();const {x,y}=local(e);zoom(e.deltaY<0?1.24:1/1.24,x,y);
    },{passive:false});
    canvas.addEventListener('pointerdown',e=>{
      canvas.setPointerCapture(e.pointerId);pointer={...local(e),cx,cy};tooltip.hidden=true;
    });
    canvas.addEventListener('pointermove',e=>{
      const {x,y}=local(e);
      if(pointer){
        const dx=x-pointer.x,dy=y-pointer.y;
        if(Math.abs(dx)+Math.abs(dy)>4)pointer.dragged=true;
        if(pointer.dragged){cx=pointer.cx-dx/scale;cy=pointer.cy-dy/scale;queue()}
        return;
      }
      const row=hit({x,y});
      canvas.style.cursor=row?'pointer':'grab';tooltip.hidden=!row;
      if(row){
        tooltip.textContent=row.name+' · '+row.people.size.toLocaleString()+(row.people.size===1?' person':' people');
        if(row.boundary)tooltip.textContent+=' · '+row.places.map(p=>shortName(p.name)).slice(0,3).join(', ');
        tooltip.style.left=Math.max(6,Math.min(width-240,x+10))+'px';
        tooltip.style.top=Math.max(6,y-54)+'px';
      }
    });
    canvas.addEventListener('pointerup',e=>{
      if(pointer&&!pointer.dragged){
        const row=hit(local(e));
        if(row)select(row,true);
        else if(selected)overviewMap();
      }
      pointer=null;
    });
    canvas.addEventListener('pointercancel',()=>{pointer=null});
    canvas.addEventListener('pointerleave',()=>{tooltip.hidden=true});
    root.addEventListener('keydown',e=>{
      if(e.key==='Escape'&&selected){e.preventDefault();overviewMap()}
    });
    canvas.addEventListener('keydown',e=>{
      const keys={ArrowLeft:[-1,0],ArrowRight:[1,0],ArrowUp:[0,-1],ArrowDown:[0,1]};
      if(keys[e.key]){cx+=keys[e.key][0]*70/scale;cy+=keys[e.key][1]*70/scale;queue()}
      else if(e.key==='Home')fit();
      else if(['+','=','-'].includes(e.key))zoom(e.key==='-'?1/1.6:1.6);
      else return;
      e.preventDefault();
    });
    function resize(){
      const rect=canvas.getBoundingClientRect();
      width=rect.width;height=rect.height;dpr=Math.min(devicePixelRatio||1,2);
      canvas.width=width*dpr;canvas.height=height*dpr;
      fit();
    }
    disconnectCatalogueMap();
    catalogueMapResizeObserver=new ResizeObserver(resize);
    catalogueMapResizeObserver.observe(canvas);resize();list();
  }
  // Keep the map and its camera intact when only the table order or page changes.
  function prepareResults(found,browsing){
    const previous=out.querySelector('.catalogue-map-panel');
    if(previous?.matchesResults(found,browsing))return previous.nextElementSibling;
    disconnectCatalogueMap();
    out.innerHTML=`<div class="catalogue-map-panel">
      <button type="button" class="catalogue-map-toggle" aria-controls="catalogue-map-body">
        <svg viewBox="0 0 48 36" width="48" height="36" fill="none" aria-hidden="true">
          <path d="M2 8l14-5 16 5 14-5v25l-14 5-16-5-14 5Z" fill="#cde6d7" stroke="currentColor" stroke-linejoin="round"/>
          <path d="M16 3v25l16 5V8Z" fill="#f6f3dc" stroke="currentColor"/>
          <path d="M24 25s8-8 8-14a8 8 0 0 0-16 0c0 6 8 14 8 14Z" fill="currentColor" stroke="white"/>
          <circle cx="24" cy="11" r="3" fill="white"/>
        </svg>
        <strong>Map of results</strong><span></span>
      </button>
      <div id="catalogue-map-body" hidden></div>
    </div><div class="catalogue-table-results"></div>`;
    const panel=out.firstElementChild,button=panel.querySelector('button'),body=panel.lastElementChild;
    const ids=found&&new Set(found.map(p=>p.id));
    panel.matchesResults=(rows,all)=>ids&&rows&&all===browsing&&button.getAttribute('aria-expanded')===String(mapExpanded)&&
      panel.dataset.split===mapSplit&&panel.dataset.regionChoice===mapRegion&&rows.length===ids.size&&rows.every(p=>ids.has(p.id));
    async function display(){
      resultsArea.classList.toggle('map-open',mapExpanded);
      panel.dataset.split=mapSplit;
      panel.dataset.regionChoice=mapRegion;
      button.setAttribute('aria-expanded',String(mapExpanded));
      button.querySelector('span').textContent=mapExpanded?'Collapse map':'Expand map';
      body.hidden=!mapExpanded;
      if(!mapExpanded){
        disconnectCatalogueMap();
        body.replaceChildren();
        return;
      }
      const loading=document.createElement('p');
      loading.textContent='Loading map…';
      loading.setAttribute('role','status');
      body.replaceChildren(loading);
      try{
        const mapRows=await geographicRows(found,mapPeopleUrl,()=>loading.isConnected);
        if(!loading.isConnected)return;
        const model=await catalogueMapModel(mapRows);
        if(!loading.isConnected)return;
        body.innerHTML=catalogueMapMarkup(model);
        installCatalogueMap(model,browsing);
      }catch(error){
        if(body.isConnected&&!body.hidden)body.innerHTML='<p class="notice">The map could not load. Collapse and expand to retry.</p>';
      }
    }
    button.addEventListener('click',()=>{
      mapExpanded=!mapExpanded;
      if(!found){render();return} // Load all matches before mapping a partial page.
      updateUrl();
      display();
    });
    display();
    return panel.nextElementSibling;
  }
  function paginationHtml(total,start,count,pageCount){
    const pages=[];
    const add=number=>pages.push(number);
    [1,page-2,page-1,page,page+1,page+2,pageCount].filter(number=>number>=1&&number<=pageCount).forEach(number=>{if(!pages.includes(number)) add(number);});
    pages.sort((a,b)=>a-b);
    const buttons=[];
    pages.forEach((number,index)=>{
      if(index&&number-pages[index-1]>1) buttons.push('<span class="catalogue-page-gap" aria-hidden="true">…</span>');
      buttons.push(number===page?`<button type="button" class="catalogue-page is-current" data-page="${number}" aria-current="page" aria-label="Page ${number}, current page">${number}</button>`:`<button type="button" class="catalogue-page" data-page="${number}" aria-label="Page ${number}">${number}</button>`);
    });
    const sizes=pageSizes.map(size=>`<option value="${size}"${size===perPage?' selected':''}>${size}</option>`).join('');
    const nav=pageCount>1?`<nav class="catalogue-pagination-pages" aria-label="Result pages"><button type="button" class="catalogue-page" data-page="${page-1}"${page<=1?' disabled':''} aria-label="Previous page">‹</button>${buttons.join('')}<button type="button" class="catalogue-page" data-page="${page+1}"${page>=pageCount?' disabled':''} aria-label="Next page">›</button></nav>`:'<span></span>';
    return `<div class="catalogue-pagination">${nav}<div class="catalogue-pagination-meta"><label>Show <select id="catalogue-per-page">${sizes}</select> per page</label><span>${total?`${(start+1).toLocaleString()}–${(start+count).toLocaleString()} of ${total.toLocaleString()}`:'0 results'}</span></div></div>`;
  }
  async function openingPage(current){
    if(typeof Worker==='undefined'||Array.isArray(window.glasgowPeopleIndex))return null;
    const params=filterParams();
    if(params.size!==Object.keys(defaultFilters).length||
       !Object.entries(defaultFilters).every(([key,value])=>params.get(key)===value))return null;
    try{
      const first=await workerRequest('first');
      if(current!==renderNumber||!first?.matches||first.version!==indexUrl.searchParams.get('v'))return null;
      const details=await detailsFor(first.url);
      const shown=[...details.values()].slice(0,first.matches);
      if(shown.length!==Math.min(first.matches,perPage))return null;
      return {shown,total:first.matches,population:first.total};
    }catch{
      // Older or unavailable workers use the complete search path.
      return null;
    }
  }
  async function render(options={}){
    const current=++renderNumber;
    updateClear();
    // With no filters the whole catalogue is browsable, oldest births first.
    const browsing=!hasActiveFilter();
    if(!browsing&&autoBrowseSort){sortMode='relevance';autoBrowseSort=false;}
    setStatus('Searching…','busy');
    if(current===1){
      const first=await openingPage(current);
      if(current!==renderNumber)return;
      if(first)return renderMatches({current,options,browsing,filters:criteria(),...first});
    }
    let source;
    try{source=await loadPeople();}catch(_error){return;}
    if(current!==renderNumber) return;
    const filters=criteria();
    const {county,parish,radius,locationType}=controls;
    const areaActive=county.value||parish.value||radius.value;
    const centre=controls.location.value.trim();
    if(radius.value)filters.location='';
    if(browsing&&sortMode==='relevance'){sortMode='birth:asc';autoBrowseSort=true;}
    if(!filters.query.length&&sortMode==='relevance') sortMode=controls.needsUpdate.checked?'updatePriority:desc':'birth:asc';
    let matchesSource,workerSorted=false;
    if(searchWorker){
      try{
        const flags=Object.fromEntries(Object.entries(controls).map(([key,c])=>[key,Boolean(c?.checked)]));
        const ids=await workerRequest('filter',{filters:{...filters,gender:selectedGender(),flags},sortMode});
        matchesSource=ids.map(id=>workerPeople.get(id));
        workerSorted=true;
      }catch(error){
        if(current!==renderNumber)return;
        stopWorker();
        try{source=await loadPeople(false)}catch{return}
        if(current!==renderNumber)return;
        matchesSource=source.filter(p=>matches(p,filters));
      }
    }else matchesSource=source.filter(p=>matches(p,filters));
    if(current!==renderNumber)return;
    if(areaActive){
      try{
        if(locationType.value==='bio')throw Error('Choose a recorded location type to filter by area.');
        const index=await loadPlaceIndex();
        if(current!==renderNumber)return;
        showAreas(index);
        const test=geographicTest(index,locationType.value,county.value,parish.value,centre,Number(radius.value));
        const areaRows=await geographicRows(matchesSource,areaUrl,()=>current===renderNumber);
        if(current!==renderNumber)return;
        matchesSource=matchesSource.filter((_,i)=>test(areaRows[i]));
      }catch(error){
        if(current!==renderNumber)return;
        disconnectCatalogueMap();
        updateUrl();
        setStatus(error.message,'error');
        out.innerHTML=`<p class="notice">${esc(error.message)}</p>`;
        return;
      }
    }
    const found=workerSorted?matchesSource:matchesSource.sort((a,b)=>comparePeople(a,b,filters));
    const groupedMode=groupLocations||groupFamilies||groupOneTree;
    // Grouping must use the complete filtered population, so only ungrouped
    // results are paginated.
    const pageCount=Math.max(1,Math.ceil(found.length/perPage));
    if(page>pageCount) page=pageCount;
    const start=(page-1)*perPage;
    const shown=groupedMode?found:found.slice(start,start+perPage);
    try{
      if(groupOneTree&&searchWorker){
        treeData??=workerRequest('all').then(all=>{
          for(const person of all)Object.assign(workerPeople.get(person.id),person);
        }).catch(error=>{treeData=null;throw error});
        await treeData;
        if(current!==renderNumber)return;
      }
      await hydrateDetails(groupOneTree?source:shown,()=>current===renderNumber);
    }catch(error){
      if(current!==renderNumber)return;
      setStatus('Details unavailable — retry search','error');
      out.innerHTML='<p class="notice">The result details could not load. Search again to retry.</p>';
      return;
    }
    if(current!==renderNumber)return;
    return renderMatches({current,options,browsing,filters,found,source,shown,start,
                          total:found.length,population:source.length});
  }
  async function renderMatches({current,options,browsing,filters,found=null,source=[],shown,start=0,total,population}){
    const groupedMode=groupLocations||groupFamilies||groupOneTree;
    const pageCount=Math.max(1,Math.ceil(total/perPage));
    window.GlasgowSearchMetrics={readyMs:performance.now(),people:population};
    document.dispatchEvent(new CustomEvent('catalogue:ready',{detail:window.GlasgowSearchMetrics}));
    const range=!groupedMode&&total>shown.length?` · ${(start+1).toLocaleString()}–${(start+shown.length).toLocaleString()} shown`:'';
    setStatus(browsing?`Browsing all ${total.toLocaleString()} people${range}`:`${total.toLocaleString()} individual${total===1?'':'s'}${range}`,'ready');
    viewResults.hidden=!total;
    updateUrl();
    if(!total){
      resultsArea.classList.remove('map-open');
      disconnectCatalogueMap();
      const term=controlValue(controls.query).trim() || controlValue(controls.name).trim()
        || [controlValue(controls.first),controlValue(controls.last)].join(' ').trim() || controlValue(controls.location).trim();
      const sourceHref=term?'/sources/?q='+encodeURIComponent(term)+'#source-list':'/sources/#source-list';
      out.innerHTML='<p class="notice">No catalogue match. Try removing one filter or broadening the date range. '
        +'<a href="'+sourceHref+'">Search the Source Library'+(term?' for “'+esc(term)+'”':'')+'</a> or check <a href="/coverage/#coverage-by-place">which places and periods have been searched</a>.</p>';
      window.dispatchEvent(new CustomEvent('catalogue:zero-results',{detail:{surface:'people',query:controls.query.value}}));
      return;
    }
    const pathIds=groupOneTree&&treePathMode?await connectedTreePathIds(shown,source,filters):null;
    if(current!==renderNumber) return;
    const grouped=groupLocations?groupedResults(shown):(groupFamilies?groupedFamilyResults(shown):(groupOneTree?oneTreeResults(shown,source,filters,pathIds):null));
    const rows=grouped?grouped.rows:shown.map(person=>resultRow(person)).join('');
    const locationDetail=groupLocations?`<label>Location detail
      <select id="catalogue-location-level">
        <option value="1"${locationLevel==='1'?' selected':''}>Country</option>
        <option value="2"${locationLevel==='2'?' selected':''}>County / area</option>
        <option value="3"${locationLevel==='3'?' selected':''}>Townland / locality</option>
      </select></label>`:'';
    const groupOrder=groupLocations||groupFamilies?`<label>${groupLocations?'Sort locations':'Sort branches'}
      <select id="catalogue-group-sort">${groupLocations?locationSortOptions():familySortOptions()}</select>
    </label>`:'';
    const tableSettings=groupOneTree?'':`<caption>
      <div class="catalogue-group-settings" role="group" aria-label="Table options">
        ${locationDetail}${groupOrder}
        ${resultSort(groupedMode?'Sort within groups':'Sort results')}
      </div>
    </caption>`;
    const resultViews=groupOneTree?grouped.tree:`<div class="table-wrap catalogue-result-table-wrap"><table class="catalogue-results-table${showProfiles?'':' catalogue-profiles-collapsed'}">${tableSettings}<thead><tr>${sortHeader('name','Individual')}<th scope="col" class="catalogue-profiles-heading"${showProfiles?'':' hidden'}>Profiles &amp; updates</th>${sortHeader('birth','Birth')}${sortHeader('birthLocation','Birth location')}${sortHeader('death','Death')}${sortHeader('deathLocation','Death location')}${sortHeader('spouse','Spouse(s)')}${sortHeader('father','Father')}${sortHeader('mother','Mother')}</tr></thead><tbody>${rows}</tbody></table></div>`;
    const pagination=groupedMode?'':paginationHtml(total,start,shown.length,pageCount);
    const table=prepareResults(found,browsing);
    table.innerHTML=`<div class="catalogue-result-toolbar"><strong>${browsing?`All ${total.toLocaleString()} people`:`${total.toLocaleString()} result${total===1?'':'s'}`}</strong><div class="catalogue-result-options">${!groupOneTree?`<button type="button" class="catalogue-profiles-toggle" data-toggle-profiles aria-expanded="${showProfiles}">${showProfiles?'Hide':'Show'} profiles &amp; updates</button>`:''}<label>Group by <select id="catalogue-group-by">
      <option value="none">None</option>
      <option value="location"${groupLocations?' selected':''}>Location</option>
      <option value="family"${groupFamilies?' selected':''}>Family branch</option>
      <option value="tree"${groupOneTree?' selected':''}>One tree</option>
    </select></label></div></div>${fatherWorkSummary(source)}${resultViews}${pagination}`;
    if(restoreResultsAnchor){restoreResultsAnchor=false;requestAnimationFrame(()=>out.scrollIntoView({block:'start'}));}
    if(options.scroll&&window.matchMedia('(max-width: 800px)').matches){
      if(advanced) advanced.open=false;
      closeFilterPanel();
      out.scrollIntoView({behavior:'smooth',block:'start'});
    }
  }
  const schedule=()=>{clearTimeout(timer);renderNumber++;page=1;updateClear();setStatus('Searching…','busy');timer=setTimeout(()=>render(),160);};
  form.addEventListener('submit',event=>{event.preventDefault();closeFilterPanel();clearTimeout(timer);sortMode='relevance';autoBrowseSort=false;page=1;pendingPush=true;render({scroll:true});});
  form.querySelectorAll('input,select').forEach(input=>input.addEventListener(input.type==='checkbox'||input.tagName==='SELECT'?'change':'input',()=>{
    if(input===controls.county||input===controls.region){
      controls.parish.value='';
      if(input===controls.region)controls.county.value='';
      loadPlaceIndex().then(showAreas).catch(()=>{placeNote.textContent='Area data unavailable. Try text search.'});
    }
    if(input===controls.name||input===controls.first||input===controls.last||input===controls.query){legacyNameFilter='';legacyFirstFilter='';legacyLastFilter='';}
    if(input===controls.name||input===controls.first||input===controls.last) birthSurnameOnly='';
    if(input===controls.spouse) marriageSurnameOnly='';
    if(input.type==='checkbox'||input.type==='radio'||input.tagName==='SELECT') pendingPush=true;
    schedule();
  }));
  clear.addEventListener('click',()=>{
    closeFilterPanel();
    form.querySelectorAll('input,select').forEach(input=>{if(input.matches('[data-relative-select]')) return;if(input.type==='checkbox'||input.type==='radio') input.checked=false;else input.value='';});
    genderInputs.find(input=>input.value==='both').checked=true;
    birthSurnameOnly='';
    marriageSurnameOnly='';
    legacyNameFilter='';
    legacyFirstFilter='';
    legacyLastFilter='';
    sortMode='relevance';
    autoBrowseSort=false;
    page=1;
    pendingPush=true;
    syncRelatives(true);
    render();
    controls.query.focus();
  });
  viewResults.addEventListener('click',()=>out.scrollIntoView({behavior:'smooth',block:'start'}));
  out.addEventListener('change',event=>{
    if(event.target.id==='catalogue-group-by'){
      groupLocations=event.target.value==='location';
      groupFamilies=event.target.value==='family';
      groupOneTree=event.target.value==='tree';
    }
    else if(event.target.id==='catalogue-tree-ancestors') treeAncestorDepth=event.target.value;
    else if(event.target.id==='catalogue-tree-descendants') treeDescendantDepth=event.target.value;
    else if(event.target.id==='catalogue-tree-evidence') treeEvidenceMode=event.target.value;
    else if(event.target.id==='catalogue-tree-parent') treeParentPreference=event.target.value;
    else if(event.target.id==='catalogue-tree-overlay') treeOverlay=event.target.value;
    else if(event.target.id==='catalogue-tree-paths'){
      treePathMode=event.target.checked;treePathCache={key:'',ids:null};collapsedTreePeople.clear();expandedTreePeople.clear();
    }
    else if(event.target.id==='catalogue-tree-timeline') treeTimeline=event.target.checked;
    else if(event.target.id==='catalogue-tree-expand-depth'){
      treeExpansionDepth=event.target.value;collapsedTreePeople.clear();expandedTreePeople.clear();
    }
    else if(event.target.id==='catalogue-tree-compact') treeCompact=event.target.checked;
    else if(event.target.id==='catalogue-location-level') locationLevel=event.target.value;
    else if(event.target.id==='catalogue-group-sort'){
      if(groupLocations) locationGroupSort=event.target.value;
      else if(groupFamilies) familyGroupSort=event.target.value;
    }
    else if(event.target.id==='catalogue-result-sort'){sortMode=event.target.value;autoBrowseSort=false;}
    else if(event.target.id==='catalogue-per-page'){perPage=Number(event.target.value)||50;}
    else return;
    page=1;
    pendingPush=true;
    const focusId=event.target.closest('.catalogue-group-settings select, #catalogue-group-by')?.id;
    render().then(()=>{
      if(focusId)document.getElementById(focusId)?.focus({preventScroll:true});
    });
  });
  out.addEventListener('click',event=>{
    if(event.target.closest('[data-toggle-profiles]')){showProfiles=!showProfiles;render().then(()=>out.querySelector('[data-toggle-profiles]')?.focus({preventScroll:true}));return;}
    const treeToggle=event.target.closest('button[data-tree-toggle]');
    if(treeToggle){
      const item=treeToggle.closest('[data-tree-person]'),personId=item&&item.dataset.treePerson;
      const key=treeToggle.dataset.treeToggle,collapse=treeToggle.getAttribute('aria-expanded')==='true';
      if(collapse){collapsedTreePeople.add(key);expandedTreePeople.delete(key);}
      else{collapsedTreePeople.delete(key);expandedTreePeople.add(key);}
      render().then(()=>{const replacement=[...out.querySelectorAll('[data-tree-person]')].find(candidate=>candidate.dataset.treePerson===personId);if(replacement) replacement.focus();});
      return;
    }
    const treeFocus=event.target.closest('button[data-tree-focus]');
    if(treeFocus){
      const focused=people.find(person=>person.id===treeFocus.dataset.treeFocus);
      if(focused&&treeFocusHistory.at(-1)?.id!==focused.id) treeFocusHistory.push({id:focused.id,name:focused.name});
      treeFocusId=treeFocus.dataset.treeFocus;
      if(treeAncestorDepth==='0'&&treeDescendantDepth==='0'){treeAncestorDepth='2';treeDescendantDepth='2';}
      collapsedTreePeople.clear();expandedTreePeople.clear();render();return;
    }
    if(event.target.closest('.catalogue-tree-clear-focus')){treeFocusId='';render();return;}
    const parentChoice=event.target.closest('button[data-tree-parent]');
    if(parentChoice){treeParentPreference=parentChoice.dataset.treeParent;render();return;}
    const branch=event.target.closest('button[data-tree-branch]');
    if(branch){
      const focused=people.find(person=>person.id===branch.dataset.person);if(focused&&treeFocusHistory.at(-1)?.id!==focused.id) treeFocusHistory.push({id:focused.id,name:focused.name});
      treeFocusId=branch.dataset.person;
      if(branch.dataset.treeBranch==='ancestors'){treeAncestorDepth='all';treeDescendantDepth='0';}
      else if(branch.dataset.treeBranch==='descendants'){treeAncestorDepth='0';treeDescendantDepth='all';}
      else{treeAncestorDepth='3';treeDescendantDepth='3';}
      treePathMode=false;collapsedTreePeople.clear();expandedTreePeople.clear();render();return;
    }
    const pin=event.target.closest('button[data-tree-pin]');
    if(pin){treePinnedPeople.has(pin.dataset.treePin)?treePinnedPeople.delete(pin.dataset.treePin):treePinnedPeople.add(pin.dataset.treePin);try{localStorage.setItem('glasgow-tree-pins',JSON.stringify([...treePinnedPeople]));}catch(_error){}render();return;}
    const copyBranch=event.target.closest('button[data-tree-copy-branch]');
    if(copyBranch){copyTreeText(treeViewUrl(copyBranch.dataset.treeCopyBranch),'Branch link copied');return;}
    const rootJump=event.target.closest('button[data-tree-root-jump]');
    if(rootJump){const root=[...out.querySelectorAll('[data-tree-root]')].find(item=>item.dataset.treePerson===rootJump.dataset.treeRootJump);if(root){root.focus();root.scrollIntoView({behavior:'smooth',block:'center'});}return;}
    const treeExport=event.target.closest('button[data-tree-export]');
    if(treeExport){exportTree(treeExport.dataset.treeExport);return;}
    const treeAction=event.target.closest('button[data-tree-action]');
    if(treeAction){
      const action=treeAction.dataset.treeAction;
      if(action==='expand-all'){treeExpansionDepth='all';collapsedTreePeople.clear();expandedTreePeople.clear();render();return;}
      if(action==='collapse-all'){treeExpansionDepth='0';collapsedTreePeople.clear();expandedTreePeople.clear();render();return;}
      if(action==='load-more'){treeRenderLimit+=600;render();return;}
      if(action==='back-focus'){
        if(treeFocusHistory.length&&treeFocusHistory.at(-1).id===treeFocusId) treeFocusHistory.pop();
        const previous=treeFocusHistory.at(-1);treeFocusId=previous?previous.id:'';render();return;
      }
      const matches=[...out.querySelectorAll('.catalogue-tree-direct-match,.catalogue-tree-related-match')].filter(item=>item.offsetParent!==null);
      if(!matches.length) return;
      treeMatchCursor=(treeMatchCursor+(action==='previous-match'?-1:1)+matches.length)%matches.length;
      matches[treeMatchCursor].focus();matches[treeMatchCursor].scrollIntoView({behavior:'smooth',block:'center'});
      const crumb=out.querySelector('.catalogue-tree-breadcrumb');if(crumb) crumb.textContent=matches[treeMatchCursor].dataset.lineage;
      return;
    }
    const treeLine=event.target.closest('.catalogue-tree-line');
    if(treeLine){const item=treeLine.closest('[data-lineage]'),crumb=out.querySelector('.catalogue-tree-breadcrumb');if(item&&crumb) crumb.textContent=item.dataset.lineage;}
    const familyToggle=event.target.closest('button[data-family-toggle]');
    if(familyToggle){
      const key=familyToggle.dataset.familyToggle,collapse=familyToggle.getAttribute('aria-expanded')==='true';
      if(collapse) expandedGroups.delete(key); else expandedGroups.add(key);
      out.querySelectorAll('[data-family-member]').forEach(item=>{if(item.dataset.familyMember===key) item.hidden=collapse;});
      out.querySelectorAll('button[data-family-toggle]').forEach(button=>{if(button.dataset.familyToggle===key){button.setAttribute('aria-expanded',String(!collapse));button.setAttribute('aria-label',`${collapse?'Expand':'Collapse'} ${button.dataset.familyLabel}`);button.querySelector('span').textContent=collapse?'▸':'▾';}});
      return;
    }
    const pageButton=event.target.closest('button[data-page]');
    if(pageButton){
      page=Number(pageButton.dataset.page)||1;pendingPush=true;
      render().then(()=>{out.querySelector('.catalogue-result-toolbar')?.scrollIntoView({block:'start'});out.querySelector('.catalogue-page.is-current')?.focus({preventScroll:true});});
      return;
    }
    const button=event.target.closest('button[data-sort]');
    if(!button) return;
    const key=button.dataset.sort;
    sortMode=sortMode===`${key}:asc`?`${key}:desc`:`${key}:asc`;
    autoBrowseSort=false;page=1;pendingPush=true;
    render();
  });
  out.addEventListener('input',event=>{
    if(event.target.id!=='catalogue-tree-jump') return;
    const query=normaliseLiteral(event.target.value),items=[...out.querySelectorAll('[data-tree-name]')].filter(item=>item.offsetParent!==null);
    const match=query&&items.find(item=>item.dataset.treeName.includes(query));
    if(match){match.focus();match.scrollIntoView({behavior:'smooth',block:'center'});const crumb=out.querySelector('.catalogue-tree-breadcrumb');if(crumb) crumb.textContent=match.dataset.lineage;}
  });
  out.addEventListener('keydown',event=>{
    const current=event.target.closest('[role="treeitem"]');if(!current||!['ArrowUp','ArrowDown','ArrowLeft','ArrowRight','Home','End','*'].includes(event.key)) return;
    const items=[...out.querySelectorAll('[role="treeitem"]')].filter(item=>item.offsetParent!==null),index=items.indexOf(current);
    if(event.key==='Home'){items[0]?.focus();event.preventDefault();}
    else if(event.key==='End'){items.at(-1)?.focus();event.preventDefault();}
    else if(event.key==='*'){
      const group=current.parentElement;[...(group?group.children:[])].forEach(item=>{const toggle=item.querySelector(':scope > .catalogue-tree-line button[data-tree-toggle]');if(toggle&&toggle.getAttribute('aria-expanded')==='false') expandedTreePeople.add(toggle.dataset.treeToggle);});collapsedTreePeople.clear();render();event.preventDefault();
    }
    else if(event.key==='ArrowUp'&&index>0){items[index-1].focus();event.preventDefault();}
    else if(event.key==='ArrowDown'&&index<items.length-1){items[index+1].focus();event.preventDefault();}
    else if(event.key==='ArrowRight'){
      const toggle=current.querySelector(':scope > .catalogue-tree-line button[data-tree-toggle]');
      if(toggle&&toggle.getAttribute('aria-expanded')==='false'){toggle.click();event.preventDefault();}
      else{const child=current.querySelector(':scope > ol [role="treeitem"]');if(child){child.focus();event.preventDefault();}}
    }else if(event.key==='ArrowLeft'){
      const toggle=current.querySelector(':scope > .catalogue-tree-line button[data-tree-toggle]');
      if(toggle&&toggle.getAttribute('aria-expanded')==='true'){toggle.click();event.preventDefault();}
      else{const parent=current.parentElement&&current.parentElement.closest('[role="treeitem"]');if(parent){parent.focus();event.preventDefault();}}
    }
  });
  // Filter toolbar: a thin presentation layer over the controls above. The
  // controls stay the single source of truth; panels only show/hide them and
  // the applied-filter chips are derived from their current values.
  const filterBar=document.getElementById('catalogue-filters');
  const appliedBox=document.getElementById('catalogue-applied');
  const appliedList=document.getElementById('catalogue-applied-list');
  const filterBackdrop=form.querySelector('.catalogue-filter-backdrop');
  const relativeRows=document.getElementById('catalogue-relative-rows');
  const addRelative=document.getElementById('catalogue-add-relative');
  const relationOrder=['spouse','father','mother','child','sibling'];
  const relationLabels={spouse:'Spouse',father:'Father',mother:'Mother',child:'Child',sibling:'Sibling'};
  const panelNames={name:'Name',relatives:'Relatives',dates:'Dates',places:'Places',evidence:'Evidence',filters:'Filters',wikitree:'WikiTree'};
  const flagChips=[['glasgowBirth','filters','Glasgow at birth'],['wives','filters','Women who married a Glasgow'],['suffix','filters','Has suffix'],['missingFather','filters','Missing father'],['missingMother','filters','Missing mother'],['descendants','filters','Has descendants'],['missingProfile','wikitree','No confirmed WikiTree link'],['needsUpdate','wikitree','Needs updated on WikiTree']];
  const narrowPanels=window.matchMedia('(max-width: 720px)');
  let openPanelKey='';
  const panelToggle=key=>document.getElementById(`catalogue-filter-toggle-${key}`);
  const panelBody=key=>document.getElementById(`catalogue-filter-panel-${key}`);
  const focusableIn=root=>[...root.querySelectorAll('button,input,select,textarea,a[href]')].filter(element=>!element.disabled&&element.getClientRects().length);
  function positionFilterPanel(body){
    body.style.left='';
    if(narrowPanels.matches) return;
    const bounds=panel.getBoundingClientRect(),rect=body.getBoundingClientRect();
    const right=Math.min(bounds.right,document.documentElement.clientWidth)-8,left=Math.max(bounds.left,0)+8;
    const overflow=rect.right-right;
    if(overflow>0) body.style.left=`${-Math.min(overflow,rect.left-left)}px`;
  }
  function closeFilterPanel(options={}){
    if(!openPanelKey) return;
    const key=openPanelKey,body=panelBody(key),toggle=panelToggle(key);
    openPanelKey='';
    body.hidden=true;body.setAttribute('role','group');body.removeAttribute('aria-modal');
    toggle.setAttribute('aria-expanded','false');
    if(filterBackdrop) filterBackdrop.hidden=true;
    document.documentElement.classList.remove('catalogue-sheet-open');
    if(options.focus) toggle.focus();
  }
  function openFilterPanel(key){
    if(key==='places')loadPlaceIndex().then(showAreas).catch(()=>{placeNote.textContent='Area data unavailable. Try text search.'});
    const body=panelBody(key),toggle=panelToggle(key);
    if(!body||!toggle) return;
    if(openPanelKey!==key){
      closeFilterPanel();
      openPanelKey=key;body.hidden=false;toggle.setAttribute('aria-expanded','true');
      if(narrowPanels.matches){
        body.setAttribute('role','dialog');body.setAttribute('aria-modal','true');
        if(filterBackdrop) filterBackdrop.hidden=false;
        document.documentElement.classList.add('catalogue-sheet-open');
      }
      positionFilterPanel(body);
    }
    const first=focusableIn(body).find(element=>!element.matches('[data-filter-close]'));
    (first||body).focus();
  }
  function visibleRelations(){
    return relativeRows?[...relativeRows.querySelectorAll('.catalogue-relative-row:not([hidden])')].map(row=>row.dataset.relation):[];
  }
  const relationRow=key=>relativeRows&&relativeRows.querySelector(`.catalogue-relative-row[data-relation="${key}"]`);
  function refreshRelativeRows(){
    if(!relativeRows) return;
    const visible=visibleRelations();
    relativeRows.querySelectorAll('.catalogue-relative-row').forEach(row=>{
      const select=row.querySelector('[data-relative-select]');
      select.value=row.dataset.relation;
      [...select.options].forEach(option=>{option.disabled=option.value!==row.dataset.relation&&visible.includes(option.value);});
    });
    if(addRelative) addRelative.disabled=visible.length>=relationOrder.length;
  }
  // Rows with a value are always shown. reset=true also hides empty rows and
  // restores the default single Spouse row.
  function syncRelatives(reset=false){
    if(!relativeRows) return;
    relationOrder.forEach(key=>{
      const row=relationRow(key),hasValue=Boolean(controlValue(controls[key]).trim());
      if(!row) return;
      if(reset){row.hidden=!hasValue;relativeRows.appendChild(row);}
      else if(hasValue&&row.hidden){row.hidden=false;relativeRows.appendChild(row);}
    });
    if(!visibleRelations().length){const row=relationRow('spouse');row.hidden=false;relativeRows.prepend(row);}
    refreshRelativeRows();
  }
  function appliedFilters(){
    const list=[],text=control=>controlValue(control).trim();
    const add=(id,panelKey,label,clearCondition)=>list.push({id,panel:panelKey,label,clear:clearCondition});
    const resetControls=(...keys)=>()=>keys.forEach(key=>{const control=controls[key];if(!control) return;if(control.type==='checkbox') control.checked=false;else control.value='';});
    const optionText=control=>control&&control.selectedIndex>=0?control.options[control.selectedIndex].textContent:text(control);
    if(controls.exact&&controls.exact.checked) add('exact','name','Exact name spelling',resetControls('exact'));
    if(text(controls.first)) add('first','name',`First name: ${text(controls.first)}`,resetControls('first'));
    if(text(controls.last)){
      const scope=lastScope?lastScope.value:'';
      add('last','name',`${scope==='birth'?'Surname at birth':scope==='current'?'Current/last surname':'Last name'}: ${text(controls.last)}`,()=>{controls.last.value='';if(lastScope) lastScope.value='';});
    }
    if(text(controls.name)) add('name','name',`Full name: ${text(controls.name)}`,resetControls('name'));
    if(legacyNameFilter) add('legacy-name','name',`Name: ${legacyNameFilter}`,()=>{legacyNameFilter='';});
    if(legacyFirstFilter) add('legacy-first','name',`First name: ${legacyFirstFilter}`,()=>{legacyFirstFilter='';});
    if(legacyLastFilter) add('legacy-last','name',`Last name: ${legacyLastFilter}`,()=>{legacyLastFilter='';});
    if(selectedGender()!=='both') add('gender','name',`Gender: ${selectedGender()==='male'?'Male':'Female'}`,()=>genderInputs.forEach(input=>{input.checked=input.value==='both';}));
    if(birthSurnameOnly) add('birth-surname','name',`Surname at birth (exact): ${birthSurnameOnly}`,()=>{birthSurnameOnly='';});
    if(marriageSurnameOnly) add('marriage-surname','relatives',`Glasgow-born, spouse’s surname: ${marriageSurnameOnly}`,()=>{marriageSurnameOnly='';if(controls.spouse) controls.spouse.value='';});
    relationOrder.forEach(key=>{
      if(key==='spouse'&&marriageSurnameOnly) return; // the spouse box is ignored while the marriage-surname link applies
      if(text(controls[key])) add(key,'relatives',`${relationLabels[key]}: ${text(controls[key])}`,resetControls(key));
    });
    let from=parseInt(controls.from.value,10),to=parseInt(controls.to.value,10);
    if(!Number.isFinite(from)) from=null;
    if(!Number.isFinite(to)) to=null;
    if(from!==null&&to!==null&&from>to) [from,to]=[to,from];
    if(from!==null||to!==null){
      const scope=controls.dateType.value==='birth'?'Birth':controls.dateType.value==='death'?'Death':'Any date';
      const range=from!==null&&to!==null?(from===to?String(from):`${from}–${to}`):from!==null?`${from} or later`:`${to} or earlier`;
      add('dates','dates',`${scope}: ${range}`,()=>{controls.from.value='';controls.to.value='';controls.dateType.value='';});
    }
    if(text(controls.location)){
      const scope=({birth:'Birth location',death:'Death location',marriage:'Marriage location',bio:'Bio',record:'Record location'})[controls.locationType.value]||'Any location';
      add('location','places',`${scope}: ${text(controls.location)}`,()=>{controls.location.value=controls.radius.value='';if(!controls.county.value&&!controls.parish.value&&!controlValue(controls.excludeDeath).trim())controls.locationType.value='';});
    }
    for(const [key,label] of [['county','County'],['parish','Parish'],['radius','Distance']]){
      if(text(controls[key]))add(key,'places',label+': '+optionText(controls[key]),resetControls(key));
    }
    if(text(controls.region)) add('region','places',`Country or region: ${optionText(controls.region)}`,resetControls('region'));
    if(text(controls.excludeDeath)) add('excludeDeath','places',`Exclude location: ${text(controls.excludeDeath)}`,resetControls('excludeDeath'));
    if(text(controls.cluster)) add('cluster','evidence',`Possible group: ${optionText(controls.cluster)}`,resetControls('cluster'));
    if(text(controls.recordType)) add('recordType','evidence',`Record type: ${optionText(controls.recordType)}`,resetControls('recordType'));
    for(const [key,label] of [['changeRelationship','Changed relationship'],['changeAction','Relationship change'],['changeConfidence','New confidence']]){if(text(controls[key])) add(key,'wikitree',`${label}: ${optionText(controls[key])}`,resetControls(key));}
    if(text(controls.sourceQuality)) add('sourceQuality','evidence',`Source quality: ${optionText(controls.sourceQuality)}`,resetControls('sourceQuality'));
    flagChips.forEach(([key,panelKey,label])=>{if(controls[key]&&controls[key].checked) add(key,panelKey,label,resetControls(key));});
    return list;
  }
  function refreshFilterUi(){
    if(!appliedList) return;
    const applied=appliedFilters();
    appliedList.innerHTML=applied.map(item=>`<li class="catalogue-chip"><button type="button" class="catalogue-chip-text" data-chip-open="${item.panel}" title="Edit in ${esc(panelNames[item.panel])}">${esc(item.label)}</button><button type="button" class="catalogue-chip-remove" data-chip-remove="${esc(item.id)}" aria-label="Remove filter: ${esc(item.label)}"><span aria-hidden="true">×</span></button></li>`).join('');
    if(appliedBox) appliedBox.classList.toggle('has-filters',applied.length>0);
    Object.keys(panelNames).forEach(key=>{
      const badge=panelToggle(key)&&panelToggle(key).querySelector('.catalogue-filter-count');
      if(!badge) return;
      const total=applied.filter(item=>item.panel===key).length;
      badge.hidden=!total;
      badge.innerHTML=total?`${total}<span class="catalogue-sr-only"> active</span>`:'';
    });
  }
  if(filterBar){
    filterBar.addEventListener('click',event=>{
      const toggle=event.target.closest('button[data-filter-panel]');
      if(toggle){
        if(openPanelKey===toggle.dataset.filterPanel) closeFilterPanel({focus:true});
        else openFilterPanel(toggle.dataset.filterPanel);
        return;
      }
      if(event.target.closest('[data-filter-close]')) closeFilterPanel({focus:true});
    });
    filterBar.addEventListener('focusout',event=>{
      if(!openPanelKey||narrowPanels.matches||!event.relatedTarget) return;
      const item=panelToggle(openPanelKey).closest('.catalogue-filter-item');
      if(!item.contains(event.relatedTarget)) closeFilterPanel();
    });
    // Capture phase: Escape must close the panel instead of clearing a search box.
    document.addEventListener('keydown',event=>{
      if(!openPanelKey) return;
      if(event.key==='Escape'){event.preventDefault();event.stopPropagation();closeFilterPanel({focus:true});return;}
      if(event.key==='Tab'&&narrowPanels.matches){
        const items=focusableIn(panelBody(openPanelKey));
        if(!items.length) return;
        if(event.shiftKey&&document.activeElement===items[0]){items.at(-1).focus();event.preventDefault();}
        else if(!event.shiftKey&&document.activeElement===items.at(-1)){items[0].focus();event.preventDefault();}
      }
    },true);
    document.addEventListener('pointerdown',event=>{
      if(!openPanelKey) return;
      const item=panelToggle(openPanelKey).closest('.catalogue-filter-item');
      if(!item.contains(event.target)&&!event.target.closest('[data-chip-open]')) closeFilterPanel();
    });
    narrowPanels.addEventListener('change',()=>closeFilterPanel());
    window.addEventListener('resize',()=>{if(openPanelKey) positionFilterPanel(panelBody(openPanelKey));});
  }
  if(relativeRows){
    relativeRows.addEventListener('change',event=>{
      const select=event.target.closest('[data-relative-select]');
      if(!select) return;
      const row=select.closest('.catalogue-relative-row'),from=row.dataset.relation,to=select.value,target=relationRow(to);
      if(from===to||!target) return;
      // Changing the relationship moves the typed name to that relationship's own control.
      controls[to].value=controls[from].value;controls[from].value='';
      relativeRows.insertBefore(target,row);target.hidden=false;row.hidden=true;
      [controls[from],controls[to]].forEach(input=>input.dispatchEvent(new Event('input',{bubbles:true})));
      refreshRelativeRows();
      target.querySelector('[data-relative-select]').focus();
    });
    relativeRows.addEventListener('click',event=>{
      const remove=event.target.closest('[data-relative-remove]');
      if(!remove) return;
      const row=remove.closest('.catalogue-relative-row'),key=row.dataset.relation;
      const index=visibleRelations().indexOf(key),hadValue=Boolean(controls[key].value);
      controls[key].value='';
      if(hadValue) controls[key].dispatchEvent(new Event('input',{bubbles:true}));
      row.hidden=true;
      syncRelatives();
      const remaining=[...relativeRows.querySelectorAll('.catalogue-relative-row:not([hidden])')];
      (remaining[Math.min(index,remaining.length-1)]||row).querySelector('input').focus();
    });
  }
  if(addRelative) addRelative.addEventListener('click',()=>{
    const key=relationOrder.find(relation=>relationRow(relation).hidden);
    if(!key) return;
    const row=relationRow(key);
    relativeRows.appendChild(row);row.hidden=false;
    refreshRelativeRows();
    row.querySelector('[data-relative-select]').focus();
  });
  if(appliedList) appliedList.addEventListener('click',event=>{
    const open=event.target.closest('[data-chip-open]');
    if(open){openFilterPanel(open.dataset.chipOpen);return;}
    const remove=event.target.closest('[data-chip-remove]');
    if(!remove) return;
    const index=[...appliedList.querySelectorAll('[data-chip-remove]')].indexOf(remove);
    const item=appliedFilters().find(entry=>entry.id===remove.dataset.chipRemove);
    if(!item) return;
    item.clear();
    syncRelatives();
    clearTimeout(timer);
    page=1;
    pendingPush=true;
    render();
    const remaining=appliedList.querySelectorAll('[data-chip-remove]');
    (remaining[Math.min(index,remaining.length-1)]||controls.query).focus();
  });
  // Back/forward: rebuild every control from the URL, then search again.
  window.addEventListener('popstate',()=>{
    clearTimeout(timer);
    closeFilterPanel();
    form.querySelectorAll('input,select').forEach(input=>{if(input.matches('[data-relative-select]')) return;if(input.type==='checkbox'||input.type==='radio') input.checked=false;else input.value='';});
    genderInputs.forEach(input=>{input.checked=input.value==='both';});
    birthSurnameOnly='';marriageSurnameOnly='';legacyNameFilter='';legacyFirstFilter='';legacyLastFilter='';
    sortMode='relevance';autoBrowseSort=false;groupLocations=false;groupFamilies=false;groupOneTree=false;
    locationGroupSort='geography';familyGroupSort='name:asc';locationLevel='3';
    treeAncestorDepth='0';treeDescendantDepth='0';treeExpansionDepth=treeMobile?'1':'2';treeEvidenceMode='all';treeFocusId='';treeCompact=treeMobile;treePathMode=false;treeParentPreference='strongest';treeOverlay='none';treeTimeline=false;
    collapsedTreePeople.clear();expandedTreePeople.clear();
    restoreUrl();
    syncRelatives(true);
    render();
  });
  restoreUrl();
  syncRelatives(true);
  render();
})();
