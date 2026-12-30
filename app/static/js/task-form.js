/* The new and edit task form (specification sections 6 and 7.5).
 *
 * Saves through the JSON API so the version check in section 6 applies here
 * too: if someone else edited the task while this form was open, the save is
 * refused rather than overwriting them.
 *
 * Two of section 7.5's requirements are here rather than in the markup
 * because they are about using the form rather than about what it holds:
 * the assignee picker is searchable, and a new task can be given a
 * checklist before it exists. Both work without any of this - the picker
 * is a plain list of checkboxes, and a task with no checklist can be given
 * one the moment it is saved.
 */

function values(form, name) {
  return [...form.querySelectorAll(`[name="${name}"]:checked`)].map((input) =>
    Number(input.value),
  );
}

/* Section 7.5: searchable. A filter over the checkboxes, so nothing is
   taken away - a person who is already ticked stays ticked and stays
   visible, because hiding a choice somebody has made is how a form loses
   it without saying so. */
function initPicker(form) {
  const picker = form.querySelector('[data-picker]');
  const box = picker?.querySelector('[data-picker-filter]');
  if (!box) return;

  /* How many are chosen, beside the heading: a long list hides them. */
  const count = picker.querySelector('[data-picker-count]');
  const recount = () => {
    const chosen = values(form, 'assignee_ids').length;
    count.textContent = chosen;
    count.hidden = chosen === 0;
  };
  picker.addEventListener('change', recount);
  recount();

  const options = [...picker.querySelectorAll('[data-picker-option]')];
  const nothing = picker.querySelector('[data-picker-empty]');

  box.addEventListener('input', () => {
    const wanted = box.value.trim().toLowerCase();
    let shown = 0;
    options.forEach((option) => {
      const ticked = option.querySelector('input').checked;
      const matches = !wanted || option.dataset.name.includes(wanted);
      option.hidden = !matches && !ticked;
      if (!option.hidden) shown += 1;
    });
    if (nothing) nothing.hidden = shown > 0;
  });
}

/* The checklist on the form. On a new task the items are collected here
   and sent with it; on a task that exists they go to the API as they are
   made, because there is already something for them to belong to. */
function initChecklist(form, taskId) {
  const section = form.querySelector('[data-new-checklist]');
  if (!section) return () => [];

  const list = section.querySelector('[data-checklist-draft]');
  const box = section.querySelector('[data-draft-text]');
  const add = section.querySelector('[data-add-draft]');
  const mark = section.querySelector('template[data-remove-icon]');

  function row(text, id) {
    const item = document.createElement('li');
    item.className = 'checklist__item';
    if (id) item.dataset.item = id;

    const dot = document.createElement('span');
    dot.setAttribute('aria-hidden', 'true');
    dot.textContent = '\u2022';

    const words = document.createElement('span');
    words.className = 'checklist__text';
    words.textContent = text;

    const remove = document.createElement('button');
    remove.type = 'button';
    remove.className = 'icon-button icon-button--small';
    remove.setAttribute('data-remove-draft', '');
    remove.setAttribute('aria-label', `Remove "${text}"`);
    if (mark) remove.append(mark.content.cloneNode(true));
    else remove.textContent = '\u00d7';

    item.append(dot, words, remove);
    return item;
  }

  async function send(path, body, method) {
    const response = await fetch(path, {
      method,
      credentials: 'same-origin',
      headers: {
        'Content-Type': 'application/json',
        'X-CSRFToken': form.dataset.csrfToken,
      },
      body: JSON.stringify(body || {}),
    });
    return response.ok ? response.json() : null;
  }

  async function addOne() {
    const text = box.value.trim();
    if (!text) return;

    if (taskId) {
      const answer = await send(`/api/tasks/${taskId}/checklist`, { text }, 'POST');
      if (!answer) return;
      const made = answer.checklist[answer.checklist.length - 1];
      list.append(row(made.text, made.id));
    } else {
      list.append(row(text, null));
    }
    box.value = '';
    box.focus();
  }

  add.addEventListener('click', addOne);
  /* Enter in the box would otherwise submit the task form, which is not
     what somebody typing a checklist item means. */
  box.addEventListener('keydown', (event) => {
    if (event.key === 'Enter') {
      event.preventDefault();
      addOne();
    }
  });

  list.addEventListener('click', async (event) => {
    const button = event.target.closest('[data-remove-draft]');
    if (!button) return;
    const item = button.closest('li');
    const id = item.dataset.item;
    if (id && !(await send(`/api/checklist/${id}`, {}, 'DELETE'))) return;
    item.remove();
  });

  /* What a new task should be created with. A saved task has already sent
     each item, so there is nothing left to carry. */
  return () =>
    taskId
      ? []
      : [...list.querySelectorAll('.checklist__text')].map((node) => node.textContent);
}

export function initTaskForm() {
  const form = document.querySelector('[data-task-form]');
  if (!form) return;

  const problem = form.querySelector('[data-form-error]');
  const taskId = form.dataset.taskId;

  initPicker(form);
  const draftChecklist = initChecklist(form, taskId);

  form.addEventListener('submit', async (event) => {
    event.preventDefault();
    problem.textContent = '';

    const body = {
      title: form.querySelector('#title').value,
      description: form.querySelector('#description').value,
      priority: form.querySelector('[name="priority"]:checked').value,
      due_date: form.querySelector('#due_date').value || null,
      label_ids: values(form, 'label_ids'),
    };

    let url = '/api/tasks';
    let method = 'POST';
    if (taskId) {
      url = `/api/tasks/${taskId}`;
      method = 'PATCH';
      body.version = Number(form.dataset.version);
    } else {
      body.board_id = Number(form.querySelector('#board_id').value);
      body.assignee_ids = values(form, 'assignee_ids');
      body.checklist = draftChecklist();
    }

    const response = await fetch(url, {
      method,
      credentials: 'same-origin',
      headers: {
        'Content-Type': 'application/json',
        'X-CSRFToken': form.dataset.csrfToken,
      },
      body: JSON.stringify(body),
    });

    const payload = await response.json().catch(() => null);

    if (!response.ok) {
      problem.textContent = payload?.error?.message || 'That could not be saved.';
      return;
    }

    // An edit also replaces the assignee list, which is its own endpoint.
    if (taskId) {
      const assigneeResponse = await fetch(`/api/tasks/${taskId}/assignees`, {
        method: 'PUT',
        credentials: 'same-origin',
        headers: {
          'Content-Type': 'application/json',
          'X-CSRFToken': form.dataset.csrfToken,
        },
        body: JSON.stringify({
          assignee_ids: values(form, 'assignee_ids'),
          version: payload.task.version,
        }),
      });
      const assigneePayload = await assigneeResponse.json().catch(() => null);
      if (!assigneeResponse.ok) {
        problem.textContent =
          assigneePayload?.error?.message || 'The assignees could not be saved.';
        return;
      }
    }

    window.location.href = `/tasks/${payload.task.id}`;
  });
}
