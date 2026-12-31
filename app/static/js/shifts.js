/* The add and edit person form (specification section 7.7).
 *
 * The form works without this: the server accepts whatever rows are posted,
 * and with no JavaScript there is still one row to fill in. This lets the
 * same hours be added to several days at once, and says how long each shift
 * is while it is being written.
 *
 * The rules are the server's (app/services/shifts.py). What is repeated here
 * is only enough to answer before the form is sent.
 */

const DAY = 24 * 60;
const WEEK = 7 * DAY;
/* PersonForm takes no more than this many. */
const MOST = 21;

function minutes(value) {
  const [hours, mins] = value.split(':').map(Number);
  return hours * 60 + mins;
}

/* Section 4.6: an end at or before the start is the next day. */
function lengthOf(start, end) {
  const span = minutes(end) - minutes(start);
  return span > 0 ? span : span + DAY;
}

/* The week is a circle, so a shift late on Sunday meets Monday morning. */
function overlap(one, other) {
  const from = one.day * DAY + minutes(one.start);
  const to = other.day * DAY + minutes(other.start);
  const ahead = (to - from + WEEK) % WEEK;
  const behind = (from - to + WEEK) % WEEK;
  return ahead < lengthOf(one.start, one.end) || behind < lengthOf(other.start, other.end);
}

function inHours(total) {
  const hours = Math.floor(total / 60);
  const mins = total % 60;
  if (!mins) return `${hours} h`;
  return hours ? `${hours} h ${mins} min` : `${mins} min`;
}

function listed(names) {
  if (names.length < 2) return names.join('');
  return `${names.slice(0, -1).join(', ')} and ${names[names.length - 1]}`;
}

function initShifts(form) {
  const section = form.querySelector('[data-shifts]');
  const list = section.querySelector('[data-shift-list]');
  const planner = section.querySelector('[data-shift-planner]');
  const message = section.querySelector('[data-plan-message]');
  const empty = section.querySelector('[data-shift-empty]');
  const total = section.querySelector('[data-shift-total]');
  const days = [...planner.querySelectorAll('[data-plan-day]')];
  const startBox = planner.querySelector('[data-plan-start]');
  const endBox = planner.querySelector('[data-plan-end]');
  const addButton = planner.querySelector('[data-plan-add]');

  const rows = () => [...list.querySelectorAll('.shift-row')];
  const partsOf = (row) => ({
    day: row.querySelector('select'),
    start: row.querySelectorAll('input')[0],
    end: row.querySelectorAll('input')[1],
  });
  const read = (row) => {
    const { day, start, end } = partsOf(row);
    return { day: Number(day.value), start: start.value, end: end.value };
  };
  const isWhole = (shift) => Boolean(shift.start && shift.end);

  /* The server always draws one row, so there is always one to copy. */
  const pattern = rows()[0].cloneNode(true);
  const dayNames = [...pattern.querySelectorAll('option')].map((option) => option.textContent.trim());

  function refresh() {
    let sum = 0;
    rows().forEach((row, index) => {
      row.querySelectorAll('input, select').forEach((field) => {
        field.name = field.name.replace(/shifts-\d+/, `shifts-${index}`);
        field.id = field.id.replace(/shifts-\d+/, `shifts-${index}`);
      });
      const shift = read(row);
      const note = row.querySelector('[data-shift-length]');
      if (!isWhole(shift)) {
        note.textContent = 'Needs both times';
        return;
      }
      const span = lengthOf(shift.start, shift.end);
      sum += span;
      const nextDay = minutes(shift.start) + span > DAY;
      note.textContent =
        inHours(span) + (nextDay ? `, ends ${dayNames[(shift.day + 1) % 7]}` : '');
    });
    empty.hidden = rows().length > 0;
    /* On the edit page the planner is folded away; with no week it is needed. */
    if (!rows().length && planner.matches('details')) planner.open = true;
    total.hidden = sum === 0;
    total.textContent = `${inHours(sum)} a week`;
  }

  function addPlanned() {
    const start = startBox.value;
    const end = endBox.value;
    const chosen = days.filter((box) => box.checked);
    if (!chosen.length || !start || !end) {
      message.textContent = chosen.length
        ? 'Enter a start and an end time.'
        : 'Choose at least one day.';
      return;
    }

    const refused = [];
    chosen.forEach((box) => {
      const shift = { day: Number(box.value), start, end };
      const taken = rows().map(read).filter(isWhole).some((other) => overlap(shift, other));
      if (taken || rows().length >= MOST) {
        refused.push(dayNames[shift.day]);
        return;
      }
      const row = pattern.cloneNode(true);
      const parts = partsOf(row);
      parts.day.value = String(shift.day);
      parts.start.value = start;
      parts.end.value = end;
      list.append(row);
      box.checked = false;
    });

    /* In the order of the week, however they were added. */
    rows()
      .sort((a, b) => {
        const one = read(a);
        const other = read(b);
        return one.day - other.day || one.start.localeCompare(other.start);
      })
      .forEach((row) => list.append(row));
    refresh();
    message.textContent = refused.length
      ? `Not added for ${listed(refused)}: there is already a shift at that time.`
      : '';
  }

  pattern.querySelectorAll('input').forEach((field) => { field.value = ''; });
  /* The blank row is for a page with no JavaScript; the planner replaces it. */
  rows().forEach((row) => {
    const shift = read(row);
    if (!shift.start && !shift.end) row.remove();
  });
  if (!rows().length) days.slice(0, 5).forEach((box) => { box.checked = true; });
  planner.hidden = false;
  refresh();

  addButton.addEventListener('click', addPlanned);
  /* Enter in a time box means "add these", not "send the form". */
  [startBox, endBox].forEach((box) =>
    box.addEventListener('keydown', (event) => {
      if (event.key !== 'Enter') return;
      event.preventDefault();
      addPlanned();
    }),
  );
  list.addEventListener('input', refresh);
  list.addEventListener('click', (event) => {
    const button = event.target.closest('[data-remove-shift]');
    if (!button) return;
    const row = button.closest('.shift-row');
    const next = row.nextElementSibling || row.previousElementSibling;
    row.remove();
    refresh();
    (next?.querySelector('[data-remove-shift]') || days[0]).focus();
  });

  /* Hours that were chosen and never added would be lost without a word. */
  form.addEventListener('submit', (event) => {
    const isMember = form.querySelector('[name="role"]:checked')?.value === 'member';
    if (!isMember || rows().length) return;
    event.preventDefault();
    message.textContent = 'Add at least one shift. Choose the days and hours, then press Add shifts.';
    addButton.focus();
    section.scrollIntoView({ block: 'nearest' });
  });
}

/* What the clock says there now, so a wrong time zone is noticed here and
   not at the first handover. */
function initZoneClock(form) {
  const box = form.querySelector('#timezone');
  const clock = form.querySelector('[data-zone-clock]');
  const show = () => {
    let text = '';
    try {
      if (box.value) {
        const now = new Intl.DateTimeFormat(undefined, {
          timeZone: box.value, weekday: 'long', hour: 'numeric', minute: '2-digit',
        }).format(new Date());
        text = `It is ${now} there now.`;
      }
    } catch {
      /* Half a name is not a time zone yet. */
    }
    clock.textContent = text;
  };
  box.addEventListener('input', show);
  show();
}

export function initPersonForm() {
  const form = document.querySelector('[data-person-form]');
  if (!form) return;
  initShifts(form);
  initZoneClock(form);
}
