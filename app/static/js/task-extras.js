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
import { ago, initials, writeText } from './text.js';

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

/* An icon the server drew once, in the section's own <template>. */
function iconFrom(section, name) {
  return section.querySelector(`template[data-${name}-icon]`)?.content.cloneNode(true) || '';
}

function flatButton(className, flag, value = '') {
  const button = el('button', className);
  button.type = 'button';
  button.setAttribute(flag, value);
  return button;
}

/* The dots at the end of a row, and what is behind them. */
function rowMenu(section, label, buttons, className = '') {
  const menu = el('details', `menu row-menu ${className}`.trim());
  const summary = el('summary', 'icon-button icon-button--small');
  summary.setAttribute('aria-label', label);
  summary.append(iconFrom(section, 'more'));
  const choices = el('ul', 'menu__list');
  buttons.forEach((button) => {
    const item = el('li');
    item.append(button);
    choices.append(item);
  });
  const panel = el('div', 'menu__panel card');
  panel.append(choices);
  menu.append(summary, panel);
  return menu;
}

/* The same count again on the part's own tab. */
function tally(section, part, count) {
  const mark = section.closest('[data-task]').querySelector(`[data-${part}-tally]`);
  mark.textContent = count.textContent;
  mark.hidden = count.hidden;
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
  const count = section.querySelector('[data-checklist-progress]');
  count.textContent = `${done} of ${total} done`;
  count.hidden = total === 0;
  section.querySelector('[data-checklist-empty]').hidden = total > 0 || mayManage;
  section.querySelector('[data-hide-done]').hidden = done === 0;
  tally(section, 'checklist', count);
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

      const link = el('a', 'file__link');
      /* The id, never the storage key (section 11). */
      link.href = `/attachments/${file.id}`;
      link.append(
        iconFrom(section, 'file'),
        el('span', 'file__name', file.filename),
        ' ',
        el('span', 'file__size text-small text-muted', fileSize(file.size_bytes)),
        iconFrom(section, 'download'),
      );
      row.append(link);
      if (admin || file.uploaded_by === me) {
        const remove = flatButton('is-danger', 'data-remove-file');
        remove.textContent = 'Remove';
        remove.setAttribute('aria-label', `Remove ${file.filename}`);
        row.append(rowMenu(section, `More for ${file.filename}`, [remove]));
      }
      return row;
    }),
  );

  const count = section.querySelector('[data-files-count]');
  count.textContent = String(files.length);
  count.hidden = files.length === 0;
  tally(section, 'files', count);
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
    if (onChanged) onChanged();
  });

  return show;
}

/* ------------------------------------------------------------------ */
/* Comments (sections 7.4.8 and 9)                                     */
/* ------------------------------------------------------------------ */

/* The box this person asked for to change their own words. It is seeded once,
   and the poller never asks for one (section 9). */
function editBox(entry) {
  const form = el('form', 'stack comment__edit');
  form.dataset.commentEdit = String(entry.id);
  const area = document.createElement('textarea');
  area.name = 'body';
  area.rows = 3;
  area.maxLength = 4000;
  area.value = entry.body;
  area.setAttribute('aria-label', 'Your words');
  const actions = el('p', 'comment__actions');
  const save = el('button', 'button button--small', 'Save');
  save.type = 'submit';
  const cancel = flatButton('comment__act', 'data-cancel-edit');
  cancel.textContent = 'Cancel';
  actions.append(save, cancel);
  form.append(area, actions);
  return form;
}

