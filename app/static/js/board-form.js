/* The new and edit board form: the picture beside it carries the name as it
 * is typed (docs/BOARD_DESIGN.md). Written with textContent, so a name is
 * only ever text. The form is whole without this.
 */

export function initMirrors() {
  document.querySelectorAll('[data-mirror]').forEach((input) => {
    const places = document.querySelectorAll(`[data-mirror-to="${input.dataset.mirror}"]`);
    const show = () => {
      places.forEach((place) => {
        place.textContent = input.value.trim() || place.dataset.empty;
      });
    };
    input.addEventListener('input', show);
    /* The browser may have put a name back after a reload or a Back. */
    show();
  });
}
