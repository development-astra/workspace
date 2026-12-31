/* Copy an invite or reset link to the clipboard (assumption A9).
 *
 * The link is in a readonly input, so it can always be selected and copied by
 * hand. This only adds a button, and says "Copied" only when it was.
 */

export function initCopyButtons() {
  document.querySelectorAll('[data-copy-button]').forEach((button) => {
    // The word alone, so an icon beside it stays.
    const word = button.querySelector('[data-copy-word]') || button;
    const original = word.textContent;
    let timer;

    button.addEventListener('click', async () => {
      const field = document.getElementById(button.dataset.copyFor);
      if (!field) return;

      // Selected either way, so it is plain what was copied, and so one
      // keystroke finishes the job where the browser refuses.
      field.select();
      let result = 'Copied';
      let said = 'Link copied to the clipboard.';
      try {
        await navigator.clipboard.writeText(field.value);
      } catch {
        result = 'Not copied';
        said = 'The browser did not allow copying. The link is selected, so copy it by hand.';
        field.focus();
      }

      word.textContent = result;
      const region = document.getElementById('live-region');
      if (region) region.textContent = said;
      clearTimeout(timer);
      timer = setTimeout(() => { word.textContent = original; }, 2500);
    });
  });
}
