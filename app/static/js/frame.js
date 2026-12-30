/* Frame behaviour (specification section 7.1).
 *
 * Deliberately small: the sidebar and bottom bar are CSS, and this only
 * handles the controls that need state.
 */

export function announce(message) {
  // Section 8.6: updates are announced through a polite live region.
  const region = document.getElementById('live-region');
  if (region) region.textContent = message;
}

export function initFrame() {
  const toggle = document.querySelector('[data-sidebar-toggle]');
  if (toggle) {
    toggle.addEventListener('click', () => {
      const open = document.body.classList.toggle('has-sidebar-open');
      toggle.setAttribute('aria-expanded', open ? 'true' : 'false');
    });
  }

  const more = document.querySelector('[data-more-toggle]');
  if (more) {
    more.addEventListener('click', () => {
      const open = document.body.classList.toggle('has-more-open');
      more.setAttribute('aria-expanded', open ? 'true' : 'false');
    });
  }

  /* The board picker and the sort control (section 7.1) are forms with a
     button, so they work with none of this. Where this runs, choosing is
     enough and the button is taken away - but only here, so the button is
     never hidden from somebody who would still need it. */
  document.documentElement.classList.add('js');
  document.querySelectorAll('[data-auto-submit]').forEach((control) => {
    control.addEventListener('change', () => control.form?.requestSubmit());
  });

  /* A menu that stays open after you have chosen from it is a menu you
     have to close twice. Escape and a click elsewhere both shut it. This
     covers the profile menu and every card menu on a board. */
  const menus = document.querySelectorAll('[data-profile-menu], [data-card-menu]');
  if (menus.length) {
    document.addEventListener('click', (event) => {
      menus.forEach((menu) => {
        if (menu.open && !menu.contains(event.target)) menu.open = false;
      });
    });
    menus.forEach((menu) => {
      menu.addEventListener('keydown', (event) => {
        if (event.key === 'Escape') {
          menu.open = false;
          menu.querySelector('summary')?.focus();
        }
      });
    });
  }

  rememberSettingsGroup();
  watchSearchShortcut();
}

/* The sidebar's Settings group. The server paints it open or closed from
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
