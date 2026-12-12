// Label de-clutter: every ~250 ms hide any visible map label whose screen rect overlaps a higher-priority one.
// Priority: selected / at-risk / in play / findings > hubs > everything else (substation kind breaks ties).
export function createDeclutter(labelBox) {
  const pr = (e) => {
    const c = e.classList;
    if (c.contains("sel") || c.contains("play")) return 0;
    if (c.contains("sd-find")) return 1;
    if (c.contains("sd-hub") || c.contains("sd-sortie")) return 2;
    if (c.contains("gsp")) return 3;
    if (c.contains("bsp")) return 4;
    return 5;
  };
  let acc = 0;
  function run() {
    const els = [...labelBox.children].filter((e) => e.style.display !== "none" && getComputedStyle(e).visibility !== "hidden");
    els.sort((a, b) => pr(a) - pr(b));
    // panels and map controls count as already placed, so labels never peek out beside or under them
    const placed = [...document.querySelectorAll(".gk-panel, .sd-mapctl, .sd-timebar")]
      .map((o) => o.getBoundingClientRect()).filter((r) => r.width > 40 && r.right > 0 && r.left < innerWidth);
    for (const e of els) {
      e.classList.remove("sd-skip"); // measure unhidden
      const r = e.getBoundingClientRect();
      const hit = placed.some((p) => r.left < p.right + 8 && r.right > p.left - 8 && r.top < p.bottom + 5 && r.bottom > p.top - 5);
      e.classList.toggle("sd-skip", hit);
      if (!hit) placed.push(r);
    }
  }
  return { run, tick(dt) { if ((acc += dt) > 0.25) { acc = 0; run(); } } };
}
