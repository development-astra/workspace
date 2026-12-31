/*
  The offline state (specification section 7.8).

    Offline: "You're offline. Changes can't be saved right now." Disable
    actions, and keep any typed text.

The last clause is the whole design. Nothing here empties a box, replaces
a form or reloads a page: it adds a banner, turns off the controls that
would send something, and turns them back on when the connection returns.
Whatever somebody had written is still there, and sending it is the next
thing they can do.

Buttons that only open or close something on the page keep working: being
offline is no reason to be unable to close a dialog.
*/

const SENTENCE = "You're offline. Changes can't be saved right now.";

/* Everything that would ask the server for something. A button that only
   moves the page around carries data-offline-safe and is left alone. */
const SENDERS = [
  'button[type="submit"]',
  'button[data-action]',
  'input[type="submit"]',
  '[data-remove-item]',
  '[data-remove-file]',
  '[data-add-file]',
  '[data-remove-comment]',
  '[data-edit-comment]',
  '[data-like]',
].join(', ');

function senders() {
  return [...document.querySelectorAll(SENDERS)].filter(
    (control) => !control.closest('[data-offline-safe]'),
  );
}

export function initOffline({ banner } = {}) {
  const bar = banner || document.querySelector('[data-offline]');
  if (!bar) return null;

  /* Which controls this file turned off, so one that was already disabled
     for a reason of its own is not switched on by coming back online. */
  let turnedOff = null;

  function goOffline() {
    /* Said twice is still said once. Working the list out again while
       everything on it is already off would find nothing to remember, and
       coming back online would then switch nothing on. */
    if (turnedOff) return;

    bar.hidden = false;
    document.body.classList.add('is-offline');
    turnedOff = senders().filter((control) => !control.disabled);
    turnedOff.forEach((control) => {
      control.disabled = true;
    });
  }

  function goOnline() {
    if (!turnedOff) return;

    bar.hidden = true;
    document.body.classList.remove('is-offline');
    turnedOff.forEach((control) => {
      control.disabled = false;
    });
    turnedOff = null;
  }

  window.addEventListener('offline', goOffline);
  window.addEventListener('online', goOnline);

  /* The pollers say so when a request could not be made at all. Events
     rather than imports, so nothing has to reach across to anything. */
  window.addEventListener('astra:unreachable', goOffline);
  window.addEventListener('astra:reachable', goOnline);

  /* navigator.onLine only ever means "there is no connection at all", so
     it is a floor rather than the truth. A request that fails while it
     says we are online is the better signal, which is why the pollers
     call `trouble()` below. */
  if (!window.navigator.onLine) goOffline();

  return {
    sentence: SENTENCE,
    offline: () => turnedOff !== null,
    /* Called when a request could not be made at all, as opposed to one
       the server refused. */
    trouble: goOffline,
    settled: goOnline,
  };
}


/*
  Said by whatever discovers it: a request that did not arrive at all, and
  the first one after it that did. `navigator.onLine` cannot tell the
  difference between a dead network and a dead server, and neither can
  these - but either way nothing can be saved, which is what the sentence
  says.
*/
export function unreachable() {
  window.dispatchEvent(new Event('astra:unreachable'));
}

export function reachable() {
  window.dispatchEvent(new Event('astra:reachable'));
}
