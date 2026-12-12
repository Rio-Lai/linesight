// Grid Ops kit: light/dark theme. Sets data-theme on <html> ("light" or "dark"), remembers the choice in localStorage
// (key "gridops-kit-theme"), follows the system setting until the viewer picks one, and tells listeners on every change.

const KEY = "gridops-kit-theme";
const listeners = [];

/** The theme in use now: "light" or "dark". */
export function currentTheme() {
  return document.documentElement.dataset.theme === "dark" ? "dark" : "light";
}

/** Set the theme ("light" or "dark"); remember it unless remember is false. */
export function setTheme(theme, remember = true) {
  document.documentElement.dataset.theme = theme === "dark" ? "dark" : "light";
  if (remember) {
    try {
      localStorage.setItem(KEY, theme);
    } catch {}
  }
  for (const fn of listeners) fn(currentTheme());
}

/** Call fn(theme) after every theme change. */
export function onThemeChange(fn) {
  listeners.push(fn);
}

/** Read a CSS custom property, e.g. cssVar("--accent"). */
export function cssVar(name) {
  return getComputedStyle(document.documentElement).getPropertyValue(name).trim();
}

/** Pick the starting theme (stored choice, else the system's) and wire an optional toggle button. */
export function initTheme(button) {
  let stored = null;
  try {
    stored = localStorage.getItem(KEY);
  } catch {}
  const mq = matchMedia("(prefers-color-scheme: dark)");
  setTheme(stored || (mq.matches ? "dark" : "light"), false);
  mq.addEventListener("change", (e) => {
    let s = null;
    try {
      s = localStorage.getItem(KEY);
    } catch {}
    if (!s) setTheme(e.matches ? "dark" : "light", false);
  });
  if (button) {
    const paint = () => {
      const dark = currentTheme() === "dark";
      button.setAttribute("aria-label", dark ? "Switch to light theme" : "Switch to dark theme");
      button.innerHTML = dark
        ? '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M2 12h2M20 12h2M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4"/></svg>'
        : '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M21 12.8A9 9 0 1 1 11.2 3a7 7 0 0 0 9.8 9.8z"/></svg>';
    };
    paint();
    onThemeChange(paint);
    button.addEventListener("click", () => setTheme(currentTheme() === "dark" ? "light" : "dark"));
  }
}
