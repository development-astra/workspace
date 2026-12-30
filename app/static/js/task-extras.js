/*
  The checklist, the files and the comments on a task (sections 7.4.6 to
  7.4.8, 9 and 11).

  Every rule is the server's, as everywhere else. What is different here is
  that these three lists change often and while somebody is typing, so they
  are drawn from the JSON the API already returns rather than by reloading
  the task. Two things fall out of that:

    - A tick, an upload or a comment redraws only its own list. The box you
      are typing in is never part of what gets replaced.
    - The live poller (section 9) calls exactly the same three functions, so
      a change somebody else made arrives the same way, and again without
      touching what you are writing.

  Nothing here builds HTML from a string. Every value from the server goes
  in through textContent or setAttribute, so a filename or a comment cannot
  become markup (section 12). The one element the browser adds around what
  somebody typed is the anchor `text.js` puts around a web address, built
  as a node like everything else.
*/

import { announce, csrfToken, send } from './task-actions.js';
import { initials, writeText } from './text.js';

const DAY_MONTH = { day: '2-digit', month: 'short', year: 'numeric' };

function stamp(iso) {
  const when = new Date(iso);
  const date = when.toLocaleDateString('en-GB', DAY_MONTH);
  const time = when.toLocaleTimeString('en-GB', { hour: '2-digit', minute: '2-digit' });
  return `${date}, ${time}`;
}

function fileSize(bytes) {
  if (bytes < 1024) return `${bytes} bytes`;
  const kb = bytes / 1024;
  if (kb < 1024) return `${Math.round(kb)} KB`;
  return `${(kb / 1024).toFixed(1)} MB`;
}

function el(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
}

/* The X in a list row. The icons are inline SVG in the server's markup, so
   a row the browser adds copies the one the section keeps in a <template>
   for exactly this. Reaching for "the first icon in the section" instead
   would hand the files list its own paperclip. */
function removeButton(section, label, flag) {
  const button = el('button', 'icon-button icon-button--small');
  button.type = 'button';
  button.setAttribute('aria-label', label);
  button.setAttribute(flag, '');

  const mark = section.querySelector('template[data-remove-icon]');
  if (mark) {
    button.append(mark.content.cloneNode(true));
  } else {
    button.textContent = '\u00d7';
  }
  return button;
}

function trouble(box, text) {
  if (!box) return;
  box.textContent = text || 'That did not work. Try again.';
  box.hidden = false;
  announce(box.textContent);
}

const HIDE_DONE = 'astra-hide-done';

/* A browser that keeps nothing still works; it only forgets. */
function remembered(key) {
  try {
    return window.localStorage.getItem(key) === 'yes';
  } catch {
    return false;
  }
}

function remember(key, on) {
  try {
    window.localStorage.setItem(key, on ? 'yes' : 'no');
  } catch {
    /* Private windows may refuse. */
  }
}

function settle(box) {
  if (box) box.hidden = true;
}

/* ------------------------------------------------------------------ */
/* Checklist (section 7.4.6)                                           */
/* ------------------------------------------------------------------ */

function drawChecklist(section, items, progress) {
  const list = section.querySelector('[data-checklist]');
  const mayTick = section.dataset.mayTick === 'yes';
  const mayManage = section.dataset.mayManage === 'yes';

  list.replaceChildren(
    ...items.map((item) => {
      const row = el('li', `checklist__item${item.done ? ' is-done' : ''}`);
      row.dataset.item = item.id;

      const tick = document.createElement('input');
      tick.type = 'checkbox';
      tick.className = 'checklist__tick';
      tick.id = `item-${item.id}`;
      tick.checked = item.done;
      tick.disabled = !mayTick;

      const label = el('label', 'checklist__text', item.text);
      label.setAttribute('for', tick.id);

      row.append(tick, label);
      if (mayManage) row.append(removeButton(section, `Remove "${item.text}"`, 'data-remove-item'));
      return row;
    }),
  );

  const { done, total } = progress;
  section.querySelector('[data-checklist-progress]').textContent = `${done} of ${total} done`;
  section.querySelector('[data-checklist-empty]').hidden = total > 0;

  const bar = section.querySelector('[data-checklist-bar]');
  section.querySelector('[data-hide-done]').hidden = done === 0;
  bar.hidden = total === 0;
  bar.max = total || 1;
  bar.value = done;
}