/* The same comment `_comment.html` draws, from the API's JSON. */
function drawComment(section, entry, replies, who) {
  const row = el('li', 'comment');
  row.dataset.comment = entry.id;

  if (entry.deleted) {
    row.append(el('p', 'comment__gone', 'This comment was deleted.'));
  } else {
    const mine = entry.author.id === who.me;
    const initial = el(
      'span',
      `avatar avatar--tone-${entry.author.id % 6}`,
      initials(entry.author.name),
    );
    initial.setAttribute('aria-hidden', 'true');

    const main = el('div', 'comment__main');
    const head = el('p', 'comment__head');
    const when = el('time', '', ago(entry.created_at));
    when.dateTime = entry.created_at;
    when.title = stamp(entry.created_at);
    head.append(el('span', 'comment__who', entry.author.name), ' ', when);
    if (entry.edited_at) head.append(' ', el('span', '', 'edited'));
    main.append(head);
    row.append(initial, main);

    if (mine && who.editing === entry.id) {
      main.append(editBox(entry));
    } else {
      const body = writeText(el('p', 'comment__body'), entry.body);
      if (entry.to) body.prepend(el('span', 'comment__to', entry.to), ' ');

      const actions = el('p', 'comment__actions');
      if (who.mayComment) {
        const like = flatButton('comment__act', 'data-like');
        like.setAttribute('aria-pressed', String(entry.liked));
        like.append(iconFrom(section, 'like'), el('span', '', 'Like'));
        const reply = flatButton('comment__act', 'data-reply', entry.author.name);
        reply.append(iconFrom(section, 'reply'), el('span', '', 'Reply'));
        actions.append(like, reply);
      }
      if (entry.liked_by.length) {
        const names = entry.liked_by.join(', ');
        const likes = el('span', 'comment__likes');
        likes.title = names;
        likes.append(
          iconFrom(section, 'likes'),
          String(entry.liked_by.length),
          el('span', 'visually-hidden', ` liked this: ${names}`),
        );
        actions.append(likes);
      }
      main.append(body, actions);

      if (mine || who.admin) {
        const choice = (text, flag, className = '') => {
          const button = flatButton(className, flag);
          button.textContent = text;
          return button;
        };
        /* Section 3: nobody edits another person's words, admins too. */
        const choices = mine ? [choice('Edit', 'data-edit-comment')] : [];
        choices.push(choice('Delete', 'data-remove-comment', 'is-danger'));
        row.append(rowMenu(section, 'More', choices, 'comment__menu'));
      }
    }
  }

  if (replies.length) {
    const thread = el('ol', 'comments comments--replies');
    thread.append(...replies.map((reply) => drawComment(section, reply, [], who)));
    row.append(thread);
  }
  return row;
}

function drawComments(section, comments, who) {
  /* The API answers oldest first. The newest thread goes on top, under the
     box to write in, and each thread reads downwards. */
  const roots = comments.filter((entry) => entry.root_id === entry.id).reverse();
  section.querySelector('[data-comments]').replaceChildren(
    ...roots.map((root) =>
      drawComment(
        section,
        root,
        comments.filter((entry) => entry.root_id === root.id && entry.id !== root.id),
        who,
      ),
    ),
  );

  const total = comments.filter((entry) => !entry.deleted).length;
  const count = section.querySelector('[data-comments-count]');
  count.textContent = String(total);
  count.hidden = total === 0;
  section.querySelector('[data-comments-empty]').hidden = comments.length > 0;
}

function initComments(detail, taskId, me, admin, onChanged) {
  const section = detail.querySelector('[data-comments-section]');
  if (!section) return null;
  const error = section.querySelector('[data-comments-error]');
  const composer = section.querySelector('[data-comment-form]');
  const mayComment = section.dataset.mayComment === 'yes';
  let latest = null;
  /* The one reply being written. The element itself is kept, so a redraw
     moves it and never empties it. */
  let reply = null;

  function draw(editing = null) {
    drawComments(section, latest, { me, admin, mayComment, editing });
    placeReply();
  }

  function show(payload, editing) {
    latest = payload.comments;
    draw(editing);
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

  function placeReply() {
    if (!reply) return;
    const answered = section.querySelector(`[data-comment="${reply.to}"]`);
    const thread = answered?.closest('[data-comments] > .comment');
    if (thread) thread.append(reply.form);
    else reply = null;
  }

  /* The same box as the one at the top, under the thread it answers. */
  function openReply(id, name) {
    const written = reply?.form.querySelector('textarea').value || '';
    reply?.form.remove();
    const form = composer.cloneNode(true);
    form.removeAttribute('data-comment-form');
    form.setAttribute('data-reply-form', '');
    const box = form.querySelector('textarea');
    box.id = `reply-${id}`;
    box.value = written;
    box.placeholder = `Reply to ${name}`;
    const label = form.querySelector('label');
    label.htmlFor = box.id;
    label.textContent = box.placeholder;
    const button = form.querySelector('[type="submit"]');
    button.disabled = false;
    button.setAttribute('aria-label', 'Send reply');
    button.title = 'Send reply';
    reply = { to: id, form };
    placeReply();
    box.focus();
  }

  section.addEventListener('click', async (event) => {
    const row = event.target.closest('[data-comment]');
    if (!row) return;
    const id = Number(row.dataset.comment);

    const like = event.target.closest('[data-like]');
    if (like) {
      const on = like.getAttribute('aria-pressed') !== 'true';
      if (await ask(`/api/comments/${id}/like`, {}, on ? 'PUT' : 'DELETE')) {
        section.querySelector(`[data-comment="${id}"] [data-like]`)?.focus();
      }
      return;
    }
    const answer = event.target.closest('[data-reply]');
    if (answer) {
      openReply(id, answer.dataset.reply);
      return;
    }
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
      draw(id);
      section.querySelector(`[data-comment-edit="${id}"] textarea`)?.focus();
      return;
    }
    if (event.target.closest('[data-cancel-edit]') && latest) draw();
  });

  /* Enter sends and Shift+Enter is a new line, as in any chat. A touch
     keyboard has no Shift+Enter, so there Enter stays a new line. */
  section.addEventListener('keydown', (event) => {
    if (event.key !== 'Enter' || event.shiftKey || event.isComposing) return;
    if (event.target.tagName !== 'TEXTAREA') return;
    if (window.matchMedia('(pointer: coarse)').matches) return;
    event.preventDefault();
    const button = event.target.form.querySelector('[type="submit"]');
    if (!button.disabled) event.target.form.requestSubmit(button);
  });

  section.addEventListener('submit', async (event) => {
    event.preventDefault();
    const form = event.target;
    const box = form.querySelector('textarea');
    const body = box.value.trim();
    if (!body) return;

    if (form.dataset.commentEdit) {
      await ask(`/api/comments/${form.dataset.commentEdit}`, { body }, 'PATCH');
      return;
    }

    const answering = form === reply?.form ? reply : null;
    const button = form.querySelector('[type="submit"]');
    button.disabled = true;
    const sent = await ask(`/api/tasks/${taskId}/comments`, {
      body,
      ...(answering && { parent_id: answering.to }),
    });
    button.disabled = false;
    if (!sent) return;
    if (answering) {
      form.remove();
      reply = null;
      section.querySelector(`[data-comment="${answering.to}"] [data-reply]`)?.focus();
      return;
    }
    box.value = '';
    box.focus();
  });

  /* The poller never passes `editing`, so a half-written edit survives a
     redraw only because nobody else's change can start one. */
  return (payload) => show(payload);
}

