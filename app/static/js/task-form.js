/* The new and edit task form (specification sections 6 and 7.5).
 *
 * Saves through the JSON API so the version check in section 6 applies here
 * too: if someone else edited the task while this form was open, the save is
 * refused rather than overwriting them.
 */

function values(form, name) {
  return [...form.querySelectorAll(`[name="${name}"]:checked`)].map((input) =>
    Number(input.value),
  );
}

export function initTaskForm() {
  const form = document.querySelector('[data-task-form]');
  if (!form) return;

  const problem = form.querySelector('[data-form-error]');
  const taskId = form.dataset.taskId;

  form.addEventListener('submit', async (event) => {
    event.preventDefault();
    problem.textContent = '';

    const body = {
      title: form.querySelector('#title').value,
      description: form.querySelector('#description').value,
      priority: form.querySelector('#priority').value,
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
