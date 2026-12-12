// Grid Ops kit: generic UI panels (plain DOM, no framework). A side panel with tabs, a grouped list, a card, a time bar
// (play/pause and speeds), a small legend and a toast. Styles are in theme.css (classes gk-*).

const esc = (s) =>
  String(s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
export { esc };

/**
 * A side panel with tabs. side: "left" or "right"; tabs: [{id, label}]. Returns {el, pane(id), show(id), current()}.
 * Each pane is an element you fill; only one shows at a time; arrow keys move between tabs.
 */
export function createTabPanel(parent, side, tabs, onShow) {
  const el = document.createElement("aside");
  el.className = `gk-panel ${side}`;
  const bar = document.createElement("div");
  bar.className = "gk-tabs";
  bar.setAttribute("role", "tablist");
  el.appendChild(bar);
  const panes = {},
    btns = {};
  let cur = null;
  for (const t of tabs) {
    const b = document.createElement("button");
    b.className = "gk-tab";
    b.id = `tab-${side}-${t.id}`;
    b.setAttribute("role", "tab");
    b.textContent = t.label;
    b.addEventListener("click", () => show(t.id));
    b.addEventListener("keydown", (e) => {
      const i = tabs.findIndex((x) => x.id === cur);
      if (e.key === "ArrowRight" || e.key === "ArrowLeft") {
        const j = (i + (e.key === "ArrowRight" ? 1 : tabs.length - 1)) % tabs.length;
        show(tabs[j].id);
        btns[tabs[j].id].focus();
        e.preventDefault();
      }
    });
    bar.appendChild(b);
    const p = document.createElement("div");
    p.className = "gk-pane";
    p.id = `pane-${side}-${t.id}`;
    p.setAttribute("role", "tabpanel");
    p.setAttribute("aria-labelledby", b.id);
    el.appendChild(p);
    panes[t.id] = p;
    btns[t.id] = b;
  }
  function show(id) {
    cur = id;
    for (const t of tabs) {
      const on = t.id === id;
      btns[t.id].setAttribute("aria-selected", String(on));
      btns[t.id].tabIndex = on ? 0 : -1;
      panes[t.id].hidden = !on;
    }
    if (onShow) onShow(id);
  }
  parent.appendChild(el);
  show(tabs[0].id);
  return { el, pane: (id) => panes[id], show, current: () => cur };
}

/**
 * A grouped list: items grouped by groupOf(item), each group a collapsible header with its count.
 * o: {groupOf, label(item), sub(item), dot(item) -> CSS colour, onPick(item), open: [group keys open at first]}.
 * Returns {render(items), select(item)}.
 */
export function createGroupedList(el, o) {
  const open = new Set(o.open ?? []);
  let items = [],
    selected = null;
  function render(list = items) {
    items = list;
    const groups = new Map();
    for (const it of items) {
      const g = o.groupOf(it);
      if (!groups.has(g)) groups.set(g, []);
      groups.get(g).push(it);
    }
    if (groups.size === 1) open.add([...groups.keys()][0]);
    el.innerHTML = "";
    for (const [g, rows] of groups) {
      const box = document.createElement("div");
      box.className = "gk-group";
      const h = document.createElement("button");
      h.className = "gk-ghead";
      h.setAttribute("aria-expanded", String(open.has(g)));
      h.innerHTML = `<span class="t">${esc(g)}</span><span>${rows.length}</span>`;
      h.addEventListener("click", () => {
        open.has(g) ? open.delete(g) : open.add(g);
        render();
      });
      box.appendChild(h);
      if (open.has(g)) {
        const ul = document.createElement("ul");
        ul.className = "gk-rows";
        for (const it of rows) {
          const li = document.createElement("li");
          const b = document.createElement("button");
          b.className = "gk-row" + (it === selected ? " on" : "");
          const dot = o.dot ? `<span class="gk-dot" style="background:${o.dot(it)}"></span>` : "";
          b.innerHTML = `${dot}<span class="grow">${esc(o.label(it))}</span><span class="sub">${esc(o.sub ? o.sub(it) : "")}</span>`;
          b.addEventListener("click", () => {
            selected = it;
            render();
            if (o.onPick) o.onPick(it);
          });
          li.appendChild(b);
          ul.appendChild(li);
        }
        box.appendChild(ul);
      }
      el.appendChild(box);
    }
  }
  return {
    render,
    select(it) {
      selected = it;
      render();
    },
  };
}

/** A card: {kicker, title, rows: [[label, value]], tags: [{text, cls}]}. Returns the element; call again to update. */
export function renderCard(el, c) {
  const tags = (c.tags ?? []).map((t) => `<span class="gk-tag ${t.cls ?? ""}">${esc(t.text)}</span>`).join(" ");
  const rows = (c.rows ?? []).map(([k, v]) => `<dt>${esc(k)}</dt><dd>${esc(v)}</dd>`).join("");
  el.classList.add("gk-card");
  el.innerHTML =
    (c.kicker ? `<p class="gk-k">${esc(c.kicker)}</p>` : "") +
    (c.title ? `<h3>${esc(c.title)}</h3>` : "") +
    (tags ? `<p>${tags}</p>` : "") +
    (rows ? `<dl class="gk-kv">${rows}</dl>` : "");
  return el;
}

/**
 * The time bar: play/pause, speed buttons and a clock. o: {speeds: [1, 2, 4, 8], speed, playing, onChange({playing, speed})}.
 * Returns {el, setClock(text), setPhase(text), state(), toggle()}. Space toggles play/pause.
 */
export function createTimeBar(parent, o = {}) {
  const speeds = o.speeds ?? [1, 2, 4, 8];
  const st = { playing: o.playing ?? true, speed: o.speed ?? speeds[0] };
  const el = document.createElement("div");
  el.className = "gk-timebar";
  el.innerHTML = `<button class="gk-btn icon" data-play aria-label="Pause"></button>
    <span class="gk-seg">${speeds.map((s) => `<button class="gk-btn" data-speed="${s}">${s}x</button>`).join("")}</span>
    <span class="clock">0:00</span><span class="phase"></span>`;
  const play = el.querySelector("[data-play]");
  const paint = () => {
    play.setAttribute("aria-label", st.playing ? "Pause" : "Play");
    play.innerHTML = st.playing
      ? '<svg viewBox="0 0 24 24" fill="currentColor"><rect x="6" y="5" width="4" height="14"/><rect x="14" y="5" width="4" height="14"/></svg>'
      : '<svg viewBox="0 0 24 24" fill="currentColor"><path d="M7 5l12 7-12 7z"/></svg>';
    for (const b of el.querySelectorAll("[data-speed]")) b.classList.toggle("on", Number(b.dataset.speed) === st.speed);
  };
  const emit = () => {
    paint();
    if (o.onChange) o.onChange({ ...st });
  };
  play.addEventListener("click", () => {
    st.playing = !st.playing;
    emit();
  });
  for (const b of el.querySelectorAll("[data-speed]"))
    b.addEventListener("click", () => {
      st.speed = Number(b.dataset.speed);
      emit();
    });
  addEventListener("keydown", (e) => {
    if (e.code === "Space" && !/INPUT|TEXTAREA|BUTTON/.test(document.activeElement?.tagName ?? "")) {
      e.preventDefault();
      st.playing = !st.playing;
      emit();
    }
  });
  paint();
  parent.appendChild(el);
  return {
    el,
    setClock: (t) => (el.querySelector(".clock").textContent = t),
    setPhase: (t) => (el.querySelector(".phase").textContent = t),
    state: () => ({ ...st }),
    toggle: () => {
      st.playing = !st.playing;
      emit();
    },
  };
}

/** A small legend: items [{label, color: CSS colour, kind: "line" | "dot" | "dash"}], collapsible by its header. */
export function renderLegend(el, items, title = "Legend") {
  el.classList.add("gk-legend");
  el.innerHTML = `<button class="h" aria-expanded="true">${esc(title)} ▾</button><ul>${items
    .map((i) => {
      const k = i.kind ?? "line";
      const st = k === "dot" ? `background:${i.color}` : `border-top-color:${i.color}`;
      return `<li><span class="sw ${k === "line" ? "" : k}" style="${st}"></span>${esc(i.label)}</li>`;
    })
    .join("")}</ul>`;
  const h = el.querySelector(".h"),
    ul = el.querySelector("ul");
  h.addEventListener("click", () => {
    ul.hidden = !ul.hidden;
    h.setAttribute("aria-expanded", String(!ul.hidden));
    h.textContent = `${title} ${ul.hidden ? "▸" : "▾"}`;
  });
  return el;
}

let toastEl = null,
  toastTimer = 0;
/** Show a short message at the bottom of the page for ms milliseconds. */
export function toast(msg, ms = 2400) {
  if (!toastEl) {
    toastEl = document.createElement("div");
    toastEl.className = "gk-toast";
    toastEl.setAttribute("role", "status");
    document.body.appendChild(toastEl);
  }
  toastEl.textContent = msg;
  toastEl.classList.add("show");
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => toastEl.classList.remove("show"), ms);
}
