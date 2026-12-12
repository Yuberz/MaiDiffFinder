// Accent colour. build.py inlines this into the <head> of both pages, right after the stylesheet, so a saved colour
// is applied before the first paint (no flash of the default teal). The settings panel in shared.js drives it.
//
// The accent is used as a background with --accent-ink text on it, and as text on the page surface (--accent-text).
// A colour picked by the user is therefore fitted separately for the light and the dark theme for that text:
// darkened or lightened until it is readable on that theme's surface.
(function () {
  "use strict";
  const KEY = "maimai-accent";
  const SURFACE = { light: "#ffffff", dark: "#152131" };    // what accent-coloured text sits on
  const INK = { light: "#ffffff", dark: "#0b1220" };         // the two choices for text on an accent background
  const MIN_TEXT_CONTRAST = 4.5;
  const PRESETS = [
    { name: "Teal", hex: null },                             // the built-in colours, nothing overridden
    { name: "Blue", hex: "#2f6fe4" },
    { name: "Indigo", hex: "#5b5bd6" },
    { name: "Purple", hex: "#8e44d6" },
    { name: "Pink", hex: "#e0457b" },
    { name: "Red", hex: "#d63a30" },
    { name: "Yellow", hex: "#f2c200" },
    { name: "Orange", hex: "#e67e22" },
    { name: "Green", hex: "#2fb560" },
  ];

  const isHex = (v) => typeof v === "string" && /^#[0-9a-f]{6}$/i.test(v);
  const toRgb = (h) => [1, 3, 5].map((i) => parseInt(h.slice(i, i + 2), 16));
  const toHex = (rgb) => "#" + rgb.map((v) => Math.round(Math.max(0, Math.min(255, v))).toString(16).padStart(2, "0")).join("");

  function toHsl([r, g, b]) {
    r /= 255; g /= 255; b /= 255;
    const max = Math.max(r, g, b), min = Math.min(r, g, b), l = (max + min) / 2, d = max - min;
    if (!d) return [0, 0, l];
    const s = l > 0.5 ? d / (2 - max - min) : d / (max + min);
    const h = max === r ? (g - b) / d + (g < b ? 6 : 0) : max === g ? (b - r) / d + 2 : (r - g) / d + 4;
    return [h * 60, s, l];
  }
  function fromHsl([h, s, l]) {
    const k = (n) => (n + h / 30) % 12, a = s * Math.min(l, 1 - l);
    const f = (n) => l - a * Math.max(-1, Math.min(k(n) - 3, Math.min(9 - k(n), 1)));
    return [f(0) * 255, f(8) * 255, f(4) * 255];
  }
  function luminance(rgb) {
    const [r, g, b] = rgb.map((v) => { v /= 255; return v <= 0.03928 ? v / 12.92 : Math.pow((v + 0.055) / 1.055, 2.4); });
    return 0.2126 * r + 0.7152 * g + 0.0722 * b;
  }
  function contrast(a, b) {
    const x = luminance(toRgb(a)), y = luminance(toRgb(b));
    return (Math.max(x, y) + 0.05) / (Math.min(x, y) + 0.05);
  }

  // The colour as it will be used on one theme: keeps hue and saturation, moves lightness until it is readable text there.
  function fit(hex, mode) {
    const [h, s, l0] = toHsl(toRgb(hex));
    const dir = mode === "light" ? -1 : 1;
    let l = l0, out = hex;
    for (let i = 0; i < 100 && contrast(out, SURFACE[mode]) < MIN_TEXT_CONTRAST; i++) {
      l = Math.max(0, Math.min(1, l + dir * 0.01));
      out = toHex(fromHsl([h, s, l]));
    }
    return out;
  }
  const inkFor = (hex) => (contrast(hex, "#ffffff") >= contrast(hex, "#0b1220") ? "#ffffff" : "#0b1220");

  function cssFor(hex) {
    // Fills (buttons, chosen chips) keep the colour as picked, with black or white text, whichever reads better on it.
    // Text in the accent colour on the page surface uses the fitted shade instead, so a pale yellow stays a yellow button
    // while its text accents turn dark gold.
    const vars = (mode) => { const c = fit(hex, mode); return `--accent:${hex};--accent-ink:${inkFor(hex)};--accent-text:${c};--focus:${c};`; };
    // same selectors as shared.css, so these win by coming later at equal specificity
    return `:root{${vars("light")}}` +
      `@media (prefers-color-scheme: dark){:root:not([data-theme="light"]){${vars("dark")}}}` +
      `:root[data-theme="dark"]{${vars("dark")}}`;
  }

  function apply(hex) {
    let el = document.getElementById("accent-style");
    if (!isHex(hex)) { if (el) el.remove(); return; }
    if (!el) { el = document.createElement("style"); el.id = "accent-style"; document.head.appendChild(el); }
    el.textContent = cssFor(hex);
  }
  function load() {
    try { const v = localStorage.getItem(KEY); return isHex(v) ? v.toLowerCase() : null; } catch (e) { return null; }
  }
  function save(hex) {
    try { if (hex) localStorage.setItem(KEY, hex); else localStorage.removeItem(KEY); } catch (e) { /* private window: just not remembered */ }
  }

  let current = load();
  apply(current);
  window.MaimaiAccent = {
    PRESETS,
    get: () => current,
    set(hex) { current = isHex(hex) ? hex.toLowerCase() : null; apply(current); save(current); return current; },
  };
})();
