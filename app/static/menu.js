// The main menu. On a wide screen it is the sidebar; on a phone it is a top bar with a menu button that opens the
// whole menu as one sheet under the bar (and closes again when a page is picked, on Esc or on a second tap).
import { $ } from "./ui.js";
import { t } from "./i18n.js";

export const narrow = () => matchMedia("(max-width: 760px)").matches;
export const menuOpen = () => document.body.classList.contains("menu-open");

/** Open or close the phone menu. Does nothing on a wide screen. */
export function setMenu(open) {
  open = !!open && narrow();
  document.body.classList.toggle("menu-open", open);
  const btn = $("#menu-btn");
  if (!btn) return;
  btn.setAttribute("aria-expanded", String(open));
  const label = open ? t("Close menu") : t("Menu");
  btn.title = label;
  btn.setAttribute("aria-label", label);
}

export function initMenu() {
  const btn = $("#menu-btn");
  if (!btn) return;
  setMenu(false);
  btn.onclick = () => setMenu(!menuOpen());
  $("#side-body").addEventListener("click", (e) => { if (e.target.closest("a[href]")) setMenu(false); });
  $(".brand").addEventListener("click", () => setMenu(false));
  window.addEventListener("hashchange", () => setMenu(false));
  document.addEventListener("keydown", (e) => { if (e.key === "Escape" && menuOpen()) setMenu(false); });
  matchMedia("(max-width: 760px)").addEventListener("change", () => setMenu(false));
}
