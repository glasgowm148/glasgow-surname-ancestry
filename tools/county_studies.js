(() => {
  const root = document.querySelector('.cs-county');
  const viewer = root.querySelector('.cs-viewer');
  const atlas = root.querySelector('.ca-atlas');
  const figure = root.querySelector('#study-map');
  const frame = atlas.querySelector('.ca-scroll');
  const svg = frame.querySelector('.cs-map');
  const expand = atlas.querySelector('.ca-expand');
  let level = 0;
  function zoom(step) {
    const x = (frame.scrollLeft + frame.clientWidth / 2) / frame.scrollWidth;
    const y = (frame.scrollTop + frame.clientHeight / 2) / frame.scrollHeight;
    level = step ? Math.min(5, Math.max(0, level + step)) : 0;
    const box = svg.viewBox.baseVal;
    const maxHeight = viewer.open ? frame.clientHeight : innerHeight * .72;
    const fit = Math.min(frame.clientWidth, maxHeight * box.width / box.height);
    svg.style.width = fit * Math.pow(1.45, level) + 'px';
    frame.scrollLeft = x * frame.scrollWidth - frame.clientWidth / 2;
    frame.scrollTop = y * frame.scrollHeight - frame.clientHeight / 2;
    atlas.querySelector('[data-zoom="-1"]').disabled = !level;
    atlas.querySelector('[data-zoom="1"]').disabled = level === 5;
  }
  atlas.querySelectorAll('[data-zoom]').forEach(b => b.onclick = () => zoom(Number(b.dataset.zoom)));
  zoom(0);
  window.addEventListener('resize', () => zoom(0));
  expand.onclick = () => {
    if (viewer.open) return viewer.close();
    viewer.append(atlas);
    expand.textContent = 'Close ×';
    viewer.showModal();
    expand.focus();
    zoom(0);
  };
  viewer.onclose = () => {
    figure.prepend(atlas);
    expand.textContent = 'Enlarge map ⤢';
    zoom(0);
    expand.focus({preventScroll:true});
  };
  const info = atlas.querySelector('.ca-info');
  let selected = null;
  atlas.addEventListener('click', e => {
    const hit = e.target.closest('[data-town]');
    if (hit) {
      e.preventDefault();
      const town = hit.dataset.town;
      atlas.querySelectorAll('[data-town]').forEach(el => el.classList.toggle('ca-selected', el.dataset.town === town));
      for (const row of info.children) row.hidden = row.dataset.info !== town;
      return;
    }
    const match = e.target.closest('[data-members]');
    if (match) {
      selected = new Set(match.dataset.members.split(' '));
      reset.textContent = match.closest('[data-info]').dataset.info + ' ×';
      reset.hidden = false;
      input.value = '';
      filter();
      root.querySelector('.sp-all-people').scrollTop = 0;
    }
    if (match || e.target.closest('.ca-info a')) {
      if (viewer.open) viewer.close();
      if (match) root.querySelector('#study-evidence').scrollIntoView();
    }
  });
  const search = root.querySelector('.cs-search');
  const input = search.querySelector('input');
  const reset = document.createElement('button');
  reset.hidden = true;
  reset.type = 'button';
  reset.onclick = () => {selected = null;reset.hidden = true;filter();};
  search.prepend(reset);
  const groups = [...root.querySelectorAll('.sp-all-people .sp-people')];
  const people = groups.flatMap(group => [...group.children]);
  const normal = text => text.toLowerCase().replace(/[^\p{L}\p{N}]+/gu, ' ');
  const slugs = people.map(person => person.querySelector('a')?.pathname.split('/').pop().replace(/\.html$/, ''));
  const keys = people.map(person => normal(person.innerText + ' ' + (person.querySelector('a')?.pathname || '')));
  function filter() {
    const terms = normal(input.value).trim().split(' ');
    let count = 0;
    people.forEach((person, i) => {
      person.hidden = (selected && !selected.has(slugs[i])) || !terms.every(term => keys[i].includes(term));
      if (!person.hidden) count++;
    });
    for (const group of groups) {
      group.hidden = !group.querySelector(':scope > :not([hidden])');
      const heading = group.previousElementSibling;
      if (heading?.matches('.sp-people-group')) heading.hidden = group.hidden;
    }
    search.querySelector('output').textContent = count ? count + ' of ' + people.length : 'No matches';
  }
  search.hidden = false;
  input.addEventListener('input', filter);
  filter();
  function reveal() {
    const target = document.getElementById(location.hash.slice(1));
    if (!target || !root.contains(target)) return;
    if (target.closest('[hidden]')) {
      input.value = '';
      reset.click();
    }
    const details = target.closest('details');
    if (details) details.open = true;
    target.scrollIntoView();
  }
  window.addEventListener('hashchange', reveal);
  if (location.hash) reveal();
})();
