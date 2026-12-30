/*
  The board: the task panel and dragging (specification sections 7.3, 7.4
  and 8.6).

  Two rules shape this file.

  First, a drag is a shortcut for an action, never a fourth way of moving a
  task. The card is always put straight back where it came from, and then
  the matching action from section 4.2 is asked of the API. If the API says
  yes the board is redrawn from the server, which is the only thing that
  knows where a task really is; if it says no, the card is already home and
  the person reads why.

  Second, everything a drag can do is also a button in the panel, so the
  whole board works with a keyboard and on a phone (section 7.3).
*/

import { hasUnsentText, watchUpdates } from './live.js';
import { initTaskExtras } from './task-extras.js';
import Sortable from './vendor/sortable.esm.js';
import { announce, initTaskActions, send } from './task-actions.js';

const board = document.querySelector('[data-board]');
if (board) initBoard(board);

/* Why a particular drag was refused. Short, and about the rule, not the
   code (section 7.3: "card returns with a short reason"). */
/* What the panel shows for the moment it takes to arrive (section 7.8).
   The widths are classes, not inline styles: section 12's policy refuses
   those, so a style attribute here would simply not apply. */
const LOADING = `
  <div class="panel__body stack" data-loading>
    <p class="visually-hidden">Loading this task</p>
    <p class="loading-line loading-line--short"></p>
    <p class="loading-line"></p>
    <p class="loading-line loading-line--medium"></p>
  </div>`;

const REFUSALS = {
  'todo:done': 'Start a task before you complete it.',
  'todo:waiting': 'There is nothing to hand over until somebody starts it.',
  'waiting:todo': 'A task does not go back to To do.',
  'waiting:done': 'Start a task before you complete it.',
  'done:todo': 'Only an admin can reopen a finished task, from the task itself.',
  'done:in_progress': 'Only an admin can reopen a finished task, from the task itself.',
  'done:waiting': 'Only an admin can reopen a finished task, from the task itself.',
  'in_progress:todo': 'A task that is under way does not go back to To do.',
  reorder: 'Only an admin can change the order of a column.',
  sorted: 'The board is sorted, so dragging cannot set the order. Switch to Board order first.',
  fallback: 'That move is not allowed. Open the task to see what you can do.',
};

