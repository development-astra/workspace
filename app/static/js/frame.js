/* Frame behaviour (specification section 7.1).
 *
 * Deliberately small: the main menu is a native popover and the bars are
 * CSS, and this only handles the controls that need state.
 */

export function announce(message) {
  // Section 8.6: updates are announced through a polite live region.
  const region = document.getElementById('live-region');
  if (region) region.textContent = message;
}

export function initFrame() {
  /* The board picker and the sort control (section 7.1) are forms with a
     button, so they work with none of this. Where this runs, choosing is
     enough and the button is taken away - but only here, so the button is
     never hidden from somebody who would still need it. */
  document.documentElement.classList.add('js');
  document.querySelectorAll('[data-auto-submit]').forEach((control) => {
    control.addEventListener('change', () => control.form?.requestSubmit());
  });

  /* A menu that stays open after you have chosen from it is a menu you
     have to close twice. Escape and a click elsewhere both shut it. The
     menus are looked up as they are needed, because a board redraws its
     cards, and their menus with them. */
  document.addEventListener('click', (event) => {
    document.querySelectorAll('details.menu[open]').forEach((menu) => {
      if (!menu.contains(event.target)) menu.open = false;
    });
  });
  document.addEventListener('keydown', (event) => {
    if (event.key !== 'Escape') return;
    const menu = event.target.closest?.('details.menu[open]');
    if (!menu) return;
    /* Only the menu, not the window it is in. */
    event.preventDefault();
    menu.open = false;
    menu.querySelector('summary')?.focus();
  });

  /* The tab for the board you are on may be past the end of the strip. */
  const strip = document.querySelector('[data-board-tabs] ul');
  const tab = strip?.querySelector('[aria-current]');
  if (tab) strip.scrollLeft = tab.offsetLeft - (strip.clientWidth - tab.offsetWidth) / 2;

  scrollTheContent();
  rememberSettingsGroup();
  watchSearchShortcut();
}

/* What scrolls is the content, not the window (frame.css), and a browser does
   two things only for the window: the scrolling keys work before anything has
   been clicked, and Back returns to the same place. */
const SCROLL_KEYS = ['PageDown', 'PageUp', 'Home', 'End', 'ArrowDown', 'ArrowUp', ' '];

function scrollTheContent() {
  const content = document.getElementById('main');
  if (!content) return;

  document.addEventListener('keydown', (event) => {
    if (document.activeElement !== document.body || !SCROLL_KEYS.includes(event.key)) return;
    content.focus({ preventScroll: true });
  });

  const key = `astra_scroll:${window.location.pathname}${window.location.search}`;
  const [visit] = performance.getEntriesByType('navigation');
  if (visit && visit.type !== 'navigate') {
    /* After the page's own scripts, which can make it taller. */
    document.addEventListener('DOMContentLoaded', () => {
      content.scrollTop = Number(sessionStorage.getItem(key)) || 0;
    });
  }
  window.addEventListener('pagehide', () => {
    sessionStorage.setItem(key, String(content.scrollTop));
  });
}

/* The menu's Settings group. The server paints it open or closed from
   this cookie, so it never flashes one way and then the other. */
function rememberSettingsGroup() {
  const group = document.querySelector('[data-settings-group]');
  if (!group) return;
  group.addEventListener('toggle', () => {
    const value = group.open ? '1' : '0';
    document.cookie = `astra_settings_open=${value}; path=/; max-age=31536000; samesite=lax`;
  });
}

/* Ctrl+F, or Cmd+F on a Mac, puts the cursor in the search box. Pressing it
   again while the box already has focus is left to the browser, so its own
   find-in-page is never taken away from anybody. */
function watchSearchShortcut() {
  const field = document.querySelector('[data-search-field]');
  if (!field) return;

  const mac = /Mac|iPhone|iPad/.test(navigator.platform || navigator.userAgent || '');
  const hint = document.querySelector('[data-search-hint]');
  if (hint && mac) hint.textContent = '\u2318 F';

  document.addEventListener('keydown', (event) => {
    if (event.key !== 'f' && event.key !== 'F') return;
    if (mac ? !event.metaKey : !event.ctrlKey) return;
    if (event.altKey || event.shiftKey) return;
    if (document.activeElement === field) return;

    event.preventDefault();
    field.focus();
    field.select();
  });
}
