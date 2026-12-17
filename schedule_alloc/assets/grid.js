// Behaviour of the weekly timetable made by render.grid. `root` contains its HTML;
// `state` outlives a redraw; `send` reports an edit (null when the page is read-only).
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
    $('.week').textContent = weeks.labels[state.week];
    $('.prev').disabled = state.week <= weeks.min;
    $('.next').disabled = state.week >= weeks.max;
    all('.class-block').forEach((block) => {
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

  // --- editing
  if (!send) return () => {};
  const closeMenus = () => all('.menu').forEach((m) => { m.hidden = true; });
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

  const onKey = (e) => {
    if (e.key !== 'Escape') return;
    if (all('.menu').some((m) => !m.hidden)) closeMenus();
    else if ($('.editing-bar')) send({ act: 'cancel' });
  };
  document.addEventListener('keydown', onKey);
  return () => document.removeEventListener('keydown', onKey);
}
