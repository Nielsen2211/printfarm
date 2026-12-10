// A quick fade when you go to another page (polish, 2026-12-10; class pm-enter on <main>, styles in polish.css).
// Live redraws don't call this, so nothing moves while you look at a page.
// Nothing happens when the system asks for reduced motion.
const calm = () => matchMedia("(prefers-reduced-motion: reduce)").matches;

export function pageEnter(main) {
  if (calm()) return;
  main.classList.remove("pm-enter");
  void main.offsetWidth;  // restart the animation
  main.classList.add("pm-enter");
  clearTimeout(main._pmT);
  main._pmT = setTimeout(() => main.classList.remove("pm-enter"), 300);
}
