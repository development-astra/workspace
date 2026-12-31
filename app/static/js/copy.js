/* Copy an invite or reset link to the clipboard (assumption A9).
 *
 * The link is in a readonly input, so it can always be selected and copied by
 * hand. This only adds a button, and says "Copied" only when it was.
 */

export function initCopyButtons() {
  document.querySelectorAll('[data-copy-button]').forEach((button) => {
    const original = button.textContent;
    let timer;

    button.addEventListener('click', async () => {
      const field = document.getElementById(button.dataset.copyFor);
      if (!field) return;

      // Selected either way, so it is plain what was copied, and so one
      // keystroke finishes the job where the browser refuses.
      field.select();
      let word = 'Copied';
      let said = 'Link copied to the clipboard.';
      try {
        await navigator.clipboard.writeText(field.value);
      } catch {
        word = 'Not copied';
        said = 'The browser did not allow copying. The link is selected, so copy it by hand.';
        field.focus();
      }

      button.textContent = word;
      const region = document.getElementById('live-region');
      if (region) region.textContent = said;
      clearTimeout(timer);
      timer = setTimeout(() => { button.textContent = original; }, 2500);
    });
  });
}
