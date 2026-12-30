// The signed-out forms with a password in them: "Show", and the two rules a
// browser can check while somebody types. Everything here is help. The
// server decides, and the forms work without any of it (section 12).

const form = document.querySelector("[data-password-form]");
const show = form?.querySelector("[data-show-password]");

if (show) {
  const inputs = [...form.querySelectorAll('input[type="password"]')];
  const word = show.querySelector("[data-show-word]");

  const reveal = (visible) => {
    for (const input of inputs) {
      // Plain text is spell-checked, and some browsers send that away.
      input.spellcheck = false;
      input.autocapitalize = "off";
      input.type = visible ? "text" : "password";
    }
    word.textContent = visible ? "Hide" : "Show";
  };

  show.hidden = false;
  show.addEventListener("click", () => reveal(inputs[0].type === "password"));
  // A browser offers to save a password only from a password field.
  form.addEventListener("submit", () => reveal(false));
  // Coming back to the page never finds it on show.
  window.addEventListener("pagehide", () => reveal(false));
}

const minLength = Number(form?.dataset.minLength);

if (minLength) {
  const password = form.querySelector('[name="password"]');
  const confirm = form.querySelector('[name="confirm"]');
  const status = form.querySelector("[data-rules-status]");
  const said = {
    length: `At least ${minLength} characters: done.`,
    match: "The same in both boxes: done.",
  };

  const check = () => {
    const met = {
      // Characters as the server counts them, not UTF-16 units.
      length: [...password.value].length >= minLength,
      match: password.value !== "" && password.value === confirm.value,
    };
    for (const [rule, ok] of Object.entries(met)) {
      const item = form.querySelector(`[data-rule="${rule}"]`);
      if (ok && !item.classList.contains("is-met")) status.textContent = said[rule];
      item.classList.toggle("is-met", ok);
    }
  };

  form.addEventListener("input", check);
  check();
}
