// Show/hide button (an eye) on every password field, also fields drawn later, so you can check what you typed.
// Imported once by app.js and request.js. A field already inside .pw-field keeps its own button.
import "./lang/da/auth.js";
import { icon } from "./ui.js";
import { t } from "./i18n.js";

function addPeek(input) {
  if (input.dataset.peek || input.hidden || input.closest(".pw-field")) return;
  input.dataset.peek = "1";
  const focused = document.activeElement === input;
  const wrap = document.createElement("span");
  wrap.className = "pw-field";
  input.replaceWith(wrap);
  wrap.append(input);
  const btn = document.createElement("button");
  btn.type = "button";
  btn.className = "btn ghost icon-only peek";
  btn.setAttribute("aria-label", t("Show password"));
  btn.setAttribute("aria-pressed", "false");
  btn.innerHTML = icon("eye");
  btn.onclick = () => {
    const show = input.type === "password";
    input.type = show ? "text" : "password";
    btn.setAttribute("aria-pressed", show);
    btn.setAttribute("aria-label", show ? t("Hide password") : t("Show password"));
    input.focus();
  };
  wrap.append(btn);
  if (focused) input.focus();
}

function scan(root) {
  if (root.nodeType !== 1) return;
  if (root.matches('input[type="password"]')) addPeek(root);
  root.querySelectorAll('input[type="password"]').forEach(addPeek);
}

new MutationObserver((list) => list.forEach((m) => m.addedNodes.forEach(scan))).observe(document.body, { childList: true, subtree: true });
scan(document.body);
