// The guided tour (steps in app.TOUR): dims the page around one control at a
// time, with a bubble beside it. The page stays usable underneath. Some steps
// wait for the user to do the thing, then move on by themselves.
// Kept on window: a Streamlit rerun calls the component again, mid-tour.
const tour = window.__tour ??= { seen: 0, active: null };

// Where a key is typed into a field rather than meant as a shortcut. Not radio
// buttons and checkboxes: a click leaves the focus on them.
const TYPING = 'textarea, select, [contenteditable], '
  + 'input:not([type="radio"]):not([type="checkbox"]):not([type="range"]):not([type="button"])';

function openSidebar() {
  const bar = document.querySelector('[data-testid="stSidebar"]');
  const r = bar?.getBoundingClientRect();
  return r && r.width > 40 && r.right > 40 ? bar : null;
}

// The sidebar, or something in it, while the sidebar is closed (e.g. on phones):
// the button that opens it.
function tourTarget(step) {
  const opener = () => document.querySelector('[data-testid="stExpandSidebarButton"]');
  if (step.target === 'sidebar') return openSidebar() || opener();
  const el = document.querySelector(step.target);
  if (el && el.closest('[data-testid="stSidebar"]') && !openSidebar()) return opener();
  return el && el.getBoundingClientRect().height > 0 ? el : null;
}

function tourHas(wait) {
  return !!(wait && wait.appear && document.querySelector(wait.appear));
}

function tourStart(steps, primary) {
  tourEnd();
  const app = getComputedStyle(document.querySelector('.stApp') || document.body);
  const spot = document.createElement('div');
  const bubble = document.createElement('div');
  spot.className = 'tour-spot';
  bubble.className = 'tour-bubble';
  bubble.setAttribute('role', 'dialog');
  for (const el of [spot, bubble]) {
    el.style.setProperty('--tour-primary', primary);
    el.style.setProperty('--tour-bg', app.backgroundColor);
    el.style.setProperty('--tour-fg', app.color);
    el.style.fontFamily = app.fontFamily;
    document.body.append(el);
  }
  const t = { steps, spot, bubble, i: 0, waiting: false, done: 0, raf: 0 };
  bubble.addEventListener('click', (e) => {
    const act = e.target.closest('button')?.dataset.act;
    if (act === 'end') tourEnd();
    else if (act === 'back') tourGo(t, t.i - 1, -1);
    else if (act === 'next') tourGo(t, t.i + 1, 1);
  });
  // A click on the target of a 'click' step: move on once the page has rerun.
  t.onClick = (e) => {
    const step = t.steps[t.i];
    if (t.waiting && step.wait.click && tourTarget(step)?.contains(e.target)) t.done = performance.now();
  };
  t.onKey = (e) => {
    const typing = e.target instanceof Element && e.target.closest(TYPING);
    if (e.key === 'Escape' && !typing) tourEnd();
  };
  document.addEventListener('click', t.onClick, true);
  document.addEventListener('keydown', t.onKey);
  tour.active = t;
  tourGo(t, 0, 1);
  const frame = () => {
    tourFrame(t);
    if (tour.active === t) t.raf = requestAnimationFrame(frame);
  };
  frame();
}

function tourEnd() {
  const t = tour.active;
  if (!t) return;
  cancelAnimationFrame(t.raf);
  document.removeEventListener('click', t.onClick, true);
  document.removeEventListener('keydown', t.onKey);
  t.spot.remove();
  t.bubble.remove();
  tour.active = null;
}

