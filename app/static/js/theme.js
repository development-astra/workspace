/* Theme control (specification section 8.5).
 *
 * The <head> script has already resolved and applied the theme before first
 * paint. This module only handles changes made after the page is up.
 */

const COOKIE = 'astra_theme';
const VALID = ['light', 'dark', 'auto'];

function readCookie() {
  const found = document.cookie
    .split('; ')
    .find((entry) => entry.startsWith(`${COOKIE}=`));
  const value = found ? found.split('=')[1] : null;
  return VALID.includes(value) ? value : 'auto';
}

function writeCookie(theme) {
  const year = 365 * 24 * 60 * 60;
  document.cookie = `${COOKIE}=${theme}; path=/; max-age=${year}; samesite=lax`;
}

function resolve(theme) {
  if (theme !== 'auto') return theme;
  return window.matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light';
}

function apply(theme) {
  const resolved = resolve(theme);
  document.documentElement.dataset.theme = resolved;
  document.documentElement.dataset.themeChoice = theme;

  // Swap the logo with the theme (section 8.1 and 8.5).
  document.querySelectorAll('[data-logo]').forEach((img) => {
    const next = resolved === 'dark' ? img.dataset.logoNight : img.dataset.logoDay;
    if (next && img.getAttribute('src') !== next) img.setAttribute('src', next);
  });

  document.querySelectorAll('[data-theme-option]').forEach((button) => {
    const selected = button.dataset.themeOption === theme;
    button.setAttribute('aria-checked', selected ? 'true' : 'false');
    button.classList.toggle('is-selected', selected);
  });
}

export function setTheme(theme) {
  const next = VALID.includes(theme) ? theme : 'auto';
  writeCookie(next);
  apply(next);

  // Save it on the profile too, when somebody is signed in (section 8.5).
  // The cookie already holds the choice, so a failure here changes nothing
  // the person can see.
  const control = document.querySelector('[data-theme-endpoint]');
  if (control) {
    const body = new FormData();
    body.append('theme', next);
    body.append('csrf_token', control.dataset.csrfToken || '');
    fetch(control.dataset.themeEndpoint, {
      method: 'POST',
      body,
      credentials: 'same-origin',
    }).catch(() => {});
  }
  return next;
}

export function initTheme() {
  apply(readCookie());

  // Auto follows the device and changes with it, without a reload (8.5).
  const media = window.matchMedia('(prefers-color-scheme: dark)');
  media.addEventListener('change', () => {
    if (readCookie() === 'auto') apply('auto');
  });

  document.querySelectorAll('[data-theme-option]').forEach((button) => {
    button.addEventListener('click', () => setTheme(button.dataset.themeOption));
  });
}