function initBoard(board) {
  const boardUrl = board.dataset.boardUrl;
  const isAdmin = board.dataset.admin === 'yes';
  /* Section 7.1's sort control. A column shown in due-date order is not in
     the order anybody set by hand, so dragging within it would write a
     position nobody could see the effect of. */
  const inBoardOrder = board.dataset.sort === 'board';
  const panel = document.querySelector('[data-task-panel]');
  const panelContent = document.querySelector('[data-panel-content]');
  const confirmDialog = document.querySelector('[data-board-confirm]');
  const message = document.querySelector('[data-board-message]');

  let panelActions = null;
  let panelExtras = null;
  let openTaskId = null;
  let pushedForPanel = false;

  function say(text) {
    if (!message) return;
    message.textContent = text;
    message.hidden = false;
    announce(text);
  }

  function clearMessage() {
    if (message) message.hidden = true;
  }

  /* ------------------------------------------------------------------ */
  /* The panel (section 7.4)                                            */
  /* ------------------------------------------------------------------ */

  async function loadPanel(taskId) {
    panelContent.setAttribute('aria-busy', 'true');

    const response = await fetch(`/tasks/${taskId}/panel`, {
      headers: { 'X-Requested-With': 'fetch' },
    }).catch(() => null);

    panelContent.removeAttribute('aria-busy');

    if (!response) {
      /* Nothing arrived, so nothing is known. Section 7.8: say so, and
         leave the board exactly as it was. */
      say('That did not load. Check your connection and try again.');
      return null;
    }
    if (!response.ok) {
      /* A task that is no longer visible, or gone: the full page says so
         properly, so hand over to it rather than inventing a message. */
      window.location.href = `/tasks/${taskId}`;
      return null;
    }
    panelContent.innerHTML = await response.text();
    panelContent.querySelector('[data-panel-close]')?.addEventListener('click', closePanel);

    const detail = panelContent.querySelector('[data-task]');
    if (detail) {
      panelActions = initTaskActions(detail, { onChanged: () => refresh(taskId) });
      /* A ticked item or a new comment changes the card's little numbers,
         so the board is redrawn too - but only the board. */
      panelExtras = initTaskExtras(detail, { onChanged: () => refreshCards() });
    } else {
      panelActions = null;
      panelExtras = null;
    }
    openTaskId = taskId;
    return panelActions;
  }

  async function openPanel(taskId, { push = true } = {}) {
    /* Section 7.8's loading state. The panel opens on the click and says
       it is working, rather than leaving somebody looking at an unchanged
       board wondering whether they hit the card. */
    const opening = !panel.open;
    if (opening) {
      panelContent.innerHTML = LOADING;
      panel.showModal();
    }

    const actions = await loadPanel(taskId);

    if (!actions && panelContent.querySelector('[data-loading]')) {
      /* It never arrived, so there is nothing to show. Close again and
         leave the person where they were, with the reason on screen. */
      panelContent.innerHTML = '';
      closePanel();
      return null;
    }

    if (push) {
      /* Section 7.4: the URL changes, so the open task can be shared. */
      window.history.pushState({ taskId }, '', `/tasks/${taskId}`);
      pushedForPanel = true;
    }
    panelContent.querySelector('[data-panel-close]')?.focus();
    return actions;
  }

  function closePanel() {
    if (panel.open) panel.close();
  }

  /* Pressing the dimmed board closes the window too. Both ends of the press
     must be out there, so selecting text and letting go outside does not;
     and it never throws away a comment somebody has started. */
  let pressedOutside = false;
  panel?.addEventListener('pointerdown', (event) => {
    pressedOutside = event.target === panel;
  });
  panel?.addEventListener('click', (event) => {
    if (event.target === panel && pressedOutside && !hasUnsentText(panelContent)) closePanel();
  });

  /* Escape and the close button land here. Going back restores the board's
     URL, and the browser hands focus to the card that opened the panel. */
  panel?.addEventListener('close', () => {
    panelActions = null;
    panelExtras = null;
    openTaskId = null;
    panelContent.innerHTML = '';
    if (pushedForPanel) {
      pushedForPanel = false;
      window.history.back();
    }
  });

  window.addEventListener('popstate', (event) => {
    const taskId = event.state?.taskId;
    if (taskId) {
      openPanel(taskId, { push: false });
    } else {
      pushedForPanel = false;
      closePanel();
    }
  });

  /* A card's title is a real link to the full page, so it works without
     any of this; the panel only takes over the plain left click. */
  board.addEventListener('click', (event) => {
    const link = event.target.closest('[data-open-task]');
    if (!link) return;
    if (event.metaKey || event.ctrlKey || event.shiftKey || event.button !== 0) return;
    event.preventDefault();
    clearMessage();
    openPanel(link.dataset.openTask);
  });

  /* If the page was opened straight at /tasks/<id> the browser is already
     on the full page, so there is nothing to restore here. */

  /* ------------------------------------------------------------------ */
  /* Redrawing                                                           */
  /* ------------------------------------------------------------------ */

  /* The cards only. Nothing on a card is typed into, so this is always
     safe to do, even while the panel is being written in. */
  async function refreshCards() {
    board.setAttribute('aria-busy', 'true');
    const response = await fetch(boardUrl, {
      headers: { 'X-Requested-With': 'fetch' },
    }).catch(() => null);
    board.removeAttribute('aria-busy');
    if (!response || !response.ok) return;
    const html = await response.text();
    const fresh = new DOMParser().parseFromString(html, 'text/html');
    const next = fresh.querySelector('[data-board]');
    if (next) {
      board.innerHTML = next.innerHTML;
      startDragging();
    }
  }

  async function refresh(taskId) {
    await refreshCards();
    if (taskId && panel.open) await loadPanel(taskId);
  }

  /* ------------------------------------------------------------------ */
  /* Dragging (section 7.3)                                              */
  /* ------------------------------------------------------------------ */

  function confirmComplete() {
    if (!confirmDialog) return Promise.resolve(true);
    return new Promise((resolve) => {
      const finish = () => {
        confirmDialog.removeEventListener('close', finish);
        resolve(confirmDialog.returnValue === 'yes');
      };
      confirmDialog.returnValue = '';
      confirmDialog.addEventListener('close', finish);
      confirmDialog.showModal();
    });
  }

  async function ask(taskId, path, body) {
    const { ok, payload } = await send(`/api/tasks/${taskId}${path}`, body || {});
    if (ok) {
      await refresh(panel.open ? taskId : null);
      return true;
    }
    say(payload?.error?.message || 'That did not work. Try again.');
    return false;
  }

  /* The card goes home before anything is asked of the server, so the
     board never shows a move that has not happened. Where it came from is
     remembered when the drag starts, because by the time it ends the
     indexes around it have all shifted. */
  function remember(event) {
    event.item.astraCameBefore = event.item.nextElementSibling;
  }

  function putBack(event) {
    const at = event.item.astraCameBefore;
    event.from.insertBefore(event.item, at && at.parentNode === event.from ? at : null);
  }

  /* The card above this one where it was dropped, skipping the empty-state
     line, and for a reorder skipping anything in a different status:
     move_task orders within one status (section 7.3). */
  function cardAbove(item, status) {
    let above = item.previousElementSibling;
    while (above && (!above.dataset.taskId || (status && above.dataset.status !== status))) {
      above = above.previousElementSibling;
    }
    return above;
  }

  async function dropped(event) {
    const card = event.item;
    const status = card.dataset.status;
    const landedAfter = cardAbove(card, status);

    putBack(event);
    clearMessage();

    const taskId = card.dataset.taskId;
    const from = event.from.dataset.column;
    const to = event.to.dataset.column;

    if (from === to) {
      if (!isAdmin) {
        say(REFUSALS.reorder);
        return;
      }
      if (!inBoardOrder) {
        say(REFUSALS.sorted);
        return;
      }
      await ask(taskId, '/move', {
        after_id: landedAfter ? Number(landedAfter.dataset.taskId) : null,
      });
      return;
    }

    if (to === 'in_progress' && (from === 'todo' || from === 'waiting')) {
      await ask(taskId, '/start');
      return;
    }

    if (from === 'in_progress' && to === 'waiting') {
      /* The note cannot be skipped, so this opens the dialog that asks for
         it. Cancel leaves the card where it already is: at home. */
      const actions = await openPanel(taskId);
      if (!actions) return;
      /* The worker is asked for the note; an admin who is not the worker
         gets Release, which is the same move for them (section 4.2). */
      if (!actions.openHandover()) actions.openRelease();
      return;
    }

    if (from === 'in_progress' && to === 'done') {
      if (await confirmComplete()) await ask(taskId, '/complete');
      return;
    }

    say(REFUSALS[`${from}:${to}`] || REFUSALS.fallback);
  }

  let sortables = [];

  function startDragging() {
    sortables.forEach((sortable) => sortable.destroy());
    sortables = [];
    board.querySelectorAll('[data-column]').forEach((column) => {
      sortables.push(Sortable.create(column, {
        group: 'astra-board',
        animation: 120,
        draggable: '.task-card',
        /* Section 7.3: a locked card cannot be dragged. */
        filter: '.is-locked',
        handle: '[data-drag-handle]',
        /* The place the card would land is an empty dashed slot, and the
           card itself follows the pointer. The browser's own drag image is
           a faint screenshot that cannot be styled, so it is not used. */
        ghostClass: 'task-card--ghost',
        forceFallback: true,
        fallbackOnBody: true,
        fallbackClass: 'task-card--dragging',
        onStart: remember,
        onEnd: dropped,
      }));
    });
  }

  startDragging();

  /* ------------------------------------------------------------------ */
  /* Live updates (section 9)                                            */
  /* ------------------------------------------------------------------ */

  watchUpdates({
    board: board.dataset.boardId,
    owners: [
      /* The cards. Always safe, so it never asks to be tried again. */
      { redraw: () => { refreshCards(); } },

      /* The open panel. If anything in it is being written - a comment, a
         handover note, a checklist line - it is left exactly as it is and
         asked again on the next tick (section 9). */
      {
        wants: (ids) => Boolean(openTaskId) && ids.includes(String(openTaskId)),
        redraw: () => {
          if (hasUnsentText(panelContent)) return false;
          loadPanel(openTaskId);
          return true;
        },
      },
    ],
  });
}
