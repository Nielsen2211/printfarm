// Light / dark mode: the sun/moon button in the menu bar and the picker on Settings.
// theme-boot.js (loaded in <head>) stores nothing itself; it reads the choice and sets <html data-theme>.
import { icon } from "./ui.js";
import { t } from "./i18n.js";

const boot = window.spoolmillTheme;
const KEY = boot ? boot.KEY : "spoolmill.theme";

/** "light", "dark" or "auto" (follow the device). */
export const themeChoice = () => (boot ? boot.choice() : "auto");
export const isDark = () => document.documentElement.dataset.theme === "dark";

/** Save the choice for this browser and show it at once. "auto" follows the device again. */
export function setTheme(choice) {
  try {
    if (choice === "light" || choice === "dark") localStorage.setItem(KEY, choice);
    else localStorage.removeItem(KEY);
  } catch {}
  boot?.apply();
}

/** The button flips between light and dark; it shows what you get when you press it. */
export function initThemeButton(btn) {
  if (!btn) return;
  const paint = () => {
    const label = isDark() ? t("Switch to light mode") : t("Switch to dark mode");
    btn.innerHTML = icon(isDark() ? "sun" : "moon");
    btn.title = label;
    btn.setAttribute("aria-label", label);
  };
  btn.onclick = () => setTheme(isDark() ? "light" : "dark");
  document.addEventListener("themechange", paint);
  paint();
}

/** Segmented Light / Dark / Same as device for Settings. Bind it with bindThemePicker(el). */
export function themePicker() {
  const c = themeChoice();
  const opts = [["light", t("Light")], ["dark", t("Dark")], ["auto", t("Same as device")]];
  return `<div class="segmented theme-pick" role="group" aria-label="${t("Appearance")}">${opts.map(([v, name]) =>
    `<button type="button" data-theme-pick="${v}" aria-pressed="${v === c}">${name}</button>`).join("")}</div>`;
}
export function bindThemePicker(el) {
  const buttons = [...el.querySelectorAll("[data-theme-pick]")];
  const mark = () => {
    if (!el.isConnected) return document.removeEventListener("themechange", mark);  // the page was left
    const c = themeChoice();
    buttons.forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.themePick === c)));
  };
  buttons.forEach((b) => b.onclick = () => { setTheme(b.dataset.themePick); mark(); });
  document.addEventListener("themechange", mark);
}
