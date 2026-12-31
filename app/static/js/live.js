/*
  Live updates (specification section 9).

    The browser calls /api/updates every 10 seconds while the tab is
    visible and immediately when it becomes visible again. No WebSockets
    in version 1.

    A live update must never replace text the person is typing.

The second rule is the harder one, and it is why this file hands out a
an owner list rather than redrawing anything itself. A page registers what it
owns; when the server says something changed, each owner is asked to
redraw, and any owner that is holding unsent text says "not yet" and is
asked again on the next tick. Nothing is ever thrown away to make a
redraw happen on time: ten seconds late is fine, a lost handover note is
not.

The cursor is whatever `/api/updates` last handed back. It is opaque on
purpose: the server reads it from the database's clock, so a browser with
a wrong clock still gets the right answer.
*/

import { reachable, unreachable } from './offline.js';

const EVERY = 10000;

/*
  True when something inside `root` holds text that has not been sent.

  `defaultValue` is what the server put there, so this catches both a box
  somebody has started filling in and a draft that came back from the
  server and has since been changed. A box left exactly as the server drew
  it is not "being typed in", so a quiet page still updates on time.
*/
export function hasUnsentText(root) {
  if (!root) return false;
  const boxes = root.querySelectorAll('textarea, input[type="text"], input:not([type])');
  for (const box of boxes) {
    if (box.value !== box.defaultValue) return true;
  }
  /* A choice being made is not saved yet either. */
  if (root.querySelector('.fact__menu[open]')) return true;
  const here = document.activeElement;
  return Boolean(
    here &&
      root.contains(here) &&
      (here.tagName === 'TEXTAREA' || (here.tagName === 'INPUT' && here.type !== 'checkbox')),
  );
}

export function setUnread(count) {
  document.querySelectorAll('[data-unread]').forEach((badge) => {
    badge.textContent = String(count);
    badge.hidden = count === 0;
  });
}

let watcher = null;

/*
  Start polling, or add to the poll that is already running.

  There is one poller per page, however many parts of the page care: the
  frame starts it for the unread badge, and a board or a task page adds
  what it owns. The first request is left until the end of this tick so
  that every module on the page has had its turn to register first.

  owners - each is { redraw(ids), wants(ids) }:
             wants(ids)  - true when this owner cares about these task ids.
             redraw(ids) - redraw; return false to be asked again next tick.
  board  - a board id, when the page is one board, so the server can leave
           out everything else.

  Returns { stop, poll } so a test or a page can drive it by hand.
*/
export function watchUpdates({ owners = [], board = null } = {}) {
  if (watcher) {
    watcher.owners.push(...owners);
    if (board && !watcher.board) watcher.board = board;
    return watcher;
  }
  watcher = start({ owners, board });
  return watcher;
}

function start({ owners, board }) {
  let cursor = null;
  let timer = null;
  let running = false;
  /* Tasks the server has told us about that nobody has redrawn yet. */
  let owed = new Set();

  async function ask() {
    const query = new URLSearchParams();
    if (cursor) query.set('since', cursor);
    if (handle.board) query.set('board', String(handle.board));

    const response = await fetch(`/api/updates?${query}`, {
      headers: { 'X-Requested-With': 'fetch' },
    });
    if (!response.ok) return;

    const body = await response.json();
    cursor = body.cursor;
    setUnread(body.unread);
    body.tasks.forEach((task) => owed.add(String(task.id)));
  }

  function settle() {
    if (!owed.size) return;
    const ids = [...owed];
    const stillOwed = new Set();

    handle.owners.forEach((owner) => {
      const mine = owner.wants ? ids.filter((id) => owner.wants([id])) : ids;
      if (!mine.length) return;
      if (owner.redraw(mine) === false) {
        /* Somebody is typing in there. Keep the ids and try again in ten
           seconds; the text stays exactly where it is. */
        mine.forEach((id) => stillOwed.add(id));
      }
    });

    owed = stillOwed;
  }

  async function poll() {
    if (running) return;
    running = true;
    try {
      await ask();
      reachable();
      settle();
    } catch {
      /* The request did not arrive. The cursor has not moved, so the next
         tick asks for exactly the same thing; meanwhile section 7.8's
         offline state says that nothing can be saved. */
      unreachable();
    } finally {
      running = false;
    }
  }

  function tick() {
    if (timer) return;
    timer = window.setInterval(poll, EVERY);
  }

  function stop() {
    window.clearInterval(timer);
    timer = null;
  }

  document.addEventListener('visibilitychange', () => {
    if (document.hidden) {
      stop();
    } else {
      /* Section 9: immediately when it becomes visible again. */
      poll();
      tick();
    }
  });

  const handle = { owners, board, stop, poll };

  /* End of this tick, so every module on the page has registered. The
     first call carries no cursor, so it only collects one. */
  window.setTimeout(() => {
    poll().then(() => {
      if (!document.hidden) tick();
    });
  }, 0);

  return handle;
}
