/*
  The work actions on a task (specification sections 4, 6 and 7.4).

  Every rule is on the server: this file only sends the request and shows
  what came back. A button here is a shortcut to an action section 4.2
  allows, not the thing that decides whether it is allowed - if the page is
  a few seconds stale, the server answers 409 and the person reads why.

  The same code runs on the full task page and inside the sliding panel,
  which is why it takes the element to work on rather than looking the
  whole document up.

  The handover dialog autosaves a draft one second after typing stops
  (section 4.4), so a closed browser or a shift that ends first does not
  throw the half-written note away.
*/

export function csrfToken() {
  return document.querySelector('meta[name="csrf-token"]')?.content || '';
}

export async function send(path, body, method = 'POST') {
  const response = await fetch(path, {
    method,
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

/* Section 8.6: a change is announced politely, not just drawn. */
export function announce(text) {
  const region = document.getElementById('live-region');
  if (region) region.textContent = text;
}

/*
  Wire up one task's buttons and dialogs.

  detail    - the [data-task] element holding this task.
  onChanged - called after the server has accepted an action, so the caller
              can redraw whatever it owns.

  Returns the few things a board needs to drive from a drag.
*/
export function initTaskActions(detail, { onChanged } = {}) {
  const taskId = detail.dataset.task;
  const root = detail.querySelector('[data-task-actions]');
  const message = detail.querySelector('[data-task-message]');
  const handoverDialog = detail.querySelector('[data-handover-dialog]');
  const reassignDialog = detail.querySelector('[data-reassign-dialog]');

  function say(text, tone) {
    if (!message) return;
    message.textContent = text;
    message.className = `notice notice--${tone}`;
    message.hidden = false;
    if (tone === 'error') announce(text);
  }

  async function act(path, body, busy, method = 'POST') {
    if (busy) busy.disabled = true;
    const { ok, payload } = await send(`/api/tasks/${taskId}${path}`, body, method);
    if (busy) busy.disabled = false;

    if (ok) {
      if (onChanged) onChanged();
      return true;
    }
    const text = payload?.error?.message || 'That did not work. Try again.';
    say(text, 'error');
    return false;
  }

  function openHandover() {
    if (!handoverDialog) return false;
    handoverDialog.showModal();
    handoverDialog.querySelector('textarea')?.focus();
    return true;
  }

  function openRelease() {
    if (!reassignDialog) return false;
    reassignDialog.showModal();
    return true;
  }

  if (root) {
    root.addEventListener('click', async (event) => {
      const button = event.target.closest('button[data-action]');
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
          openRelease();
          break;
        case 'open-handover':
          openHandover();
          break;
        default:
          break;
      }
    });
  }

  /* The cards an admin changes in place. The version goes with it, so a
     change somebody else made first is refused, never overwritten. */
  detail.addEventListener('submit', (event) => {
    const form = event.target.closest('[data-fact]');
    if (!form) return;
    event.preventDefault();
    const chosen = new FormData(form);
    const body = { version: Number(detail.dataset.version) };
    let path = '';
    let method = 'PATCH';
    switch (form.dataset.fact) {
      case 'assignees':
        path = '/assignees';
        method = 'PUT';
        body.assignee_ids = chosen.getAll('assignee_ids').map(Number);
        break;
      case 'labels':
        body.label_ids = chosen.getAll('label_ids').map(Number);
        break;
      case 'due':
        body.due_date = chosen.get('due_date') || null;
        break;
      default:
        body.priority = chosen.get('priority');
    }
    act(path, body, form.querySelector('[type="submit"]'), method);
  });

  if (handoverDialog) setUpHandover(handoverDialog, taskId, act);
  if (reassignDialog) setUpReassign(reassignDialog, act);

  return { taskId, openHandover, openRelease, say };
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
      send(`/api/tasks/${taskId}/handover-draft`, { done: done.value, not_done: notDone.value },
        'PUT').catch(() => {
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
      announce(error.textContent);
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
