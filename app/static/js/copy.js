/* Copy an invite or reset link to the clipboard (assumption A9).
 *
 * The link is in a readonly input, so it can always be selected and copied by
 * hand. This only adds a button.
 */

export function initCopyButtons() {
  document.querySelectorAll('[data-copy-button]').forEach((button) => {
    button.addEventListener('click', async () => {
      const field = document.getElementById(button.dataset.copyFor);
      if (!field) return;

      try {
        await navigator.clipboard.writeText(field.value);
      } catch {
        // Older browsers, or a denied permission: select it so one keystroke
        // finishes the job.
        field.select();
        field.setSelectionRange(0, field.value.length);
      }

      const original = button.textContent;
      button.textContent = 'Copied';
      const region = document.getElementById('live-region');
      if (region) region.textContent = 'Link copied to the clipboard.';
      setTimeout(() => { button.textContent = original; }, 2000);
    });
  });
}
