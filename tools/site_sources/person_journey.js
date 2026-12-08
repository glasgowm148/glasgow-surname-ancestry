/* Reader links and reviewed father assessments from the public person model. */
(async () => {
  const page = document.querySelector('main');
  const slug = location.pathname.match(/^\/people\/([a-z0-9_-]+)\.html$/i)?.[1].toLowerCase();
  if (!page || !slug || page.querySelector('#family-question')) return;
  const name = page.querySelector('h1')?.textContent.trim() || slug;
  function contextual(path) {
    const url = new URL(path, location.href);
    url.searchParams.set('fromPerson', slug);
    url.searchParams.set('fromName', name);
    return url.pathname + url.search + url.hash;
  }
  // Keep the way back even when a reader starts from an existing map or study link.
  for (const anchor of page.querySelectorAll('a[href]')) {
    const url = new URL(anchor.href, location.href);
    if (url.origin === location.origin && (/^\/(?:onetree|records|connections|sources)\/$/.test(url.pathname) || /^\/branches\/[\w-]+\/$/.test(url.pathname))) {
      anchor.href = contextual(url);
    }
  }
  const header = page.querySelector('.dossier-header, header') || page.querySelector('h1');
  if (!header) return;
  let model;
  try {
    if (window.GlasgowResearch?.person) model = await window.GlasgowResearch.person(slug);
    else {
      const response = await fetch('/assets/research/people/' + encodeURIComponent(slug) + '.json');
      if (!response.ok) return;
      model = await response.json();
    }
  } catch { return; }
  if (!model || model.catalogue_id?.toLowerCase() !== slug) return;
  const parents = model.relationships?.parents || [];
  const fathers = parents.filter(edge =>
    edge.relationship === 'father' && !edge.withheld && edge.lifecycle !== 'historical' &&
    !['superseded','historical','rejected'].includes(edge.display) && !['superseded','rejected','excluded'].includes(edge.status));
  const entry = document.createElement('section');
  entry.id = 'family-question';
  const title = document.createElement('h2');
  title.textContent = 'Who was ' + name + '’s father?';
  entry.append(title);
  if (!fathers.length) {
    const summary = document.createElement('p');
    summary.textContent = 'The catalogue has no named father for this person.';
    entry.append(summary);
  }
  for (const edge of fathers) {
    const summary = document.createElement('p');
    const title = document.createElement('strong');
    const imported = edge.tree_relationship && edge.probability?.method === 'not_individually_assessed';
    const grade = imported ? 'Imported tree link' : edge.status_label || edge.status;
    const rating = edge.probability?.label;
    title.textContent = [edge.name || edge.id || 'Unnamed candidate', grade,
      rating?.includes('%') ? rating : ''].filter(Boolean).join(' · ');
    summary.append(title);
    const reason = imported ? 'The tree names this father. The project has no individual evidence rating for this link.'
      : edge.basis || edge.reason || edge.tree_status_label;
    if (reason) summary.append(document.createElement('br'), reason.split(/(?<=[.!?])\s+(?=[A-Z])/)[0]);
    entry.append(summary);
  }
  const links = document.createElement('p');
  function link(label, path) {
    if (links.childNodes.length) links.append(' · ');
    const anchor = document.createElement('a');
    anchor.href = path;
    anchor.textContent = label;
    links.append(anchor);
  }
  const argument = page.querySelector('#parents-account') || page.querySelector('#research-findings') ||
    page.querySelector('#family') || page.querySelector('#sources');
  if (argument) link('Read the evidence', location.pathname + location.search + '#' + argument.id);
  if (page.querySelector('#next-checks-account')) link('What could change the answer?', location.pathname + '#next-checks-account');
  if (model.atlas) {
    const family = '/onetree/#person=' + encodeURIComponent(model.selection_id || model.id) + '&view=family';
    const hasAlternatives = fathers.length > 1 || parents.some(edge => edge.display === 'alternative');
    link(hasAlternatives ? 'Compare parent theories in the family tree' : 'See the family tree', contextual(family));
  }
  link('Find records for ' + name, contextual('/records/?person=' + encodeURIComponent(slug)));
  for (const study of model.branches || []) {
    if (['research', 'place'].includes(study.kind) && /^\/branches\/[\w-]+\/$/.test(study.url)) {
      link('Read the ' + study.label + ' study', contextual(study.url + '#study-families'));
    }
  }
  entry.append(links);
  header.after(entry);
})();