/* ------------------------------------------------------------------ */
/* The tabs, the link and the tip                                      */
/* ------------------------------------------------------------------ */

/* Which tab each task was left on, so a redraw does not go back to the
   first one. For this visit only. */
const lastTab = new Map();

function initTabs(detail, taskId) {
  detail.querySelectorAll('[data-tabs]').forEach((list) => {
    const tabs = [...list.querySelectorAll('[data-tab]')];
    const key = `${taskId}:${list.dataset.tabs}`;

    function choose(tab) {
      tabs.forEach((each) => {
        each.setAttribute('aria-selected', String(each === tab));
        each.tabIndex = each === tab ? 0 : -1;
      });
      lastTab.set(key, tab.dataset.tab);
      if (list.dataset.tabs === 'parts') {
        const parts = detail.querySelector('[data-parts]');
        parts.dataset.showing = tab.dataset.tab;
        parts.setAttribute('aria-labelledby', tab.id);
        return;
      }
      detail.querySelectorAll('[data-pane]').forEach((pane) => {
        pane.hidden = pane.dataset.pane !== tab.dataset.tab;
      });
    }

    list.addEventListener('click', (event) => {
      const tab = event.target.closest('[data-tab]');
      if (tab) choose(tab);
    });
    list.addEventListener('keydown', (event) => {
      const at = tabs.indexOf(event.target);
      const to = { ArrowRight: at + 1, ArrowLeft: at - 1, Home: 0, End: tabs.length - 1 }[event.key];
      if (at < 0 || to === undefined) return;
      event.preventDefault();
      const tab = tabs[(to + tabs.length) % tabs.length];
      choose(tab);
      tab.focus();
    });

    const before = tabs.find((tab) => tab.dataset.tab === lastTab.get(key));
    if (before) choose(before);
  });
}

function initCopyLink(detail) {
  const button = detail.querySelector('[data-copy-link]');
  button?.addEventListener('click', async () => {
    try {
      await navigator.clipboard.writeText(new URL(button.dataset.copyLink, window.location).href);
    } catch {
      trouble(
        detail.querySelector('[data-task-message]'),
        'The browser did not allow copying. Copy the address at the top instead.',
      );
      return;
    }
    announce('Link copied to the clipboard.');
    const done = (yes) => {
      button.querySelector('[data-copy-icon]').hidden = yes;
      button.querySelector('[data-copied-icon]').hidden = !yes;
      button.title = yes ? 'Copied' : 'Copy link';
    };
    done(true);
    window.setTimeout(() => done(false), 2500);
  });
}

function initHint(detail) {
  const hint = detail.querySelector('[data-hint]');
  if (!hint) return;
  const key = `astra-hint-${hint.dataset.hint}`;
  hint.hidden = remembered(key);
  hint.querySelector('[data-hint-close]').addEventListener('click', () => {
    hint.hidden = true;
    remember(key, true);
  });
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

  initTabs(detail, taskId);
  initCopyLink(detail);
  initHint(detail);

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
