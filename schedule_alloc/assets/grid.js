// Behaviour of the weekly timetable made by render.grid. `root` contains its HTML;
// `state` outlives a redraw; `send` reports an edit (null when the page is read-only).
// Where a key is typed into a field rather than meant as a shortcut. Not radio
// buttons and checkboxes: a click leaves the focus on them.
const TYPING = 'textarea, select, [contenteditable], '
  + 'input:not([type="radio"]):not([type="checkbox"]):not([type="range"]):not([type="button"])';

function setupTimetable(root, weeks, state, send) {
  const $ = (q) => root.querySelector(q);
  const all = (q) => [...root.querySelectorAll(q)];
  const timetable = $('.timetable');

  // --- weeks: remembered, so a reload stays on the same one. Storage can be
  // unavailable (privacy settings); the timetable works without it.
  const KEY = 'timetable-week';
  if (state.week === undefined) {
    try { state.week = parseInt(sessionStorage.getItem(KEY)); } catch (e) { /* no storage */ }
  }
  function showWeek(week) {
    state.week = Math.min(weeks.max, Math.max(weeks.min, week || weeks.min));
    try { sessionStorage.setItem(KEY, state.week); } catch (e) { /* no storage */ }
    $('.week-label').textContent = weeks.labels[state.week];
    all('.header-cell .date').forEach((cell) => { cell.textContent = (weeks.dates[state.week] || [])[cell.dataset.day] || ''; });
    all('.picker-row[data-week]').forEach((row) => row.classList.toggle('current', +row.dataset.week === state.week));
    $('.prev').disabled = state.week <= weeks.min;
    $('.next').disabled = state.week >= weeks.max;
    all('.class-block[data-weeks]').forEach((block) => {
      block.hidden = !JSON.parse(block.dataset.weeks).includes(state.week);
      const lane = JSON.parse(block.dataset.clash || '{}')[state.week];
      block.classList.toggle('clash', !!lane);
      if (lane) {
        block.style.setProperty('--lane', lane[0]);
        block.style.setProperty('--lanes', lane[1]);
      }
    });
  }
  $('.prev').onclick = () => showWeek(state.week - 1);
  $('.next').onclick = () => showWeek(state.week + 1);
  showWeek(state.week);

  // --- the calendar under the week label, a month at a time: a click on a week goes there
  const picker = $('.picker');
  const weekButton = $('.week');
  const pages = all('.picker-page');
  let page = 0;
  function showPage(i) {
    page = Math.min(pages.length - 1, Math.max(0, i));
    pages.forEach((p, j) => { p.hidden = j !== page; });
    if (pages.length < 2) return;
    $('.picker-title').textContent = pages[page].dataset.title;
    $('.picker-prev').disabled = page === 0;
    $('.picker-next').disabled = page === pages.length - 1;
  }
  function showPicker(open) {
    picker.hidden = !open;
    weekButton.setAttribute('aria-expanded', open);
    if (open) showPage(Math.max(0, pages.findIndex((p) => p.querySelector('.current'))));
  }
  weekButton.onclick = () => showPicker(picker.hidden);
  if (pages.length > 1) {
    $('.picker-prev').onclick = () => showPage(page - 1);
    $('.picker-next').onclick = () => showPage(page + 1);
  }
  all('.picker-row[data-week]').forEach((row) => {
    row.onclick = () => { showWeek(+row.dataset.week); showPicker(false); };
  });
  timetable.addEventListener('click', (e) => { if (!e.target.closest('.nav')) showPicker(false); });
  const now = new Date();
  const today = [now.getFullYear(), now.getMonth() + 1, now.getDate()].map((n) => String(n).padStart(2, '0')).join('-');
  root.querySelectorAll(`.picker [data-date="${today}"]`).forEach((day) => day.classList.add('today'));

  // --- every week at once (Cả kỳ, the default) or one week: remembered the same way
  const VIEW_KEY = 'timetable-view';
  if (state.allWeeks === undefined) {
    try { state.allWeeks = sessionStorage.getItem(VIEW_KEY) !== 'week'; } catch (e) { /* no storage */ }
  }
  function showView(allWeeks) {
    state.allWeeks = allWeeks;
    try { sessionStorage.setItem(VIEW_KEY, allWeeks ? 'all' : 'week'); } catch (e) { /* no storage */ }
    timetable.classList.toggle('all-weeks', allWeeks);
    if (allWeeks) showPicker(false);
    $('.view-week').setAttribute('aria-pressed', !allWeeks);
    $('.view-all').setAttribute('aria-pressed', allWeeks);
  }
  $('.view-week').onclick = () => showView(false);
  $('.view-all').onclick = () => showView(true);
  showView(state.allWeeks !== false);

  // On a narrow screen the days scroll sideways: stay on the same one.
  const wrapper = $('.schedule-wrapper');
  wrapper.scrollLeft = state.scroll || 0;
  wrapper.onscroll = () => { state.scroll = wrapper.scrollLeft; };

  // --- errors and warnings
  const status = $('.status');
  function showIssues(open) {
    state.issuesOpen = open;
    $('.issues').hidden = !open;
    status.setAttribute('aria-expanded', open);
  }
  if (status) {
    status.onclick = () => showIssues(!state.issuesOpen);
    showIssues(!!state.issuesOpen);
  }

  // --- keys: Escape closes what is open, else stops choosing another class;
  // ← → go to the week before / after, V switches the view. Not while typing,
  // nor when something else used the key (the course table's arrows).
  const closeMenus = () => all('.menu').forEach((m) => { m.hidden = true; });
  const onKey = (e) => {
    if (e.key === 'Escape') {
      if (!picker.hidden) showPicker(false);
      else if (all('.menu').some((m) => !m.hidden)) closeMenus();
      else if (send && $('.editing-bar')) send({ act: 'cancel' });
      return;
    }
    const target = e.composedPath()[0];
    const inside = (q) => target instanceof Element && !!target.closest(q);
    if (e.defaultPrevented || e.ctrlKey || e.metaKey || e.altKey || inside(TYPING) || inside('[role="grid"]')) return;
    const arrow = e.key === 'ArrowLeft' || e.key === 'ArrowRight';
    if (e.key.toLowerCase() === 'v') showView(!state.allWeeks);
    // A focused radio button moves to the next choice on ← →.
    else if (!state.allWeeks && arrow && !inside('input[type="radio"]')) {
      showWeek(state.week + (e.key === 'ArrowLeft' ? -1 : 1));
    } else return;
    e.preventDefault();
  };
  document.addEventListener('keydown', onKey);
  const cleanup = () => document.removeEventListener('keydown', onKey);

  // --- editing
  if (!send) return cleanup;
  // Show where the rest of a class would go, e.g. the lecture of an exercise class.
  function preview(ids) {
    timetable.classList.toggle('previewing', ids.length > 0);
    all('.slot').forEach((slot) => slot.classList.toggle(
      'preview', JSON.parse(slot.dataset.ids).some((id) => ids.includes(id))));
  }
  all('[data-act]').forEach((button) => {
    button.onclick = (e) => {
      e.stopPropagation();
      send({ act: button.dataset.act, course: button.dataset.course, kind: button.dataset.kind, id: button.dataset.id });
    };
  });
  all('.slot').forEach((slot) => {
    const ids = JSON.parse(slot.dataset.ids);
    slot.onmouseenter = () => preview(ids);
    slot.onmouseleave = () => preview([]);
    if (slot.dataset.act) return;  // one class only: the click takes it
    slot.onclick = (e) => {
      e.stopPropagation();
      const menu = slot.nextElementSibling;
      const open = menu.hidden;
      closeMenus();
      menu.hidden = !open;
    };
  });
  all('.menu button').forEach((button) => {
    button.onmouseenter = () => preview([button.dataset.id]);
    button.onmouseleave = () => preview([]);
  });
  timetable.onclick = (e) => {
    closeMenus();
    const tapped = matchMedia('(hover: none)').matches && e.target.closest('.class-block');
    all('.class-block').forEach((block) => block.classList.toggle('open', block === tapped));
  };
  return cleanup;
}