// Shows step i, or the next one in direction dir whose target is on the page.
function tourGo(t, i, dir) {
  while (i >= 0 && i < t.steps.length && !tourTarget(t.steps[i])) i += dir;
  if (i < 0) return tourGo(t, 0, 1);
  if (i >= t.steps.length) return tourEnd();
  const step = t.steps[i], last = i === t.steps.length - 1;
  t.i = i;
  t.done = 0;
  t.waiting = !!step.wait && !tourHas(step.wait);
  // The same buttons in the same places on every step: greyed out rather than gone.
  t.bubble.innerHTML = '<button type="button" data-act="end" class="tour-close" title="Thoát hướng dẫn" '
    + 'aria-label="Thoát hướng dẫn"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M19 6.41 17.59 5 12 '
    + '10.59 6.41 5 5 6.41 10.59 12 5 17.59 6.41 19 12 13.41 17.59 19 19 17.59 13.41 12z"/></svg></button>'
    + `<div class="tour-text">${step.text}</div>`
    + (t.waiting ? `<div class="tour-hint">${step.hint}</div>` : '')
    + `<div class="tour-bar"><span class="tour-count">${i + 1}/${t.steps.length}</span>`
    + `<button type="button" data-act="back"${i > 0 ? '' : ' disabled'}>Quay lại</button>`
    + `<button type="button" data-act="${last ? 'end' : 'next'}" class="tour-main"${t.waiting ? ' disabled' : ''}>`
    + `${last ? 'Xong' : 'Tiếp'}</button></div>`;
  const el = tourTarget(step);
  if (step.target !== 'sidebar') {
    el.style.scrollMarginTop = '5rem';  // clear of Streamlit's header
    const tall = el.getBoundingClientRect().height > innerHeight * 0.6;
    el.scrollIntoView({ block: tall ? 'start' : 'center', behavior: 'smooth' });
  }
}

function tourFrame(t) {
  const step = t.steps[t.i], el = tourTarget(step);
  const active = document.activeElement;
  // Out of the way while typing in the target (its list opens over the dimmed
  // page) and while a Streamlit dialog is open.
  const hide = !el || document.querySelector('[data-testid="stDialog"]')
    || (active && el.contains(active) && active.matches('input, textarea'));
  t.spot.hidden = t.bubble.hidden = !!hide;
  if (t.waiting) {
    const settled = !document.querySelector('[data-testid="stSpinner"]');
    if (step.wait.appear && tourHas(step.wait)) t.done ||= performance.now();
    if (t.done && settled && performance.now() - t.done > 400) return tourGo(t, t.i + 1, 1);
  }
  if (hide) return;
  const pad = 6, gap = 12, edge = 8;
  const r = el.getBoundingClientRect();
  Object.assign(t.spot.style, {
    left: `${r.left - pad}px`, top: `${r.top - pad}px`,
    width: `${r.width + 2 * pad}px`, height: `${r.height + 2 * pad}px`,
  });
  const bw = t.bubble.offsetWidth, bh = t.bubble.offsetHeight;
  const clamp = (v, lo, hi) => Math.max(lo, Math.min(v, hi));
  const x = clamp(r.left, edge, innerWidth - bw - edge), y = clamp(r.top, edge, innerHeight - bh - edge);
  const spots = [
    [x, r.bottom + pad + gap, r.bottom + pad + gap + bh <= innerHeight - edge],  // below
    [x, r.top - pad - gap - bh, r.top - pad - gap - bh >= edge],  // above
    [r.right + pad + gap, y, r.right + pad + gap + bw <= innerWidth - edge],  // right
    [r.left - pad - gap - bw, y, r.left - pad - gap - bw >= edge],  // left
  ];
  const [left, top] = spots.find((s) => s[2]) || [(innerWidth - bw) / 2, innerHeight - bh - 2 * edge];
  t.bubble.style.left = `${left}px`;
  t.bubble.style.top = `${top}px`;
}

// Starts on this browser's first visit, and when Hướng dẫn was clicked (data.tour counts the clicks).
// Not by itself on a shared schedule, which can't be changed: on the first visit to an own one.
function tourUpdate(data) {
  let first = false;
  if (!data.viewing) try {
    if (!localStorage.getItem('guide-seen')) {
      localStorage.setItem('guide-seen', '1');
      first = true;
    }
  } catch {}  // storage blocked: no tour rather than a tour on every visit
  if (!first && data.tour <= tour.seen) return;
  tour.seen = data.tour;
  setTimeout(() => tourStart(data.steps, data.primary), first ? 600 : 0);  // first: let the page settle
}