function initChecklist(detail, taskId, onChanged) {
  const section = detail.querySelector('[data-checklist-section]');
  if (!section) return null;
  const error = section.querySelector('[data-checklist-error]');

  async function ask(path, body, method) {
    const { ok, payload } = await send(path, body, method);
    if (!ok) {
      trouble(error, payload?.error?.message);
      return false;
    }
    settle(error);
    drawChecklist(section, payload.checklist, payload.progress);
    if (onChanged) onChanged();
    return true;
  }

  /* Kept for the next task too: somebody who hides them means it. */
  const hide = section.querySelector('[data-hide-done]');
  function hideDone(on) {
    section.classList.toggle('is-hiding-done', on);
    hide.textContent = on ? 'Show completed' : 'Hide completed';
  }
  hideDone(remembered(HIDE_DONE));
  hide.addEventListener('click', () => {
    const on = !section.classList.contains('is-hiding-done');
    hideDone(on);
    remember(HIDE_DONE, on);
  });

  section.addEventListener('change', (event) => {
    const tick = event.target.closest('.checklist__tick');
    if (!tick) return;
    const id = tick.closest('[data-item]').dataset.item;
    /* Drawn from the answer, so a refusal puts the box back by itself. */
    ask(`/api/checklist/${id}`, { done: tick.checked }, 'PATCH');
  });

  section.addEventListener('click', (event) => {
    const button = event.target.closest('[data-remove-item]');
    if (!button) return;
    const id = button.closest('[data-item]').dataset.item;
    ask(`/api/checklist/${id}`, {}, 'DELETE');
  });

  const form = section.querySelector('[data-checklist-form]');
  form?.addEventListener('submit', async (event) => {
    event.preventDefault();
    const box = form.querySelector('[name="text"]');
    const text = box.value.trim();
    if (!text) return;
    if (await ask(`/api/tasks/${taskId}/checklist`, { text })) {
      box.value = '';
      box.focus();
    }
  });

  return (payload) => drawChecklist(section, payload.checklist, payload.progress);
}

/* ------------------------------------------------------------------ */
/* Files (sections 7.4.7 and 11)                                       */
/* ------------------------------------------------------------------ */

function drawFiles(section, files, me, admin) {
  const list = section.querySelector('[data-files]');

  list.replaceChildren(
    ...files.map((file) => {
      const row = el('li', 'file');
      row.dataset.file = file.id;

      const link = el('a', 'file__name', file.filename);
      /* The id, never the storage key (section 11). */
      link.href = `/attachments/${file.id}`;

      /* The same paperclip the server draws, kept once in the section. */
      const clip = section.querySelector('template[data-file-icon]');
      if (clip) row.append(clip.content.cloneNode(true));
      row.append(link, el('span', 'file__size text-small text-muted', fileSize(file.size_bytes)));
      if (admin || file.uploaded_by === me) {
        row.append(removeButton(section, `Remove ${file.filename}`, 'data-remove-file'));
      }
      return row;
    }),
  );

  const count = section.querySelector('[data-files-count]');
  count.textContent = String(files.length);
  section.querySelector('[data-files-empty]').hidden = files.length > 0;
}

