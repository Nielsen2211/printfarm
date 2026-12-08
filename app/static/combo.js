// A text field with a searchable drop-down list ("combobox"): pick from the list, or type something new.
// Used for the brand and the place in the add-spool form. Styles: combo.css.
//
//   const c = combo(inputEl, {
//     items: () => [{ value: "Bambu Lab", hint: "12 spools", group: "Yours" }, ...],   // may be async
//     onPick: (value, item) => ...,        // chosen from the list (not called while typing)
//     newText: (q) => `Use "${q}"`,       // optional: a first row that keeps what was typed (free text)
//     empty: "Nothing found",
//   });
//   c.refresh();   // read items() again next time it opens
import { esc, icon } from "./ui.js";

const MAX_ROWS = 80;

// Forgiving match, like the library search: case, accents, spaces and dashes don't count ("bambulab" finds
// "Bambu Lab"), and one or two wrong letters are forgiven ("prusamnet" finds "Prusament").
const norm = (s) => (s || "").toLowerCase().replace(/æ/g, "ae").replace(/ø/g, "o").normalize("NFKD").replace(/[^a-z0-9]/g, "");
function near(a, b, k) {  // edit distance of a to the closest same-length-ish start of b is <= k
  let prev = Array.from({ length: b.length + 1 }, (_, j) => j);
  for (let i = 1; i <= a.length; i++) {
    const cur = [i];
    for (let j = 1; j <= b.length; j++) cur[j] = Math.min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (a[i - 1] === b[j - 1] ? 0 : 1));
    prev = cur;
  }
  return Math.min(...prev.slice(Math.max(0, a.length - k), a.length + k + 1)) <= k;
}
/** 3 = starts with it, 2 = contains it, 1 = close (a small typo), 0 = no. */
export function matchScore(text, q) {
  const t = norm(text), n = norm(q);
  if (!n) return 3;
  if (t.startsWith(n)) return 3;
  if (t.includes(n)) return 2;
  const k = n.length < 4 ? 0 : n.length < 6 ? 1 : 2;
  return k && near(n, t, k) ? 1 : 0;
}  // the community database knows several hundred makers; typing narrows it down

export function combo(input, { items, onPick = () => {}, newText = null, empty = "" }) {
  const box = document.createElement("div");
  box.className = "combo";
  input.replaceWith(box);
  box.append(input);
  input.setAttribute("role", "combobox");
  input.setAttribute("aria-autocomplete", "list");
  input.setAttribute("aria-expanded", "false");
  input.autocomplete = "off";
  input.removeAttribute("list");
  const toggle = document.createElement("button");
  toggle.type = "button";
  toggle.className = "combo-btn";
  toggle.tabIndex = -1;
  toggle.setAttribute("aria-label", input.getAttribute("aria-label") || input.placeholder || "");
  toggle.innerHTML = icon("chevron");
  const list = document.createElement("div");
  list.className = "combo-list";
  list.setAttribute("role", "listbox");
  list.id = `${input.id || "combo"}-list`;
  list.hidden = true;
  input.setAttribute("aria-controls", list.id);
  box.append(toggle, list);

  let all = null, rows = [], active = -1, loading = null;
  const load = async () => {
    if (all) return all;
    loading = loading || Promise.resolve(items()).then((r) => { all = r || []; loading = null; return all; });
    return loading;
  };

  const draw = async (showAll = false) => {
    await load();
    const q = showAll ? "" : input.value.trim();
    const hits = q ? all.map((x, i) => [matchScore(x.value, q), i, x]).filter(([s]) => s).sort((a, b) => b[0] - a[0] || a[1] - b[1]).map((h) => h[2]) : all;
    rows = hits.slice(0, MAX_ROWS);
    const typed = input.value.trim();
    const exact = typed && all.some((x) => norm(x.value) === norm(typed));
    const extra = newText && typed && !exact && !showAll ? { value: typed, isNew: true } : null;
    if (extra) rows = [...rows, extra];  // last, so the brands that match come first
    active = rows.findIndex((x) => x.value.toLowerCase() === typed.toLowerCase());
    let group = null;
    list.innerHTML = rows.map((x, i) => {
      let head = "";
      if (x.isNew && i) head = `<div class="combo-sep"></div>`;
      else if (!x.isNew && x.group && x.group !== group) { group = x.group; head = `<div class="combo-group">${esc(x.group)}</div>`; }
      return `${head}<div class="combo-opt${x.isNew ? " new" : ""}" role="option" id="${list.id}-${i}" data-i="${i}" aria-selected="${i === active}">
        ${x.isNew ? `${icon("plus")}<span>${esc(newText(x.value))}</span>` : `<span>${esc(x.label || x.value)}</span>${x.hint ? `<small>${esc(x.hint)}</small>` : ""}`}</div>`;
    }).join("") + (!rows.length && empty ? `<div class="combo-empty">${esc(empty)}</div>` : "")
      + (hits.length > MAX_ROWS ? `<div class="combo-empty">…</div>` : "");
    open(rows.length > 0 || !!empty);
    mark();
  };
  const open = (on) => { list.hidden = !on; input.setAttribute("aria-expanded", String(on)); box.classList.toggle("open", on); };
  const mark = () => {
    list.querySelectorAll(".combo-opt").forEach((o) => o.setAttribute("aria-selected", String(+o.dataset.i === active)));
    const el = list.querySelector(`[data-i="${active}"]`);
    if (el) { el.scrollIntoView({ block: "nearest" }); input.setAttribute("aria-activedescendant", el.id); }
    else input.removeAttribute("aria-activedescendant");
  };
  const choose = (i) => {
    const x = rows[i];
    if (!x) return;
    input.value = x.value;
    open(false);
    input.dispatchEvent(new Event("input", { bubbles: true }));
    onPick(x.value, x.isNew ? null : x);
  };

  input.addEventListener("focus", () => draw(true));
  input.addEventListener("click", () => { if (list.hidden) draw(true); });
  input.addEventListener("input", (e) => { if (e.isTrusted) draw(); });
  input.addEventListener("keydown", (e) => {
    if (e.key === "ArrowDown" || e.key === "ArrowUp") {
      e.preventDefault();
      if (list.hidden) return draw(true);
      const n = rows.length;
      if (!n) return;
      active = e.key === "ArrowDown" ? (active + 1) % n : (active - 1 + n) % n;
      mark();
    } else if (e.key === "Enter" && !list.hidden) {
      e.preventDefault();  // pick, don't submit the form
      if (active >= 0) choose(active); else open(false);
    } else if (e.key === "Escape" && !list.hidden) {
      e.stopPropagation();  // close the list, not the dialog
      open(false);
    } else if (e.key === "Tab") open(false);
  });
  input.addEventListener("blur", () => setTimeout(() => { if (!box.contains(document.activeElement)) open(false); }, 150));
  list.addEventListener("mousedown", (e) => e.preventDefault());  // keep focus in the field
  list.addEventListener("click", (e) => { const o = e.target.closest(".combo-opt"); if (o) choose(+o.dataset.i); });
  toggle.addEventListener("mousedown", (e) => e.preventDefault());
  toggle.addEventListener("click", () => { if (list.hidden) { input.focus(); draw(true); } else open(false); });

  return { refresh() { all = null; }, close: () => open(false) };
}
