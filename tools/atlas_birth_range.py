"""Enhance the approved Whole tree renderer without editing its source snapshot."""
import json
import re


CSS = """
#canopy-tools .atlas-birth-years{width:100%;min-width:0;display:grid;gap:3px}
#canopy-tools .atlas-year-row{display:grid;grid-template-columns:4.6rem minmax(44px,1fr) 4.5rem;align-items:center;gap:6px}
#canvas-area #canopy-tools .atlas-year-row input[type=range]{width:100%;min-width:0;margin:0;height:28px}
#canopy-tools .atlas-year-row input[type=number]{width:100%;min-width:0;padding:4px 5px;border:1px solid #b6c3ad;border-radius:5px;background:#fffef9;color:#344a34}
#canopy-tools .atlas-year-actions{display:flex;align-items:center;flex-wrap:wrap;gap:6px;margin-top:3px}
#canopy-tools #atlas-year-status{flex:1 1 105px;min-width:0;font:inherit;color:#52664a}
#canopy-tools .atlas-year-actions button{white-space:nowrap}
#canopy-tools .atlas-year-refinements{width:100%;min-width:0;border-top:1px solid #dbe1d3;padding-top:4px}
#canopy-tools .atlas-year-refinements>summary{width:max-content;max-width:100%;cursor:pointer;color:#34523c;padding:4px 0;font-size:11px}
#atlas-year-refinements-panel{display:flex;flex-wrap:wrap;gap:8px;padding:6px 0}
@media (min-width:761px){
 #canopy-tools.atlas-range-ready{width:min(380px,calc(100% - 32px))}
}
@media (max-width:760px){
 .main:has(#canvas-area>#canopy-tools.atlas-range-ready:not([hidden])){
   overflow-y:auto!important;overscroll-behavior-y:contain
 }
 .workspace:has(#canvas-area>#canopy-tools.atlas-range-ready:not([hidden])){flex:0 0 auto}
 #stage:has(#canvas-area>#canopy-tools.atlas-range-ready:not([hidden])){flex:1 1 auto}
 #canvas-area:has(>#canopy-tools.atlas-range-ready:not([hidden])){
   display:flex;flex-direction:column;flex:0 0 auto;min-height:0!important
 }
 #canvas-area:has(>#canopy-tools.atlas-range-ready:not([hidden]))>#canvas-heading{
   position:static;order:0;width:auto;max-width:none!important;margin:12px 14px 6px;padding:0;background:none;box-shadow:none
 }
 #canvas-area #canopy-tools.atlas-range-ready{
   position:static;order:1;flex:none;width:auto;max-width:none!important;margin:0 10px 4px;padding:6px 9px
 }
 #canvas-area #canopy-tools.atlas-range-ready[hidden]{display:none}
 #canvas-area:has(>#canopy-tools.atlas-range-ready:not([hidden]))>#canvas{
   position:relative;inset:auto;order:2;display:block;flex:none;width:100%;height:375px;height:clamp(340px,47svh,440px)
 }
 #canopy-tools .atlas-year-row input[type=number],#canopy-tools #branch-location{font-size:16px}
 #canopy-tools .atlas-year-actions button,#canopy-tools .atlas-year-refinements>summary{min-height:36px}
 #canopy-tools .atlas-year-refinements>summary{padding:7px 0}
}
"""