function initFiles(detail, taskId, me, admin, onChanged) {
  const section = detail.querySelector('[data-files-section]');
  if (!section) return null;
  const error = section.querySelector('[data-files-error]');

  function show(payload) {
    drawFiles(section, payload.attachments, me, admin);
  }

  section.addEventListener('click', async (event) => {
    const button = event.target.closest('[data-remove-file]');
    if (!button) return;
    const id = button.closest('[data-file]').dataset.file;
    const { ok, payload } = await send(`/api/attachments/${id}`, {}, 'DELETE');
    if (!ok) {
      trouble(error, payload?.error?.message);
      return;
    }
    settle(error);
    show(payload);
    if (onChanged) onChanged();
  });

  const form = section.querySelector('[data-files-form]');
  const picker = form?.querySelector('[type="file"]');
  const add = form?.querySelector('[data-add-file]');
  const busy = section.querySelector('[data-files-busy]');
  add?.addEventListener('click', () => picker.click());
  form?.addEventListener('submit', (event) => event.preventDefault());

  /* Choosing the file is the decision, so it goes straight up. */
  picker?.addEventListener('change', async () => {
    if (!picker.files.length) return;

    /* multipart, not JSON: the bytes never pass through a string here. */
    const parcel = new FormData();
    parcel.append('file', picker.files[0]);

    settle(error);
    add.disabled = true;
    busy.hidden = false;
    const response = await fetch(`/api/tasks/${taskId}/attachments`, {
      method: 'POST',
      headers: { 'X-CSRFToken': csrfToken() },
      body: parcel,
    }).catch(() => null);
    add.disabled = false;
    busy.hidden = true;
    /* Emptied either way, so choosing the same file again is a change. */
    picker.value = '';
    if (!response) {
      trouble(error);
      return;
    }

    let payload = null;
    try {
      payload = await response.json();
    } catch {
      payload = null;
    }

    if (!response.ok) {
      /* 413 never reaches the route: Flask refuses the body first, so say
         the size rule rather than nothing at all. */
      trouble(
        error,
        payload?.error?.message ||
          (response.status === 413 ? 'That file is too big.' : null),
      );
      return;
    }
    show(payload);
    section.querySelector('[data-files-fold]').open = true;
    if (onChanged) onChanged();
  });

  return show;
}

/* ------------------------------------------------------------------ */
/* Comments (sections 7.4.8 and 9)                                     */
/* ------------------------------------------------------------------ */

function drawComments(section, comments, me, admin, editing) {
  const list = section.querySelector('[data-comments]');

  list.replaceChildren(
    /* The API answers oldest first; the box to write in is at the top, so
       the newest sits under it. */
    ...[...comments].reverse().map((entry) => {
      const row = el('li', 'comment');
      row.dataset.comment = entry.id;

      const head = el('p', 'comment__head text-small');
      const initial = el(
        'span',
        `avatar avatar--tone-${entry.author.id % 6}`,
        initials(entry.author.name),
      );
      initial.setAttribute('aria-hidden', 'true');
      const when = el('time', 'text-muted', `${stamp(entry.created_at)}`);
      when.dateTime = entry.created_at;
      head.append(initial, el('span', 'comment__who', entry.author.name), when);
      if (entry.edited_at) head.append(el('span', 'text-muted', ' \u00b7 edited'));
      row.append(head);

      const mine = entry.author.id === me;

      if (editing === entry.id && mine) {
        /* The one place a redraw may touch a box being typed in: it is the
           box this person just asked for, and it is seeded from the server
           exactly once. The poller passes no `editing`, so it never gets
           here (section 9). */
        const form = el('form', 'stack comment__edit');
        form.dataset.commentEdit = String(entry.id);
        const area = document.createElement('textarea');
        area.name = 'body';
        area.rows = 3;
        area.maxLength = 4000;
        area.value = entry.body;
        const actions = el('p', 'comment__actions text-small');
        const save = el('button', 'button button--small', 'Save');
        save.type = 'submit';
        const cancel = el('button', 'link-button', 'Cancel');
        cancel.type = 'button';
        cancel.setAttribute('data-cancel-edit', '');
        actions.append(save, cancel);
        form.append(area, actions);
        row.append(form);
        return row;
      }

      row.append(writeText(el('p', 'comment__body'), entry.body));

      if (mine || admin) {
        const actions = el('p', 'comment__actions text-small');
        if (mine) {
          /* Section 3: nobody edits another person's words, admins too. */
          const edit = el('button', 'link-button', 'Edit');
          edit.type = 'button';
          edit.setAttribute('data-edit-comment', '');
          actions.append(edit);
        }
        const remove = el('button', 'link-button', 'Delete');
        remove.type = 'button';
        remove.setAttribute('data-remove-comment', '');
        actions.append(remove);
        row.append(actions);
      }
      return row;
    }),
  );

  section.querySelector('[data-comments-count]').textContent = String(comments.length);
  section.querySelector('[data-comments-empty]').hidden = comments.length > 0;
}

