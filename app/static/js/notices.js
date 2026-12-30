/* The notifications screen (docs/BOARD_DESIGN.md).
 *
 * Every button here is a form that works without this. What this adds is
 * staying in place: one row is marked read without the page starting again
 * from the top, and opening a task marks the line that led to it.
 */

import { setUnread } from './live.js';
import { csrfToken } from './task-actions.js';

async function markRead(id) {
  /* keepalive, because opening the task leaves this page behind. */
  const response = await fetch('/api/notifications/read', {
    method: 'POST',
    keepalive: true,
    headers: { 'Content-Type': 'application/json', 'X-CSRFToken': csrfToken() },
    body: JSON.stringify({ ids: [Number(id)] }),
  });
  if (!response.ok) throw new Error('Not marked as read.');
  return (await response.json()).unread;
}

function settle(row, unread) {
  /* The button is about to go, so the keyboard moves on to the next one. */
  const buttons = [...document.querySelectorAll('.notice-row__read')];
  const here = buttons.indexOf(row.querySelector('.notice-row__read'));
  const next = buttons[here + 1] || buttons[here - 1];
  row.classList.remove('is-unread');
  row.querySelector('[data-new]')?.remove();
  row.querySelector('[data-read-one]')?.remove();
  setUnread(unread);
  if (!unread) document.querySelector('[data-read-all]')?.remove();
  (next || document.querySelector('.notice-tabs a[aria-current]')).focus({ preventScroll: true });
}

export function initNotices() {
  document.querySelectorAll('[data-read-one]').forEach((form) => {
    form.addEventListener('submit', async (event) => {
      event.preventDefault();
      const row = form.closest('[data-notice]');
      try {
        settle(row, await markRead(row.dataset.notice));
      } catch {
        /* Let the form go the ordinary way, which says what went wrong. */
        form.submit();
      }
    });
  });

  const opened = (event) => {
    const link = event.target.closest('.notice-row.is-unread .notice-row__task a');
    /* A middle click arrives as auxclick; a right click opens nothing. */
    if (!link || event.button > 1) return;
    markRead(link.closest('[data-notice]').dataset.notice).catch(() => {});
  };
  document.addEventListener('click', opened);
  document.addEventListener('auxclick', opened);
}