YEAR_JS = r"""
const YEAR_MIN=1450,YEAR_MAX=2030;
let minBirthYear=null;
function birthRangeActive(){return minBirthYear!==null||state.maxYear<YEAR_MAX}
function yearShown(n){
 if(!birthRangeActive())return true;
 const year=yearNum(P.get(n.id));
 return year>0&&(minBirthYear===null||year>=minBirthYear)&&(state.maxYear>=YEAR_MAX||year<=state.maxYear);
}
function birthRangeLabel(){
 if(!birthRangeActive())return 'All years';
 if(minBirthYear===null)return 'Born by '+state.maxYear;
 return state.maxYear>=YEAR_MAX?'Born '+minBirthYear+' or later':'Born '+minBirthYear+'–'+state.maxYear;
}
function syncBirthRange(){
 const fields={
  'year-start-range':minBirthYear??YEAR_MIN-1,'year-range':state.maxYear,
  'year-start':minBirthYear??'','year-end':state.maxYear>=YEAR_MAX?'':state.maxYear
 };
 for(const [id,value] of Object.entries(fields)){const el=document.getElementById(id);if(el&&el.value!==String(value))el.value=value}
 const start=$('#year-start-range'),end=$('#year-range'),status=$('#atlas-year-status');
 if(start)start.setAttribute('aria-valuetext',minBirthYear===null?'No start year':String(minBirthYear));
 if(end)end.setAttribute('aria-valuetext',state.maxYear>=YEAR_MAX?'No end year':String(state.maxYear));
 if(status){const label=birthRangeLabel();if(status.textContent!==label)status.textContent=label}
}
function setBirthRange(start,end,fromUser=true){
 if(fromUser)stopPlay();
 if(minBirthYear===start&&state.maxYear===end){syncBirthRange();return}
 minBirthYear=start;state.maxYear=end;syncBirthRange();hideTooltip();canopyDirty();
}
function setMinYear(y){
 const start=y===null?null:clamp(Math.round(y),YEAR_MIN,YEAR_MAX);
 setBirthRange(start,Math.max(state.maxYear,start??YEAR_MIN));
}
function setMaxYear(y,fromUser=true){
 const end=clamp(Math.round(y),YEAR_MIN,YEAR_MAX);
 setBirthRange(minBirthYear!==null&&minBirthYear>end?end:minBirthYear,end,fromUser);
}
let playTimer=0;
function stopPlay(){
 if(!playTimer)return;
 clearTimeout(playTimer);playTimer=0;
 const b=$('#year-play');if(b){b.textContent='▶ Play';b.setAttribute('aria-pressed','false')}
}
function togglePlay(){
 if(playTimer){stopPlay();return}
 const b=$('#year-play');
 if(b){b.textContent='❚❚ Pause';b.setAttribute('aria-pressed','true')}
 let from=state.maxYear>=YEAR_MAX?(minBirthYear??YEAR_MIN):state.maxYear,last=performance.now();
 setMaxYear(from,false);
 const step=()=>{const t=performance.now(),dt=t-last;last=t;from+=dt/1000*(reduced?200:48);
  if(from>=YEAR_MAX){setMaxYear(YEAR_MAX,false);stopPlay();return}
  setMaxYear(from,false);playTimer=setTimeout(step,33)};
 playTimer=setTimeout(step,33);
}
function installBirthRange(){
 const tools=$('#canopy-tools'),upper=$('#year-range'),play=$('#year-play'),reset=$('#year-reset');
 if(!tools||!upper||!play||!reset||tools.classList.contains('atlas-range-ready'))return;
 const legacyLabel=tools.querySelector('[for="year-range"]');
 const group=document.createElement('div');group.className='atlas-birth-years';
 group.innerHTML=`
  <div class="atlas-year-row">
   <label for="year-start-range">Born from</label>
   <input type="range" id="year-start-range" min="${YEAR_MIN-1}" max="${YEAR_MAX}" step="1">
   <input type="number" id="year-start" aria-label="Start birth year" inputmode="numeric" min="${YEAR_MIN}" max="${YEAR_MAX}" placeholder="Any">
  </div>
  <div class="atlas-year-row">
   <label for="year-range">Born by</label><span data-upper></span>
   <input type="number" id="year-end" aria-label="End birth year" inputmode="numeric" min="${YEAR_MIN}" max="${YEAR_MAX}" placeholder="Any">
  </div>
  <div class="atlas-year-actions">
   <button type="button" id="year-modern">1900+</button>
   <output id="atlas-year-status" role="status">All years</output>
  </div>`;
 group.querySelector('[data-upper]').replaceWith(upper);
 upper.removeAttribute('aria-describedby');
 legacyLabel?.remove();$('#year-out')?.remove();
 reset.textContent='All years';reset.title='Clear both year limits';
 const actions=group.querySelector('.atlas-year-actions');
 actions.insertBefore(play,actions.lastElementChild);actions.insertBefore(reset,actions.lastElementChild);
 const refinements=document.createElement('details');refinements.className='atlas-year-refinements';
 refinements.innerHTML='<summary>More tree filters</summary><div id="atlas-year-refinements-panel"></div>';
 refinements.lastElementChild.append(...tools.children);
 tools.append(group,refinements);tools.classList.add('atlas-range-ready');
 tools.setAttribute('aria-label','Filter people by birth year');
 const from=group.querySelector('#year-start-range');
 from.oninput=()=>setMinYear(Number(from.value)<YEAR_MIN?null:Number(from.value));
 group.querySelector('#year-modern').onclick=()=>setBirthRange(1900,YEAR_MAX);
 for(const [id,whenBlank,update] of [['year-start',null,setMinYear],['year-end',YEAR_MAX,setMaxYear]]){
  const input=group.querySelector('#'+id);
  const commit=()=>{if(!input.validity.badInput)update(input.value===''?whenBlank:Number(input.value))};
  input.oninput=()=>{if(/^\d{4}$/.test(input.value)&&input.validity.valid)commit()};
  input.onchange=commit;
  input.onkeydown=e=>{if(e.key==='Enter'){e.preventDefault();commit();input.blur()}};
 }
 refinements.ontoggle=()=>{uiBoxes=null;invalidate()};
 syncBirthRange();
 const style=document.createElement('style');style.textContent=RANGE_CSS;document.head.append(style);
}
"""


