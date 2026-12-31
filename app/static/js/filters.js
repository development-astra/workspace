/* Section 7.6's two filters apply themselves.
 *
 * The form still works with no JavaScript: Apply is in the page, and this
 * takes it away once a chip can submit on its own. Nothing is remembered
 * per person — the choice lives in the address, as the sort does.
 */

export function initFilters() {
  const form = document.querySelector('[data-auto-filter]');
  if (!form) return;

  /* Only once a chip can do the job, or a browser without this file would
     be left with no way to filter at all. */
  const apply = form.querySelector('[data-apply]');
  if (apply) apply.hidden = true;

  form.addEventListener('change', (event) => {
    if (event.target.matches('input[type="checkbox"]')) form.requestSubmit();
  });
}
