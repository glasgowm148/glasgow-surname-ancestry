"""Inline county maps. Coordinates are British National Grid kilometres."""
from html import escape
import json
from pathlib import Path
import re

DATA = Path(__file__).parent / 'branch_territories'
# Parish, original directory count, centre in km, label baseline in SVG units, chapter.
AYR = [
    ('Kilbirnie',27,229.9,657.2,365,108,2), ('Beith',1,237.2,652.9,470,162,None),
    ('West Kilbride',3,221.2,650.1,243,199,None), ('Ardrossan',2,225,645.3,237,258,None),
    ('Kilwinning',55,232.2,644.8,386,255,0), ('Kilmarnock',11,245.7,639.6,577,322,None),
    ('Stevenston',18,227.6,641.7,249,307,0), ('Saltcoats',4,224.6,641.4,245,342,1),
    ('Irvine',62,233.2,640.5,306,374,3), ('Dundonald',3,234.9,633.9,421,411,None),
    ('Symington',2,238.5,631.5,493,453,None), ('Sorn',1,256.3,628,701,466,None),
    ('Ayr',5,236.2,621.1,441,565,None)]
COLOURS = ['#e0eddd','#b2d3bf','#72af98','#246c63']
# Settlement, easting, northing, label offset, record note, chapter.
LOCAL = [
    ('Cowthally',297.116,648.169,-32,-9,'Court by the wood',0),
    ('Carnwath',297.5,646.4,37,9,'Barony court',0),
    ('Libberton',299.1,642.8,32,-16,'Cattle recovered',0),
    ('Quothquan',299.264,639.491,32,3,'John and Thomas Glasgow',1),
    ('Cormiston',300.1,637.2,-39,8,'Officer seized cattle',0),
    ('Biggar',304.124,637.784,-10,6,'',2)]
INSET = [('Glasgow',259.527,664.675,12,-4,'Saltmarket',0),
         ('Quothquan',299.264,639.491,-9,24,'',1)]


def panel(name, x, y, width, colours):
    data = json.loads((DATA / (name+'.json')).read_text())
    west, north, span, height = data['extent']
    scale = width/span
    def point(e,n):
        return (e-west)*scale, (north-n)*scale
    def path(ring):
        points = [point(e/100,n/100) for e,n in ring]
        return 'M'+' '.join(f'{a:.1f},{b:.1f}' for a,b in points)
    h = height*scale
    parts = [f'<svg x="{x}" y="{y}" width="{width}" height="{h}" style="width:{width}px;height:{h}px" overflow="hidden">',
             f'<rect width="100%" height="100%" fill="{"#d6e7eb" if name=="ayrshire" else "#f5efdc"}"/>']
    for parish,rings in data['parishes'].items():
        key = parish.split(' (')[0]
        colour = colours.get(key,'#eeeede')
        active = f' data-town="{escape(key)}"' if key in colours else ''
        shape = ''.join(path(r)+'Z' for r in rings)
        parts.append(f'<path{active} d="{shape}" fill="{colour}" fill-rule="evenodd" stroke="#9daa99" stroke-width=".8"/>')
    for river,line in data['rivers']:
        colour, weight = ('#317a89', 3 if name=='quothquan' else 1.8) if river=='River Clyde' else (
            ('#75abb0',1.6) if 'Medwin' in river or river=='Biggar Water' else ('#b2cfca',.7))
        parts.append(f'<path d="{path(line)}" stroke="{colour}" stroke-width="{weight}" fill="none"/>')
    parts.append('<rect width="100%" height="100%" stroke="#839d8c" stroke-width="2" fill="none" pointer-events="none"/></svg>')
    return ''.join(parts), lambda e,n:(x+point(e,n)[0], y+point(e,n)[1])


def marker(name,x,y,tx,ty,caption='',anchor='middle',count=None):
    end = tx + (7 if anchor=='end' else -7)
    line = '' if anchor=='middle' else f'<path d="M{x},{y}L{end},{ty-6}" stroke="#53695a" stroke-width="1.4"/><circle cx="{x}" cy="{y}" r="5.5" fill="#983e3a" stroke="#fff" stroke-width="2"/>'
    label = name if count is None else f'{name}  {count}'
    note = f'<text class="ca-note" x="{tx}" y="{ty+19}">{caption}</text>' if caption else ''
    return f'''<a data-town="{name}" href="#study-evidence" aria-label="Explore {label}" text-anchor="{anchor}">
      {line}<text x="{tx}" y="{ty}" class="ca-label">{label}</text>{note}</a>'''


def scale_bar(x,y,length,label):
    return f'<path d="M{x} {y-7}v7h{length}v-7" stroke="#214442" stroke-width="2" fill="none"/><text x="{x}" y="{y-13}" class="ca-small">{label}</text>'


