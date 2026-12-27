"""County reading layout for the two Scottish research groups."""
from html import escape as esc
from pathlib import Path
import county_atlas


HERE = Path(__file__).parent


def map_url(info):
    return '/assets/research/county-maps/' + Path(info['source']).name


def publish_map(info, web):
    """Keep the original artwork at full resolution, including the credits."""
    source = HERE.parent / 'research' / info['source']
    target = web / map_url(info).lstrip('/')
    target.parent.mkdir(parents=True, exist_ok=True)
    data = source.read_bytes()
    if not target.exists() or target.read_bytes() != data:
        target.write_bytes(data)


def render(branch, group, story, registry, person_link, directory, chronology, places, findings, *, inline=esc):
    county = esc(group['county'])
    edition = group['evidence'][0][1]
    info = story['map']
    image = esc(map_url(info))
    jumps = ''.join(f'<a href="#chapter-{i}">{esc(ch["place"])}</a>'
                    for i, ch in enumerate(story['chapters']))
    chapters = []
    for i, (chapter, cluster) in enumerate(zip(story['chapters'], story['clusters'], strict=True)):
        relatives = []
        for slug in cluster['people']:
            if slug not in branch['members']:
                continue
            relatives.append(f'<li>{person_link(slug)}<small>{esc(cluster["roles"][slug])}</small></li>')
        body = ''.join(f'<p>{inline(text)}</p>' for text in chapter['body'])
        chapters.append(f'''<article class="cs-entry" id="chapter-{i}">
          <div><span class="cs-eyebrow">{esc(chapter['place'])} &nbsp; · &nbsp; {esc(chapter['period'])}</span>
          <h2>{esc(chapter['title'])}</h2>{body}
          <a class="cs-ref" href="{edition}#{chapter['source']}">Read the evidence and sources →</a></div>
          <aside id="cluster-{cluster['id']}"><h3>People in the records</h3><ul>{''.join(relatives)}</ul></aside></article>''')
    related = ''.join(f'<a href="{esc(row["url"])}">{esc(row["label"])}</a>' for row in story['related'])
    records = f'/records/?branch={branch["id"]}'
    total = len(branch['members'])
    return f'''<div class="cs-county">
      <section id="study-hero" class="cs-hero"><div id="study-families">
        <div><a class="cs-eyebrow" href="/branches/scottish-families/">Scottish families</a> &nbsp; / &nbsp; County study</div>
        <h1>The Glasgows of <em>{county}</em></h1>
        <p>{esc(story['standfirst'])}</p>
        <a class="cs-primary" href="{edition}">Read the full illustrated study →</a>
        <nav class="cs-jumps" aria-label="Stories by place">{jumps}</nav>
      </div>
      <figure id="study-map">
        {county_atlas.render(county, info, story, branch['members'], registry)}
        <figcaption>{esc(info['caption'])} <a href="{image}">Original map ↗</a><br>
        National Records of Scotland, 1930 civil parishes. Contains OS data © Crown copyright and database right 2026.</figcaption>
      </figure></section>
      <dialog class="cs-viewer" aria-label="{county} map"></dialog>
      <nav aria-label="County study" class="cs-nav">
        <a href="#study-story">Family stories</a><a href="#study-evidence">{total} people</a>
        <a href="{records}">{branch['record_count']:,} record associations</a>
        <a href="#county-sources">Sources &amp; timeline</a></nav>
      <section id="study-story"><div>{''.join(chapters)}</div></section>
      <section id="study-question"><span class="cs-eyebrow">Open question</span><h2>{esc(group['question'])}</h2>
        <p>{esc(group['conclusion'])}</p><p>{esc(group['next'])}</p></section>
      <section id="study-evidence"><h2>People in the study</h2>
        <p>Includes relatives, witnesses and possible matches. A shared place alone cannot establish kinship.</p>
        <a href="{edition}#family-directory">Browse the family directory by generation →</a>
        <div class="cs-search" hidden><input type="search" aria-label="Find a person" placeholder="Search names, dates or WikiTree IDs">
        <output aria-live="polite"></output></div>{directory}
      </section>
      <section id="county-sources"><h2>Sources &amp; timeline</h2>
        <a href="{edition}#source-references">Source notes and original references →</a>
        <details><summary>Timeline of dated records</summary>{chronology}</details>
        <details><summary>Places in the records</summary>{places}</details>
        {findings}<h3>Related studies</h3><nav class="cs-nav">{related}</nav>
      </section></div><script>{(HERE/'county_studies.js').read_text()}</script>'''
