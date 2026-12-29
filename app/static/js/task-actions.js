/*
  The work actions on a task page (specification sections 4 and 6).

  Every rule is on the server: this file only sends the request and shows
  what came back. A button here is a shortcut to an action section 4.2
  allows, not the thing that decides whether it is allowed - if the page is
  a few seconds stale, the server answers 409 and the person reads why.

  The handover dialog autosaves a draft one second after typing stops
  (section 4.4), so a closed browser or a shift that ends first does not
  throw the half-written note away.
*/

const root = document.querySelector('[data-task-actions]');
const detail = document.querySelector('[data-task]');
if (root && detail) {
  setUp(root, detail.dataset.task);
}

function csrfToken() {
  return document.querySelector('meta[name="csrf-token"]')?.content || '';
}

async function send(path, body) {
  const response = await fetch(path, {
    method: body === undefined ? 'POST' : 'POST',
    headers: {
      'Content-Type': 'application/json',
      'X-CSRFToken': csrfToken(),
    },
    body: JSON.stringify(body || {}),
  });

  let payload = null;
  try {
    payload = await response.json();
  } catch {
    payload = null;
  }
  return { ok: response.ok, status: response.status, payload };
}

function setUp(root, taskId) {
  const message = document.querySelector('[data-task-message]');
  const handoverDialog = document.querySelector('[data-handover-dialog]');
  const reassignDialog = document.querySelector('[data-reassign-dialog]');

  function say(text, tone) {
    if (!message) return;
    message.textContent = text;
    message.className = `notice notice--${tone}`;
    message.hidden = false;
  }

  /* The page is rebuilt from the server rather than patched here: the
     status, the buttons and the note at the top all change together, and
     one reload cannot show half of a handover. */
  function refresh() {
    window.location.reload();
  }

  async function act(path, body, busy) {
    if (busy) busy.disabled = true;
    const { ok, payload } = await send(`/api/tasks/${taskId}${path}`, body);
    if (busy) busy.disabled = false;

    if (ok) {
      refresh();
      return true;
    }
    const text = payload?.error?.message || 'That did not work. Try again.';
    say(text, 'error');
    return false;
  }

  root.addEventListener('click', async (event) => {
    const button = event.target.closest('[data-action]');
    if (!button) return;
    event.preventDefault();

    switch (button.dataset.action) {
      case 'start':
        await act('/start', {}, button);
        break;
      case 'complete':
        await act('/complete', {}, button);
        break;
      case 'open-to-all':
        await act('/open-to-all', {}, button);
        break;
      case 'reopen':
        await act('/reopen', {}, button);
        break;
      case 'release':
        if (reassignDialog) reassignDialog.showModal();
        break;
      case 'open-handover':
        if (handoverDialog) {
          handoverDialog.showModal();
          handoverDialog.querySelector('textarea')?.focus();
        }
        break;
      default:
        break;
    }
  });

  if (handoverDialog) setUpHandover(handoverDialog, taskId, act);
  if (reassignDialog) setUpReassign(reassignDialog, act);
}

function setUpHandover(dialog, taskId, act) {
  const form = dialog.querySelector('[data-handover-form]');
  const error = dialog.querySelector('[data-handover-error]');
  const done = form.querySelector('[name="done"]');
  const notDone = form.querySelector('[name="not_done"]');
  const to = form.querySelector('[name="to_member_id"]');

  dialog.querySelector('[data-handover-cancel]')?.addEventListener('click', () => {
    dialog.close();
  });

  /* Section 4.4: autosave a draft one second after typing stops. */
  let timer = null;
  const autosave = () => {
    window.clearTimeout(timer);
    timer = window.setTimeout(() => {
      fetch(`/api/tasks/${taskId}/handover-draft`, {
        method: 'PUT',
        headers: {
          'Content-Type': 'application/json',
          'X-CSRFToken': csrfToken(),
        },
        body: JSON.stringify({ done: done.value, not_done: notDone.value }),
      }).catch(() => {
        /* A failed autosave is not worth interrupting anyone over: the
           note is still in the box, and submitting sends it in full. */
      });
    }, 1000);
  };
  done.addEventListener('input', autosave);
  notDone.addEventListener('input', autosave);

  form.addEventListener('submit', async (event) => {
    event.preventDefault();
    error.hidden = true;

    if (!done.value.trim() || !notDone.value.trim()) {
      error.textContent =
        'Say what is done and what is not done, so the next person can pick this up.';
      error.hidden = false;
      return;
    }

    const body = { done: done.value, not_done: notDone.value };
    if (to && to.value) body.to_member_id = Number(to.value);

    const sent = await act('/handover', body, form.querySelector('[type="submit"]'));
    if (!sent) dialog.close();
  });
}

function setUpReassign(dialog, act) {
  const form = dialog.querySelector('[data-reassign-form]');
  const to = form.querySelector('[name="to_member_id"]');

  dialog.querySelector('[data-reassign-cancel]')?.addEventListener('click', () => {
    dialog.close();
  });

  form.addEventListener('submit', async (event) => {
    event.preventDefault();
    const body = to.value ? { to_member_id: Number(to.value) } : {};
    const sent = await act('/release', body, form.querySelector('[type="submit"]'));
    if (!sent) dialog.close();
  });
}
