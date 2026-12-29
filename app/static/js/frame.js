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
     have to close twice. Escape and a click elsewhere both shut it. */
  const menu = document.querySelector('[data-profile-menu]');
  if (menu) {
    document.addEventListener('click', (event) => {
      if (menu.open && !menu.contains(event.target)) menu.open = false;
    });
    menu.addEventListener('keydown', (event) => {
      if (event.key === 'Escape') {
        menu.open = false;
        menu.querySelector('summary')?.focus();
      }
    });
  }
}