def ayrshire():
    colours = {n:COLOURS[sum(count>k for k in (5,20,40))] for n,count,*_ in AYR if n!='Saltcoats'}
    land,xy = panel('ayrshire',12,12,876,colours)
    labels = ''
    for name,count,e,n,x,y,_ in AYR:
        anchor = 'end' if name in ('West Kilbride','Ardrossan','Stevenston','Saltcoats','Irvine') else 'middle'
        labels += marker(name,*xy(e,n),x,y,anchor=anchor,count=count)
    legend = ''.join(f'<rect x="{204+i*145}" y="727" width="30" height="16" fill="{colour}" stroke="#869f92"/><text x="{243+i*145}" y="741" class="ca-small">{label}</text>'
                     for i,(colour,label) in enumerate(zip(COLOURS,['1–5','6–20','21–40','41–62'])))
    return land+labels+scale_bar(46,654,876/68*8.04672,'5 miles')+'''
      <text class="ca-water" transform="translate(122,532) rotate(-55)">Firth of Clyde</text>
      <text x="26" y="741" class="ca-small">Directory profiles</text>'''+legend


def lanarkshire():
    colours = {'Libberton':'#98cdb1','Carnwath':'#cee3c6'}
    land,xy = panel('quothquan',12,12,550,colours)
    inset,regional = panel('clyde',579,51,309,{'Glasgow':'#e3b9a2',**colours})
    labels = ''
    for locations,project in ((LOCAL,xy),(INSET,regional)):
        for name,e,n,dx,dy,note,_ in locations:
            x,y = project(e,n)
            labels += marker(name,x,y,x+dx,y+dy,note,'end' if dx<0 else 'start')
    for name,e,n,project in [('Pettinain',295.332,642.679,xy),('Thankerton',297.294,637.927,xy),
                              ('Hamilton',272.554,655.506,regional),('Lanark',288.413,643.688,regional)]:
        x,y = project(e,n)
        labels += f'<circle cx="{x}" cy="{y}" r="3" fill="#143e40"/><text class="ca-note" x="{x+7 if name=="Hamilton" else x-6}" y="{y+6}" text-anchor="{"start" if name=="Hamilton" else "end"}">{name}</text>'
    bars = ''
    for i,(town,km) in enumerate([('Cormiston',2.4),('Libberton',3.3),('Carnwath',7.1),('Saltmarket',47)]):
        y=423+i*41
        bars+=f'<text class="ca-small" x="580" y="{y}">{town}</text><rect x="687" y="{y-9}" width="{km*2.6}" height="6" fill="#973e42"/><text class="ca-small" x="884" y="{y}" text-anchor="end">{km:g} km</text>'
    return land+inset+labels+bars+scale_bar(38,552,80,'2 km')+scale_bar(600,324,103.5,'20 km')+'''
      <text class="ca-heading" x="579" y="33">Saltmarket to Quothquan</text>
      <text class="ca-small" x="580" y="381">From Quothquan church</text>
      <path d="M532 33l-9 30 9-6 9 6Z" fill="#20433e"/><text x="526" y="83" class="ca-small">N</text>
      <text x="172" y="344" class="ca-water">River Clyde</text>
      <text x="407" y="210" class="ca-water">South Medwin</text>
      <text x="763" y="195" class="ca-water">River Clyde</text>
      <text x="310" y="127" class="ca-parish">CARNWATH</text>
      <text x="348" y="353" class="ca-parish">LIBBERTON</text>'''


def render(county, info, story, members, registry):
    ayr = county=='Ayrshire'
    destinations = {r[0]:r[-1] for r in (AYR if ayr else LOCAL+INSET)}
    choices = []
    for name,chapter in destinations.items():
        pattern = re.compile(r'\b'+re.escape(name)+r'\b',re.I)
        matches = []
        for slug in members:
            row = registry.get(slug,{})
            fields = [row.get(k) or '' for k in ('birthPlace','deathPlace')]
            if any(pattern.search(f) and not (name=='Symington' and 'Lanarkshire' in f)
                   and (name!='Glasgow' or f.lower().startswith('glasgow,')) for f in fields):
                matches.append(slug)
        event = '' if chapter is None else f'<a href="#chapter-{chapter}">{escape(story["chapters"][chapter]["title"])} →</a>'
        filter_button = f'<button type="button" data-members="{" ".join(matches)}">Show {len(matches)} matching profiles</button>' if matches else ''
        detail = (f'{dict((r[0],r[1]) for r in AYR)[name]} in the original directory. ' if ayr else '')
        detail += 'Matches use birth or death places, including estimates.' if matches else 'No matching birth or death place in this study.'
        choices.append(f'<div hidden data-info="{name}"><strong>{name}</strong> {detail} {event} {filter_button}</div>')
    return f'''<div class="ca-atlas">
      <div class="ca-controls"><button type="button" data-zoom="-1" aria-label="Zoom out">−</button>
      <button type="button" data-zoom="0">Fit</button><button type="button" data-zoom="1" aria-label="Zoom in">+</button>
      <button type="button" class="ca-expand">Enlarge map ⤢</button></div>
      <div class="ca-scroll"><svg class="cs-map" viewBox="0 0 900 {766 if ayr else 604}" aria-label="{escape(info['alt'])}">
      {ayrshire() if ayr else lanarkshire()}</svg></div>
      <div class="ca-info" aria-live="polite"><span>Choose a highlighted parish or place name to explore the records.</span>{''.join(choices)}</div>
    </div>'''
