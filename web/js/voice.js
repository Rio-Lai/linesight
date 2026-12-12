// Voice cues for presenter mode: Chrome's Web Speech API listens, a cue phrase for the NEXT story phase = Step.
// No LLM, no network service of ours. Off by default.
export const PHASES = ["storm", "watch", "risk", "risk_top", "mission", "findings", "restore", "dispatch", "plans"];
// Cue phrases per phase (lower-case, punctuation stripped): spoken in the narration line that introduces the phase.
export const CUES = {
  storm: ["a storm is forecast", "cross a distribution network", "built like a real one"],
  watch: ["the watch agent", "reads the storm's track", "overhead lines in its path"],
  risk: ["the risk agent", "heart of it", "walks the graph"],
  risk_top: ["every risk comes with", "the path that justifies it", "already in alarm"],
  mission: ["the mission agent", "plans drone sorties", "battery budget"],
  findings: ["the drones report back", "report back", "a tree in the line"],
  restore: ["the restore agent", "back feed routes", "backfeed routes"],
  dispatch: ["dispatch sends", "the nearest crews", "spare parts"],
  plans: ["now it's your call", "your call", "own branch of the graph"],
};
const norm = (s) => String(s).toLowerCase().replace(/[’‘]/g, "'").replace(/[^a-z0-9']+/g, " ").replace(/\s+/g, " ").trim();

export function createVoice({ btn, step, toast }) {
  const getSR = () => window.SpeechRecognition || window.webkitSpeechRecognition;
  const ind = document.createElement("div");
  ind.className = "sd-voice"; ind.hidden = true; ind.innerHTML = `<i></i><span>listening…</span>`;
  document.body.appendChild(ind);
  let on = false, rec = null, cur = -1, base = 0, lastAdv = 0;
  const cueSets = PHASES.map((p) => CUES[p].map(norm));
  function advanceIfCue(full) {
    const buf = norm(full.slice(base));
    ind.lastChild.textContent = buf.split(" ").slice(-6).join(" ") || "listening…";
    const next = cur + 1;
    if (next >= PHASES.length || performance.now() - lastAdv < 1500) return;
    if (cueSets[next].some((c) => buf.includes(c))) {
      lastAdv = performance.now(); base = full.length; step();
    }
  }
  function start() {
    const SR = getSR(); rec = new SR(); rec.continuous = true; rec.interimResults = true; rec.lang = "en-GB";
    rec.onresult = (e) => { let t = ""; for (let i = 0; i < e.results.length; i++) t += e.results[i][0].transcript + " "; advanceIfCue(t); };
    rec.onend = () => { base = 0; if (on) { try { start(); } catch { /* already running */ } } };
    rec.onerror = (e) => { if (e.error === "not-allowed" || e.error === "service-not-allowed") { toast("Microphone blocked: Voice off"); set(false); } };
    rec.start();
  }
  function set(v) {
    if (v && !getSR()) { toast("Voice needs Chrome's speech recognition; not available here"); return; }
    on = v; btn.setAttribute("aria-pressed", String(v)); btn.classList.toggle("on", v); ind.hidden = !v;
    if (v) { base = 0; try { start(); } catch (e) { toast("Voice could not start"); on = false; btn.classList.remove("on"); ind.hidden = true; } }
    else if (rec) { const r = rec; rec = null; r.onend = null; try { r.abort(); } catch { /* ignore */ } }
  }
  btn.addEventListener("click", () => set(!on));
  return { onPhase(ph) { const i = PHASES.indexOf(ph); if (i >= 0) { cur = i; base = 0; lastAdv = performance.now(); } }, reset() { cur = -1; }, isOn: () => on };
}
