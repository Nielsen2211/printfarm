// Small motion on a page change (premium polish, 2026-12-10): the new page slides in softly
// (class pm-enter on <main>, styles in polish.css) and whole numbers in KPI tiles count up.
// Live redraws don't call this, so nothing moves while you look at a page.
// Nothing happens when the system asks for reduced motion.
const calm = () => matchMedia("(prefers-reduced-motion: reduce)").matches;

export function pageEnter(main) {
  if (calm()) return;
  main.classList.remove("pm-enter");
  void main.offsetWidth;  // restart the animation
  main.classList.add("pm-enter");
  clearTimeout(main._pmT);
  main._pmT = setTimeout(() => main.classList.remove("pm-enter"), 600);
  requestAnimationFrame(() => countUp(main));
}

function countUp(root) {
  for (const v of root.querySelectorAll(".stat .v, .kpi .v")) {
    const node = v.firstChild;
    if (node?.nodeType !== 3) continue;
    const m = node.textContent.match(/^(\s*)(\d{1,5})(\s*)$/);
    if (!m || +m[2] < 2) continue;
    const end = +m[2], t0 = performance.now(), ms = 650;
    const step = (now) => {
      if (!node.isConnected) return;
      const k = Math.min(1, (now - t0) / ms), e = 1 - Math.pow(1 - k, 3);
      node.textContent = m[1] + Math.round(end * e) + m[3];
      if (k < 1) requestAnimationFrame(step);
    };
    requestAnimationFrame(step);
  }
}