def birth_range_renderer(page: str) -> str:
    if 'function yearShown(' not in page or 'function installBirthRange()' in page:
        return page

    def replace(old, new):
        nonlocal page
        if page.count(old) != 1:
            raise ValueError("Birth range patch anchor not found exactly once: " + old[:90])
        page = page.replace(old, new, 1)

    old_years = re.search(r'const YEAR_MIN=1450,YEAR_MAX=2030;\s*function yearShown\([\s\S]+?(?=function unfold\()', page)
    if not old_years:
        raise ValueError("Birth range requires the original Whole tree slider")
    replace(old_years[0], 'const RANGE_CSS=' + json.dumps(CSS) + ';\n' + YEAR_JS)
    replace(
        "if(branchLocationActive())return (canopyVis=locationCanopy());",
        """if(branchLocationActive())return (canopyVis=locationCanopy());
 if(birthRangeActive()){
  // A filtered-out ancestor must not hide an in-range descendant.
  const persons=atlas.nodes.filter(n=>n.type==='person'&&yearShown(n)&&matchesPersonFilters(P.get(n.id)));
  const visible=new Set(persons.map(n=>n.id));
  return (canopyVis={visible,persons,shown:persons.length,collapsed:[],collapsedSet:new Set(),
   paths:edgePaths(e=>!e.contextOnly&&visible.has(e.a)&&visible.has(e.b)),mode:state.colourMode});
 }""",
    )
    replace(
        "locationResult.families.has(n.component) && yearShown(n, cut)",
        "locationResult.families.has(n.component) && yearShown(n) && matchesPersonFilters(P.get(n.id))",
    )
    replace("if(n.type==='person'&&!yearShown(n,cut))return;", "")
    replace(
        "  tools.append(group);\n  uiBoxes = null;",
        "  ($('#atlas-year-refinements-panel')||tools).append(group);\n  uiBoxes = null;",
    )
    replace(
        "  tools.append(row);\n  const input = row.querySelector('input')",
        "  ($('#atlas-year-refinements-panel')||tools).append(row);\n  const input = row.querySelector('input')",
    )
    replace("if(b?.id==='year-reset'){setMaxYear(YEAR_MAX);return}", "if(b?.id==='year-reset'){setBirthRange(null,YEAR_MAX);return}")
    replace("atlas=makeAtlas();lanes=makeLanes(state.laneSort);scene=atlas;syncUI();resize();fit(false);",
            "installBirthRange();atlas=makeAtlas();lanes=makeLanes(state.laneSort);scene=atlas;syncUI();resize();fit(false);")
    replace("if(!focusSet&&!MF&&!state.grand&&!state.branch&&!state.evidence&&k/fitScale>=1.6)drawMigrationPoints(viewbox);",
            "if(!birthRangeActive()&&!focusSet&&!MF&&!state.grand&&!state.branch&&!state.evidence&&k/fitScale>=1.6)drawMigrationPoints(viewbox);")
    replace("if(!atlasGenMode)drawCoreLabel(guard,z);", "if(!atlasGenMode&&!birthRangeActive())drawCoreLabel(guard,z);")
    replace("+' · '+fmt(sec.count);ctx.font", "+(birthRangeActive()?'':' · '+fmt(sec.count));ctx.font")
    replace("const tail=' · '+fmt(w.count),head=", "const tail=birthRangeActive()?'':' · '+fmt(w.count),head=")
    replace(
        "$('#visible-records').textContent=(personFilters.glasgow",
        "$('#visible-records').textContent=birthRangeActive()?"
        "fmt(v.persons.filter(n=>(!state.grand||GRAND.has(n.id))&&(!MF||MF.has(n.id))&&(!fw||focusSet?.has(n.id))).length)"
        "+' profiles · '+birthRangeLabel():(personFilters.glasgow",
    )
    return page.replace(
        "Time runs outward from 1450. Drag the year slider to watch the families grow.",
        "Use the sliders or type a year to filter births. Drag or pinch to explore.",
    )
