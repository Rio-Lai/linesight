// Bottom time bar: story clock 03:00 -> 15:00 on 14 Dec, progress, phase pips, peak gust, Follow story toggle.
import { AGENTS, hhmm } from "./panels.js";

export function createTimeBar(el, onFollow) {
  el.innerHTML = `<div class="tb-row"><div class="tb-clock"><b>03:00</b><span>14 Dec</span></div>
    <div class="tb-mid"><div class="tb-track"><i class="tb-fill"></i><i class="tb-dot"></i></div>
    </div>
    <div class="tb-gust"><b>–</b><span>peak gust m/s</span></div>
    <button class="gk-btn on tb-follow" aria-pressed="true">Follow story</button></div>
    <div class="tb-pips">${AGENTS.map((a) => `<span class="a-${a}" data-a="${a}">${a}</span>`).join("")}<span class="a-controller" data-a="controller">approve</span></div>`;
  const q = (s) => el.querySelector(s);
  const clock = q(".tb-clock b"), fill = q(".tb-fill"), dot = q(".tb-dot"), gust = q(".tb-gust b"), btn = q(".tb-follow");
  btn.addEventListener("click", () => onFollow(btn.getAttribute("aria-pressed") !== "true"));
  let lastClock = "";
  return {
    update(t, gustMs) {
      const k = Math.max(0, Math.min(1, t / 90));
      const c = hhmm(t);
      if (c !== lastClock) { clock.textContent = c; lastClock = c; }
      fill.style.width = dot.style.left = `${k * 100}%`;
      gust.textContent = gustMs ? Math.round(gustMs) : "–";
      const ph = 0.5 + 0.5 * Math.sin(performance.now() / 420);
      gust.style.transform = gustMs ? `scale(${1 + 0.1 * ph})` : "";
      gust.style.textShadow = gustMs ? `0 0 ${4 + 14 * ph}px var(--storm)` : "";
    },
    setFollow(on) { btn.classList.toggle("on", on); btn.setAttribute("aria-pressed", String(on)); },
    pip(agent, state) {
      const p = el.querySelector(`.tb-pips [data-a="${agent}"]`);
      if (p) p.dataset.s = state;
    },
    reset() { el.querySelectorAll(".tb-pips span").forEach((p) => delete p.dataset.s); this.update(0, 0); },
  };
}
