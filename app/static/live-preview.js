// Live 3D preview for models made with OpenSCAD on the server (Make generators and Gridfinity).
// Every change in the form makes the model again after a short pause; a model still being made for older choices
// is stopped on the server (`replace: true`), and the last model stays in view, with a small "Updating" badge,
// until the new one is ready. Answers for old choices are ignored, so the view always ends on the newest choices.
import "./lang/da/live.js";
import { t } from "./i18n.js";
import { $, api, esc, icon } from "./ui.js";
import { plateView } from "./viewer3d.js";

const WAIT_MS = 600;       // pause after the last key press before making the model
const POLL_MS = 400;

/**
 * box: the element on the right of the page. o:
 *   base     "/api/generators" or "/api/gridfinity" (POST base/make, GET base/jobs/<id>)
 *   body()   what to POST to make (the newest choices)
 *   url(j)   the STL to show for a made job
 *   bed(j)   the plate around it (null = a printer's size)
 *   foot(j)  HTML under the view for a made job (name, notes, buttons); wire(j) hooks up its buttons
 *   canMake  false for people who may only look: no models are made, `idle` is shown
 *   onJob(j) after each new answer (to show sizes)
 * Returns {changed(), now(), job(), destroy()}.
 */
export function livePreview(box, o) {
  box.innerHTML = `<div class="lp-stage"><div class="gf-view" id="gf-view"></div><span class="lp-badge" hidden></span></div>
    <div class="lp-msg"></div><div class="lp-foot"></div>`;
  const viewBox = $(".gf-view", box), badge = $(".lp-badge", box), msg = $(".lp-msg", box), foot = $(".lp-foot", box);
  let view = null, shown = null, job = null, seq = 0, wait = 0, pollT = 0, alive = true, loading = null;

  const idle = (html) => { if (!view) viewBox.innerHTML = `<div class="gf-idle lp-idle">${html}</div>`; };
  if (!o.canMake) { idle(`<p>${esc(o.idle || "")}</p>`); return { changed() {}, now() {}, job: () => null, destroy() {} }; }

  function busy(on, j) {
    badge.hidden = !on || !view;
    if (on) {
      badge.innerHTML = `<span class="spinner sm"></span>${t("Updating …")}`;
      idle(`<p><span class="spinner"></span> ${j ? t("Making {name} …", { name: esc(j.name.replace(/\.(stl|3mf)$/, "")) }) : t("Making the model …")}</p>
        <p class="hint">${t("A few seconds on a PC. On a Raspberry Pi it can take a minute or two.")}</p>`);
      foot.classList.add("lp-stale");
      foot.inert = true;
    }
  }

  function problem(text) {
    busy(false);
    msg.innerHTML = text ? `<div class="alert warn">${icon("alert")}<span>${esc(text)}</span></div>` : "";
    viewBox.classList.toggle("lp-old", !!text && !!view);
    if (text) { foot.classList.add("lp-stale"); foot.inert = true; idle(""); }
  }

  async function show(j) {
    busy(false);
    msg.innerHTML = "";
    const url = o.url(j), bed = o.bed(j);
    const my = seq;
    // one load at a time, and only the newest: an older model never lands on top of a newer one
    const run = async () => {
      if (!alive || my !== seq) return;
      if (view) {
        if (shown?.bedKey !== JSON.stringify(bed)) view.setBed(bed);
        await view.load(url);
      } else {
        view?.destroy();
        view = null;
        const v = await plateView(viewBox, { url, name: "preview.stl", bed });
        if (!alive) { v.destroy(); return; }
        view = v;
      }
    };
    loading = (loading || Promise.resolve()).catch(() => {}).then(run);
    try {
      await loading;
    } catch (e) {
      if (!alive || my !== seq) return;
      view?.destroy();
      view = null;
      viewBox.innerHTML = `<p class="hint lp-idle">${t("The 3D view couldn't open. The file is fine; download it to look at it.")}<br><small>${esc(e?.message || "")}</small></p>`;
    }
    if (!alive || my !== seq) return;
    shown = { id: j.id, bedKey: JSON.stringify(bed) };
    viewBox.classList.remove("lp-old");
    foot.innerHTML = o.foot(j);
    foot.classList.remove("lp-stale");
    foot.inert = false;
    o.wire?.(j);
  }

  function answer(j, my) {
    if (!alive || my !== seq) return;
    job = j;
    o.onJob?.(j);
    if (j.state === "running") { busy(true, j); pollT = setTimeout(() => poll(my), POLL_MS); }
    else if (j.state === "done") show(j);
    else if (j.state === "failed") problem(j.error);
  }

  async function poll(my) {
    if (!alive || my !== seq) return;
    let j;
    try { j = await api(`${o.base}/jobs/${job.id}`); } catch (e) { if (my === seq) problem(e.message); return; }
    answer(j, my);
  }

  async function make() {
    const my = ++seq;
    clearTimeout(pollT);
    busy(true);
    let j;
    try {
      j = await api(`${o.base}/make`, { method: "POST", body: { ...o.body(), replace: true } });
    } catch (e) {
      if (my === seq && alive) problem(e.message);
      return;
    }
    answer(j, my);
  }

  return {
    /** The choices changed: make the model again once the typing stops. */
    changed() {
      clearTimeout(wait);
      busy(true);
      wait = setTimeout(make, WAIT_MS);
    },
    /** Make it right away (first open, Enter in the form). */
    now() { clearTimeout(wait); make(); },
    job: () => job,
    destroy() {
      alive = false;
      clearTimeout(wait);
      clearTimeout(pollT);
      view?.destroy();
    },
  };
}
