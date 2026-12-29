/* Adding and removing shift rows (specification section 7.7).
 *
 * The form works without this: the server accepts whatever rows are posted,
 * and a member with no JavaScript still has one row to fill in. This only
 * saves a round trip.
 */

function renumber(list) {
  [...list.querySelectorAll('.shift-row')].forEach((row, index) => {
    row.querySelectorAll('input, select').forEach((field) => {
      if (field.name) field.name = field.name.replace(/shifts-\d+/, `shifts-${index}`);
      if (field.id) field.id = field.id.replace(/shifts-\d+/, `shifts-${index}`);
    });
  });
}

export function initShiftList() {
  const list = document.querySelector('[data-shift-list]');
  if (!list) return;

  const addButton = document.querySelector('[data-add-shift]');
  if (addButton) {
    addButton.addEventListener('click', () => {
      const rows = list.querySelectorAll('.shift-row');
      const copy = rows[rows.length - 1].cloneNode(true);
      copy.querySelectorAll('input').forEach((field) => { field.value = ''; });
      list.appendChild(copy);
      renumber(list);
      copy.querySelector('select, input')?.focus();
    });
  }

  list.addEventListener('click', (event) => {
    const remove = event.target.closest('[data-remove-shift]');
    if (!remove) return;

    const rows = list.querySelectorAll('.shift-row');
    if (rows.length === 1) {
      // Keep one row, emptied: a member needs at least one shift.
      rows[0].querySelectorAll('input').forEach((field) => { field.value = ''; });
      return;
    }
    remove.closest('.shift-row').remove();
    renumber(list);
  });
}