function initComments(detail, taskId, me, admin, onChanged) {
  const section = detail.querySelector('[data-comments-section]');
  if (!section) return null;
  const error = section.querySelector('[data-comments-error]');
  let latest = null;

  function show(payload, editing) {
    latest = payload.comments;
    drawComments(section, latest, me, admin, editing);
  }

  async function ask(path, body, method, editing) {
    const { ok, payload } = await send(path, body, method);
    if (!ok) {
      trouble(error, payload?.error?.message);
      return false;
    }
    settle(error);
    show(payload, editing);
    if (onChanged) onChanged();
    return true;
  }

  section.addEventListener('click', async (event) => {
    const row = event.target.closest('[data-comment]');
    if (!row) return;
    const id = Number(row.dataset.comment);

    if (event.target.closest('[data-remove-comment]')) {
      await ask(`/api/comments/${id}`, {}, 'DELETE');
      return;
    }
    if (event.target.closest('button[data-edit-comment]')) {
      /* Redraw this one row as a box and put the cursor in it. The first
         comments came as HTML, so the words are asked for the first time. */
      if (!latest) {
        const response = await fetch(`/api/tasks/${taskId}/comments`);
        if (!response.ok) {
          trouble(error);
          return;
        }
        latest = (await response.json()).comments;
      }
      drawComments(section, latest, me, admin, id);
      section.querySelector(`[data-comment-edit="${id}"] textarea`)?.focus();
      return;
    }
    if (event.target.closest('[data-cancel-edit]')) {
      if (latest) drawComments(section, latest, me, admin, null);
    }
  });

  section.addEventListener('submit', async (event) => {
    const form = event.target.closest('[data-comment-edit]');
    if (!form) return;
    event.preventDefault();
    const id = form.dataset.commentEdit;
    const body = form.querySelector('textarea').value;
    await ask(`/api/comments/${id}`, { body }, 'PATCH', null);
  });

  const composer = section.querySelector('[data-comment-form]');
  composer?.classList.add('is-folded');
  composer?.addEventListener('focusin', () => composer.classList.add('is-open'));
  composer?.addEventListener('submit', async (event) => {
    event.preventDefault();
    const box = composer.querySelector('[name="body"]');
    const body = box.value.trim();
    if (!body) return;
    const button = composer.querySelector('[type="submit"]');
    button.disabled = true;
    const sent = await ask(`/api/tasks/${taskId}/comments`, { body }, 'POST');
    button.disabled = false;
    if (sent) {
      box.value = '';
      box.focus();
    }
  });

  /* The poller never passes `editing`, so a half-written edit survives a
     redraw only because nobody else's change can start one. */
  return (payload) => show(payload, null);
}

/*
  Wire all three onto one rendered task.

  Returns a `reload()` that fetches the three lists again and redraws them.
  The live poller calls it when the server says this task changed; it never
  touches the composer, the edit box or the new-item field.
*/
export function initTaskExtras(detail, { onChanged } = {}) {
  const taskId = detail.dataset.task;
  const comments = detail.querySelector('[data-comments-section]');
  const me = Number(comments?.dataset.me || 0);
  const admin = comments?.dataset.admin === 'yes';

  const redrawChecklist = initChecklist(detail, taskId, onChanged);
  const redrawFiles = initFiles(detail, taskId, me, admin, onChanged);
  const redrawComments = initComments(detail, taskId, me, admin, onChanged);

  const fetchJson = (path) => fetch(path).then((r) => (r.ok ? r.json() : null));

  async function reload() {
    const [checklist, files, talk] = await Promise.all([
      redrawChecklist ? fetchJson(`/api/tasks/${taskId}/checklist`) : null,
      redrawFiles ? fetchJson(`/api/tasks/${taskId}/attachments`) : null,
      redrawComments ? fetchJson(`/api/tasks/${taskId}/comments`) : null,
    ]);
    if (checklist) redrawChecklist(checklist);
    if (files) redrawFiles(files);
    if (talk) redrawComments(talk);
  }

  return { reload };
}
