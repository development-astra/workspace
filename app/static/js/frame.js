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
}
