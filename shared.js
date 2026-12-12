// Shared by index.html (pair finder) and database.html. build.py inlines this at the top of each page's script.

//#region shared core
const SLOT_NAMES = ["Basic", "Advanced", "Expert", "Master", "Re:Master"];
const SLOT_SHORT = ["BAS", "ADV", "EXP", "MAS", "Re:M"];
const esc = (t) => String(t).replace(/[&<>"']/g, (m) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[m]));

// A level label such as "12+" becomes the number 12.5, so "12" to "13+" is the range 12 to 13.5.
// Utage labels carry a trailing "?" ("12+?"); it is ignored here.
function levelValue(label) {
  const l = String(label).replace(/\?/g, "");
  return parseFloat(l) + (l.endsWith("+") ? 0.5 : 0);
}

// ---- Romaji search -------------------------------------------------------------------------
// Kana (either script) becomes Hepburn romaji, then every spelling variant (si/shi, tu/tsu, hu/fu, zya/ja,
// ou/o, nn/n ...) is folded to one canonical form. The query and the song text go through the same
// folding, so any common way of typing a word finds it.
const KANA = Object.fromEntries(
  ("ア a イ i ウ u エ e オ o カ ka キ ki ク ku ケ ke コ ko ガ ga ギ gi グ gu ゲ ge ゴ go サ sa シ shi ス su セ se ソ so " +
   "ザ za ジ ji ズ zu ゼ ze ゾ zo タ ta チ chi ツ tsu テ te ト to ダ da ヂ ji ヅ zu デ de ド do ナ na ニ ni ヌ nu ネ ne ノ no " +
   "ハ ha ヒ hi フ fu ヘ he ホ ho バ ba ビ bi ブ bu ベ be ボ bo パ pa ピ pi プ pu ペ pe ポ po マ ma ミ mi ム mu メ me モ mo " +
   "ヤ ya ユ yu ヨ yo ラ ra リ ri ル ru レ re ロ ro ワ wa ヲ o ン n ヴ vu ヰ i ヱ e ヵ ka ヶ ke").split(" ")
    .reduce((acc, v, i, arr) => (i % 2 ? acc : acc.concat([[v, arr[i + 1]]])), []));
const SMALL_VOWEL = { "ァ": "a", "ィ": "i", "ゥ": "u", "ェ": "e", "ォ": "o" };
const SMALL_Y = { "ャ": "ya", "ュ": "yu", "ョ": "yo", "ヮ": "wa" };

function toRomaji(input) {
  const tokens = [];           // { r: romaji, kana: true } for kana, { r: char } for anything else
  let doubleNext = false;
  for (let ch of [...input.normalize("NFKC")]) {
    const code = ch.codePointAt(0);
    if (code >= 0x3041 && code <= 0x3096) ch = String.fromCodePoint(code + 0x60);   // hiragana -> katakana
    if (ch === "ッ") { doubleNext = true; continue; }
    if (ch === "ー") continue;                                                    // long vowel: folded later
    const last = tokens[tokens.length - 1];
    if (SMALL_VOWEL[ch] && last && last.kana) {
      const stem = last.r === "u" ? "w" : last.r === "i" ? "y" : last.r.replace(/[aiueo]$/, "");
      last.r = stem + SMALL_VOWEL[ch]; continue;
    }
    if (SMALL_Y[ch] && last && last.kana) {
      last.r = (/i$/.test(last.r) && last.r.length > 1 ? last.r.slice(0, -1) : last.r) + (ch === "ヮ" ? "wa" : SMALL_Y[ch]);
      continue;
    }
    if (KANA[ch]) {
      let r = KANA[ch];
      if (doubleNext && !/^[aiueo]/.test(r)) r = r[0] + r;
      tokens.push({ r, kana: true });
    } else {
      tokens.push({ r: ch });
    }
    doubleNext = false;
  }
  return tokens.map((t) => t.r).join("");
}

function canonRomaji(input) {
  return toRomaji(input).toLowerCase().normalize("NFD").replace(/[̀-ͯ]/g, "").replace(/[^a-z0-9]/g, "")
    .replace(/nn+/g, "n").replace(/m(?=[bmp])/g, "n")                       // shinnbun, shimbun -> shinbun
    .replace(/shy/g, "sh").replace(/chy/g, "ch").replace(/jy/g, "j")          // shya, jya -> sha, ja
    .replace(/ty(?=[aueo])/g, "ch").replace(/sy(?=[aueo])/g, "sh")            // tya, sya -> cha, sha
    .replace(/zy(?=[aueo])/g, "j").replace(/dy(?=[aueo])/g, "j")              // zya, dya -> ja
    .replace(/si/g, "shi").replace(/ti/g, "chi").replace(/zi/g, "ji").replace(/di/g, "ji")
    .replace(/du/g, "zu").replace(/tu/g, "tsu").replace(/(?<![sc])hu/g, "fu")
    .replace(/tch/g, "cch")                                                    // matchi, macchi
    .replace(/ou/g, "o").replace(/([aiueo])\1+/g, "$1");                       // toukyou, tokyo, tookyoo
}

// otoge-db's kana is a sort key: no dakuten, no small kana, small tsu as a full tsu. This folds a canonical
// romaji string the same way, so "zako" and the stored サコ meet in the middle.
function fuzzRomaji(c) {
  return c
    .replace(/([sc]h|[knhmrgbpj])iy(?=[auo])/g, "$1y").replace(/shy/g, "sh").replace(/chy/g, "ch").replace(/jy/g, "j")
    .replace(/j/g, "sh").replace(/z/g, "s").replace(/g/g, "k").replace(/d/g, "t").replace(/[bpf]/g, "h").replace(/v/g, "u")
    .replace(/tsu(?=[b-df-hj-np-tv-z])/g, "").replace(/([b-df-hj-np-tv-z])\1+/g, "$1")
    .replace(/([aiueo])\1+/g, "$1");
}

// Returns a function song -> boolean. Matches plain text first (kanji, English), then romaji.
function makeMatcher(query) {
  const q = query.trim().toLowerCase();
  if (!q) return () => true;
  const c = canonRomaji(q), f = c ? fuzzRomaji(c) : "";
  return (s) => {
    if ((s.t + " " + s.a + " " + (s.e || "")).toLowerCase().includes(q)) return true;   // title, artist, English translation
    if (!c) return false;
    if (!s._keys) s._keys = { exact: canonRomaji(s.t) + "|" + canonRomaji(s.a) + "|" + canonRomaji(s.r || "") + "|" + canonRomaji(s.e || ""), fuzzy: s.k ? fuzzRomaji(canonRomaji(s.k)) : "" };
    // The loose reading match needs a couple of characters, or a query like "zzz" would fold to "s" and match half the library.
    return s._keys.exact.includes(c) || (f.length >= 2 && s._keys.fuzzy.includes(f));
  };
}
//#endregion

//#region shared sorting
// Stable pseudo-random key per song for the "Random" sort: the same seed gives the same order (so typing in the
// search box does not reshuffle), and clicking Shuffle picks a new seed.
function strHash(str) {
  let h = 2166136261;
  for (let i = 0; i < str.length; i++) h = Math.imul(h ^ str.charCodeAt(i), 16777619);
  return h >>> 0;
}
function randKey(s, seed) {
  if (s._h == null) s._h = strHash(s.t + "|" + s.a);
  let x = (s._h ^ seed) >>> 0;
  x = Math.imul(x ^ (x >>> 16), 2246822507); x = Math.imul(x ^ (x >>> 13), 3266489909); x ^= x >>> 16;
  return x >>> 0;
}
// list: [{ s: song, ... }]. spec: { key(m, ctx) -> number|string|null, text?, random? }. Items with no key always go last.
function sortItems(list, spec, ctx, desc, seed) {
  const byTitle = (x, y) => x.s.t.localeCompare(y.s.t);
  for (const m of list) m.key = spec.random ? randKey(m.s, seed) : spec.key(m, ctx);
  const sign = spec.random || !desc ? 1 : -1;
  return list.sort((x, y) => {
    const a = x.key, b = y.key;
    if (a == null || b == null) return a == null && b == null ? byTitle(x, y) : a == null ? 1 : -1;
    const c = spec.text ? a.localeCompare(b) : a - b;
    return c ? c * sign : byTitle(x, y);
  });
}
//#endregion

//#region shared page helpers (DOM)
const $ = (id) => document.getElementById(id);

function versionIndexer(data) {
  return (code) => data.versionStarts.reduce((idx, start, i) => (code >= start ? i : idx), 0);
}

function versionNamer(data) {
  return (code) => {
    let idx = 0;
    data.versionStarts.forEach((start, i) => { if (code >= start) idx = i; });
    return data.versions[idx];
  };
}

// "New" songs: the region's current game version and the one before it, plus anything newer. The current version is
// the latest one with a real batch of songs (at least minBatch) in that region, so a single early-released song from
// the next version does not move it. versionIdxs: the game-version index of every song in the region.
// Returns { latest, from }: a song is new when its version index is >= from.
function newVersionRange(versionIdxs, minBatch = 10) {
  const count = {};
  for (const v of versionIdxs) count[v] = (count[v] || 0) + 1;
  const latest = Math.max(0, ...Object.keys(count).map(Number).filter((v) => count[v] >= minBatch));
  return { latest, from: Math.max(0, latest - 1) };
}
// "CiRCLE PLUS, CiRCLE": the version names a range stands for, newest first.
const newVersionNames = (names, r) => [r.latest, r.from].filter((v, i, a) => a.indexOf(v) === i).map((i) => names[i]).join(", ");

function jacketHTML(s, atlas) {
  return `<div class="jacket" style="--cols:${atlas.cols};--c:${s.j % atlas.cols};--r:${Math.floor(s.j / atlas.cols)}" role="img" aria-label="Jacket"></div>`;
}

// Titles with a romaji or English reading get a popover; plain English titles stay plain.
function titleHTML(s) {
  return s.r || s.e
    ? `<div class="tt"><h3><button type="button" class="tbtn" aria-expanded="false">${esc(s.t)}</button></h3><div class="reading">` +
      (s.r ? `<span class="lab">Romaji</span><span class="val">${esc(s.r)}</span>` : "") +
      (s.e ? `<span class="lab">English</span><span class="val">${esc(s.e)}</span>` : "") + `</div></div>`
    : `<h3>${esc(s.t)}</h3>`;
}

// Tap or click a title to pin its popover; tap anywhere else (or press Escape) to close it.
function initPopovers() {
  const closeTitles = (except) => document.querySelectorAll(".tt.open").forEach((el) => {
    if (el !== except) { el.classList.remove("open"); el.querySelector(".tbtn").setAttribute("aria-expanded", "false"); }
  });
  document.addEventListener("click", (e) => {
    const btn = e.target.closest && e.target.closest(".tbtn");
    const tt = btn ? btn.closest(".tt") : null;
    closeTitles(tt);
    if (tt) { const open = tt.classList.toggle("open"); btn.setAttribute("aria-expanded", String(open)); }
  });
  document.addEventListener("keydown", (e) => { if (e.key === "Escape") closeTitles(null); });
}

// The settings pop-out at the top right of the page: for now just the accent colour. The colour logic lives in
// accent.js (loaded in the <head>); this builds the panel and talks to window.MaimaiAccent.
function initSettings() {
  const A = window.MaimaiAccent, host = document.querySelector(".nav");
  if (!A || !host) return;
  const wrap = document.createElement("div");
  wrap.className = "settings";
  const swatches = A.PRESETS.map((p) =>
    `<button type="button" class="swatch" data-hex="${p.hex || ""}" aria-label="${p.name}${p.hex ? "" : " (default)"}" aria-pressed="false" title="${p.name}" style="background:${p.hex || "#0b8b8b"}"></button>`).join("");
  wrap.innerHTML = `
    <button type="button" class="sbtn" aria-expanded="false" aria-controls="spanel" aria-label="Settings">${SVG('<path d="M4 6h9M19 6h1M4 12h3M13 12h7M4 18h11M21 18h-0"/><circle cx="16" cy="6" r="2.2"/><circle cx="10" cy="12" r="2.2"/><circle cx="18" cy="18" r="2.2"/>')}<span class="stext">Settings</span>${SVG('<path d="M6 9l6 6 6-6"/>').replace('width="20" height="20"', 'width="16" height="16" class="chev"')}</button>
    <div class="spanel" id="spanel" role="dialog" aria-label="Settings" hidden>
      <h2>Settings</h2>
      <div>
        <span class="slabel" id="accLbl">Accent color</span>
        <div class="swatches" role="group" aria-labelledby="accLbl">${swatches}</div>
        <div class="scustom">
          <input type="color" id="accCustom" aria-label="Pick any color" value="#0b8b8b">
          <label for="accCustom">Any color</label>
          <button type="button" class="mini" id="accReset">Reset</button>
        </div>
      </div>
    </div>`;
  host.appendChild(wrap);

  const btn = wrap.querySelector(".sbtn"), panel = wrap.querySelector(".spanel"), custom = wrap.querySelector("#accCustom");
  const paint = () => {
    const cur = A.get();
    wrap.querySelectorAll(".swatch").forEach((s) => s.setAttribute("aria-pressed", String((s.dataset.hex || null) === cur)));
    custom.classList.toggle("on", !!cur && !A.PRESETS.some((p) => p.hex === cur));
    if (cur) custom.value = cur;
  };
  const setOpen = (open) => {
    panel.hidden = !open; wrap.classList.toggle("open", open); btn.setAttribute("aria-expanded", String(open));
  };
  btn.addEventListener("click", () => setOpen(panel.hidden));
  document.addEventListener("click", (e) => { if (!panel.hidden && !wrap.contains(e.target)) setOpen(false); });
  document.addEventListener("keydown", (e) => { if (e.key === "Escape" && !panel.hidden) { setOpen(false); btn.focus(); } });
  wrap.querySelectorAll(".swatch").forEach((s) => s.addEventListener("click", () => { A.set(s.dataset.hex || null); paint(); }));
  custom.addEventListener("input", () => { A.set(custom.value); paint(); });
  wrap.querySelector("#accReset").addEventListener("click", () => { A.set(null); paint(); });
  paint();
}

// Floating "back to top" button for long result lists on a phone.
function initBackToTop() {
  const b = document.createElement("button");
  b.type = "button"; b.className = "totop"; b.setAttribute("aria-label", "Back to top"); b.textContent = "↑";
  b.addEventListener("click", () => window.scrollTo({ top: 0, behavior: "smooth" }));
  document.body.appendChild(b);
  const onScroll = () => b.classList.toggle("on", window.scrollY > window.innerHeight * 1.2);
  window.addEventListener("scroll", onScroll, { passive: true });
  onScroll();
}

// The sort-order button: an arrow for ascending or descending, or a shuffle icon when the sort is Random.
const SVG = (d) => `<svg viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${d}</svg>`;
const ICONS = {
  down: SVG('<path d="M12 5v14M6 13l6 6 6-6"/>'),
  up: SVG('<path d="M12 19V5M6 11l6-6 6 6"/>'),
  dice: SVG('<rect x="3.5" y="3.5" width="17" height="17" rx="4"/><circle cx="8.5" cy="8.5" r="1.1" fill="currentColor"/><circle cx="15.5" cy="8.5" r="1.1" fill="currentColor"/><circle cx="12" cy="12" r="1.1" fill="currentColor"/><circle cx="8.5" cy="15.5" r="1.1" fill="currentColor"/><circle cx="15.5" cy="15.5" r="1.1" fill="currentColor"/>'),
  shuffle: SVG('<path d="M3 7h3.5c2 0 3.2 1 4.3 2.7l2.4 3.6c1.1 1.7 2.3 2.7 4.3 2.7H21M3 17h3.5c2 0 3.2-1 4.3-2.7M13.2 8.7c1.1-1.7 2.3-2.7 4.3-2.7H21M18 3l3 3-3 3M18 15l3 3-3 3"/>'),
};
// spec: the SORTS entry. desc: current direction.
function paintSortButton(btn, spec, desc) {
  const label = spec.random ? "Shuffle again" : `Sort order: ${spec.dir[desc ? 0 : 1].toLowerCase()}. Click to reverse`;
  btn.innerHTML = spec.random ? ICONS.shuffle : desc ? ICONS.down : ICONS.up;
  btn.setAttribute("aria-label", label);
  btn.title = spec.random ? "Shuffle again" : `${spec.dir[desc ? 0 : 1]} (click to reverse)`;
}

const MOBILE = window.matchMedia ? window.matchMedia("(max-width: 720px)") : { matches: false, addEventListener() {} };
//#endregion
