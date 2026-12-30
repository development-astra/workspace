// The signed-out forms with a password in them: the eye, and the two rules a
// browser can check while somebody types. Everything here is help. The
// server decides, and the forms work without any of it (section 12).

const form = document.querySelector("[data-password-form]");

// Each eye belongs to its own box.
const eyes = [...(form?.querySelectorAll("[data-show-password]") ?? [])].map((button) => {
  const input = button.parentElement.querySelector("input");

  const reveal = (visible) => {
    // Plain text is spell-checked, and some browsers send that away.
    input.spellcheck = false;
    input.autocapitalize = "off";
    input.type = visible ? "text" : "password";
    button.setAttribute("aria-label", visible ? button.dataset.labelHide : button.dataset.labelShow);
    button.querySelector("[data-eye]").hidden = visible;
    button.querySelector("[data-eye-off]").hidden = !visible;
  };

  button.hidden = false;
  button.addEventListener("click", () => reveal(input.type === "password"));
  return reveal;
});

const hideAll = () => eyes.forEach((reveal) => reveal(false));
// A browser offers to save a password only from a password field.
form?.addEventListener("submit", hideAll);
// Coming back to the page never finds one on show.
window.addEventListener("pagehide", hideAll);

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
