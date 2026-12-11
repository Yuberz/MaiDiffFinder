#!/usr/bin/env python3
"""Build the maimai Pair Finder site from a clone of zvuc/otoge-db.

Usage:
    pip install pillow pykakasi
    python3 build.py                  # fetches the newest otoge-db into ./otoge-db first (needs git), then builds
    python3 build.py PATH --update    # use your own otoge-db clone's 'maimai' folder; --update runs git pull in it first
    python3 build.py PATH             # use that folder exactly as it is
    python3 build.py --why=TITLE      # explain where a song comes from, and why it is (not) on a region's list; writes nothing
    Add --no-scrape to skip the official-site scraper (fetch_intl.py), which otherwise runs on every build.

translations.txt holds the romaji and English titles shown when you hover or tap a title.
Format: 'title || romaji || english', one per line. Edit it and rebuild to fix a translation.
The English titles are unofficial. Kana-only titles without a romaji entry get one from pykakasi.
Titles missing from translations.txt are appended on build (romaji pre-filled for kana-only
titles); fill in the English column and rebuild.

Output (next to build.py, overwriting any existing files):
    usa-hidden-songs.json  cached copy of zetaraku's list of songs missing from the USA version (see below)
    index.html     the pair finder, with the slim song data inlined
    database.html  the database page, with the full song data inlined (every chart, notes, designers, dates ...)
    jackets.webp   one sprite sheet holding every jacket as a small thumbnail, shared by both pages

The USA region is the International data minus a hand-kept list of titles that the USA release does not have.
build.py downloads that list from zetaraku/arcade-songs-fetch every run and keeps a copy next to itself; if the
download fails it uses the copy.

Both pages are built from template.html / template-database.html plus shared.css and shared.js,
which are inlined so each page is a single self-contained file.

Where the data comes from, newest wins:
  * otoge-db: every song and chart. Its International availability comes from a hand-edited wiki and can lag.
  * zetaraku's arcade-songs data: adds the songs it lists on International that otoge-db does not, and fills
    designers, note counts and constants (see below).
  * region-overrides.json: your own list, for songs neither source has caught up on yet.
"""
import collections
import json
import time
import math
import re
import sys
import urllib.request
from pathlib import Path

from PIL import Image

ZETARAKU_URL = "https://dp4p6x0xfi5o9.cloudfront.net/maimai/data.json"   # zetaraku's published arcade-songs data
USA_HIDDEN_URL = "https://raw.githubusercontent.com/zetaraku/arcade-songs-fetch/master/data/maimai/usa-hidden-songs.json"

HERE = Path(__file__).resolve().parent

_T0 = time.time()
_LAST = [""]


def say(msg: str = "") -> None:
    """A progress line with the seconds since the build started, flushed immediately (so a slow step is visible)."""
    _LAST[0] = msg
    print(f"[{time.time() - _T0:6.1f}s] {msg}", flush=True)
THUMB = 96          # px per jacket inside the sprite sheet
WEBP_QUALITY = 72

# Chart slots in the order the page uses them.
STD_KEYS = ["lev_bas", "lev_adv", "lev_exp", "lev_mas", "lev_remas"]
DX_KEYS = ["dx_lev_bas", "dx_lev_adv", "dx_lev_exp", "dx_lev_mas", "dx_lev_remas"]

# From otoge-db's own table config (src/js/maimai.table-config.js).
VERSION_NAMES = [
    (10000, "maimai"), (11000, "maimai PLUS"), (12000, "GreeN"),
    (13000, "GreeN PLUS"), (14000, "ORANGE"), (15000, "ORANGE PLUS"),
    (16000, "PiNK"), (17000, "PiNK PLUS"), (18000, "MURASAKi"),
    (18500, "MURASAKi PLUS"), (19000, "MiLK"), (19500, "MiLK PLUS"),
    (19900, "FiNALE"), (20000, "でらっくす"), (20500, "でらっくす PLUS"),
    (21000, "Splash"), (21500, "Splash PLUS"), (22000, "UNiVERSE"),
    (22500, "UNiVERSE PLUS"), (23000, "FESTiVAL"), (23500, "FESTiVAL PLUS"),
    (24000, "BUDDiES"), (24500, "BUDDiES PLUS"), (25000, "PRiSM"),
    (25500, "PRiSM PLUS"), (26000, "CiRCLE"), (26500, "CiRCLE PLUS"),
    (27000, "MAGiCAL"),
]


# Genre order and English names. Keys are otoge-db's catcode values (order follows otoge-db's own genre list).
GENRES = [
    ("POPS＆アニメ", "POPS & Anime"), ("niconico＆ボーカロイド", "niconico & VOCALOID"),
    ("東方Project", "Touhou Project"), ("ゲーム＆バラエティ", "Game & Variety"),
    ("maimai", "maimai"), ("オンゲキ＆CHUNITHM", "ONGEKI & CHUNITHM"), ("宴会場", "Utage"),
]
NOTE_SUFFIXES = ["", "_tap", "_hold", "_slide", "_touch", "_break"]   # total, then the five note types

# Flag bits for database songs ("f")
F_KEY_JP, F_KEY_INTL, F_BUDDY, F_LONG = 1, 2, 4, 8


def load_usa_hidden(cache: Path):
    """Titles that exist on the International version but not on the USA one (zetaraku's list).
    Downloaded fresh each build and cached next to build.py; the cache is used if the download fails."""
    def parse(text):
        titles = json.loads(text)
        if not (isinstance(titles, list) and titles and all(isinstance(x, str) for x in titles)):
            raise ValueError("expected a non-empty JSON list of titles")
        return set(titles)
    try:
        say("USA hidden-songs list: downloading from zetaraku/arcade-songs-fetch ...")
        with urllib.request.urlopen(USA_HIDDEN_URL, timeout=30) as resp:
            text = resp.read().decode("utf-8")
        hidden = parse(text)
        if not cache.exists() or cache.read_text(encoding="utf-8") != text:
            cache.write_text(text, encoding="utf-8")
        say(f"usa-hidden-songs.json: downloaded, {len(hidden)} titles")
        return hidden
    except Exception as e:
        if cache.exists():
            say(f"warning: could not download the USA hidden-songs list ({e}); using the cached copy")
            return parse(cache.read_text(encoding="utf-8"))
        sys.exit(f"Could not download the USA hidden-songs list ({e}) and there is no cached usa-hidden-songs.json.\n"
                 f"Download {USA_HIDDEN_URL} next to build.py and run again.")


# --- zetaraku/arcade-songs gap filler -------------------------------------------------------------------------
# otoge-db stays the source of truth. zetaraku's published data.json is only used to fill what otoge-db leaves
# empty: chart designers, note counts and internal-level constants. It never replaces a value otoge-db has.
# The download is reduced to a small cache (zetaraku-extra.json) that is used when the download fails; with
# neither, the build simply continues with otoge-db alone. Set MAIMAI_ZETARAKU_FILE to a local data.json to
# build offline.
_ZR_TYPES = {"std": 0, "dx": 1}
_ZR_SLOTS = {"basic": 0, "advanced": 1, "expert": 2, "master": 3, "remaster": 4}


def _zr_key(title: str) -> str:
    return re.sub(r"\s+", "", title or "").lower()


def _zr_compact(data: dict):
    """data.json -> [[title, artist, [[type, slot, constJP, constIntl, designer, notes], ...]], ...]"""
    out = []
    for s in data["songs"]:
        rows = []
        for sh in s.get("sheets", []):
            if sh.get("type") not in _ZR_TYPES or sh.get("difficulty") not in _ZR_SLOTS:
                continue
            lv = sh.get("levelValue")
            def const(v):
                # zetaraku repeats the plain level when it has no real constant; only a different value is real
                return v if isinstance(v, (int, float)) and v != lv else None
            base = sh.get("internalLevelValue")
            intl = (sh.get("regionOverrides") or {}).get("intl", {}).get("internalLevelValue", base)
            nc = sh.get("noteCounts") or {}
            notes = [nc.get(k) or 0 for k in ("total", "tap", "hold", "slide", "touch", "break")] if nc.get("total") else 0
            rows.append([_ZR_TYPES[sh["type"]], _ZR_SLOTS[sh["difficulty"]], const(base), const(intl),
                         sh.get("noteDesigner") or "", notes])
        if rows:
            out.append([s["title"], s.get("artist", ""), rows])
    return out


def load_zetaraku(cache: Path):
    """Returns {normalised title: [(artist, {(type, slot): row})]} or {} when unavailable."""
    import os
    text = None
    try:
        local = os.environ.get("MAIMAI_ZETARAKU_FILE")
        if local:
            raw = Path(local).read_text(encoding="utf-8")
        else:
            with urllib.request.urlopen(ZETARAKU_URL, timeout=60) as resp:
                raw = resp.read().decode("utf-8")
        data = json.loads(raw)
        compact = _zr_compact(data)
        if len(compact) < 1000:
            raise ValueError(f"only {len(compact)} songs, expected well over 1000")
        text = json.dumps({"updateTime": data.get("updateTime", ""), "songs": compact},
                          ensure_ascii=False, separators=(",", ":"))
        if not cache.exists() or cache.read_text(encoding="utf-8") != text:
            cache.write_text(text, encoding="utf-8")
        print(f"zetaraku data: {'read locally' if local else 'downloaded'}, {len(compact)} songs, updated {data.get('updateTime', '?')[:10]}")
    except Exception as e:
        if not cache.exists():
            print(f"warning: could not get zetaraku data ({e}) and there is no cached {cache.name}; using otoge-db only")
            return {}
        print(f"warning: could not get zetaraku data ({e}); using the cached copy")
        text = cache.read_text(encoding="utf-8")
    index = {}
    for title, artist, rows in json.loads(text)["songs"]:
        index.setdefault(_zr_key(title), []).append((artist, {(r[0], r[1]): r for r in rows}))
    return index


def zr_charts(zr: dict, title: str, artist: str):
    """The zetaraku charts of one song, or {} when it is not found or is ambiguous."""
    cands = zr.get(_zr_key(title), [])
    if len(cands) > 1:
        cands = [c for c in cands if _zr_key(c[0]) == _zr_key(artist)]
        if len(cands) != 1:
            return {}
    return cands[0][1] if cands else {}


def _label_ok(label, const) -> bool:
    """A constant only fits a chart when it lies inside that chart's level label (13 = 13.0-13.5, 13+ = 13.6-13.9)."""
    m = re.match(r"\s*(\d+)(\+?)", str(label or ""))
    if not m or const is None:
        return False
    lo = int(m.group(1)) + (0.6 if m.group(2) else 0.0)
    hi = lo + (0.3 if m.group(2) else 0.5)
    return lo - 0.001 <= const <= hi + 0.001


ZR_FILLED = {"designer": 0, "notes": 0, "const": 0}


def version_index(code: int) -> int:
    idx = 0
    for i, (start, _) in enumerate(VERSION_NAMES):
        if code >= start:
            idx = i
    return idx


MACRON = {"aa": "ā", "ii": "ī", "uu": "ū", "ee": "ē", "oo": "ō"}
_KKS = None


def load_translations(path: Path):
    """translations.txt: one 'title || romaji || english' per line. Either field may be empty."""
    rows = {}
    if not path.exists():
        return rows
    for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        parts = [p.strip() for p in line.split("||")]
        if len(parts) != 3:
            sys.exit(f"translations.txt line {n}: expected 'title || romaji || english'")
        if not parts[0]:               # blank title: stale placeholder row, ignore it
            continue
        # A title may appear on several lines; later non-empty fields fill in or replace earlier ones.
        old = rows.get(parts[0], ("", ""))
        rows[parts[0]] = (parts[1] or old[0], parts[2] or old[1])
    return rows


def append_missing(path: Path, titles) -> int:
    """Append 'title || romaji ||' lines for titles missing from translations.txt.
    Existing lines are untouched; romaji is pre-filled the same way load_region would."""
    existing = set(load_translations(path))
    missing = sorted(t for t in titles if t not in existing)
    if not missing:
        return 0
    text = path.read_text(encoding="utf-8") if path.exists() else ""
    if text and not text.endswith("\n"):
        text += "\n"
    lines = []
    for t in missing:
        romaji = auto_romaji(t) if re.search("[぀-ヿ]", t) and not re.search("[一-鿿]", t) else ""
        lines.append(f"{t} || {romaji} ||")
    path.write_text(text + "\n".join(lines) + "\n", encoding="utf-8")
    return len(missing)


def auto_romaji(title: str) -> str:
    """Romaji for titles written only in kana, using pykakasi (pip install pykakasi). Empty if unavailable."""
    global _KKS
    try:
        import pykakasi
    except ImportError:
        return ""
    if _KKS is None:
        _KKS = pykakasi.kakasi()
    words = []
    for tok in _KKS.convert(title):
        h = tok["hepburn"]
        if "ー" in tok["orig"]:
            h = re.sub(r"aa|ii|uu|ee|oo", lambda m: MACRON[m.group()], h)
        words.append(h)
    s = " ".join(w for w in words if w.strip())
    s = re.sub(r"\s+([!?.,:;)\]」』】！？。、])", r"\1", s)
    s = re.sub(r"([(\[「『【])\s+", r"\1", s)
    s = re.sub(r"\s{2,}", " ", s).strip()
    return " ".join(w[:1].upper() + w[1:] for w in s.split(" "))


def load_region(path: Path, region: str, translations, zr=None):
    songs = json.loads(path.read_text(encoding="utf-8"))
    out = []
    for s in songs:
        if s.get("lev_utage"):           # utage (party) charts have no normal levels
            continue
        if s.get("deleted_date"):        # removed from the game
            continue
        if not s.get("title", "").strip():   # otoge-db placeholder row with a blank title
            continue
        if region == "intl" and (s.get("intl") != "1" or _zr_key(s["title"]) in remove):
            continue                     # not released on the international version
        charts = []
        for chart_type, keys in ((0, STD_KEYS), (1, DX_KEYS)):
            for slot, key in enumerate(keys):
                label = s.get(key)
                if not label:
                    continue
                const = float(s[key + "_i"]) if s.get(key + "_i") else None
                if const is None and zr:
                    cand = (zr_charts(zr, s["title"], s.get("artist", "")).get((chart_type, slot)) or [None] * 4)[2 if region == "jp" else 3]
                    if _label_ok(label, cand):
                        const = cand
                        ZR_FILLED["const"] += 1
                charts.append([chart_type, slot, label, const])
        if not charts:
            continue
        song = {
            "t": s["title"],
            "a": s.get("artist", ""),
            "b": s.get("bpm", ""),
            "o": int(s.get("version", 0) or 0),
            "i": s["image_url"],
            "ch": charts,
        }
        bpm = _bpm_range(song["b"])         # numeric BPM range for the page's BPM sort
        if bpm:
            song["bl"], song["bh"] = bpm
        # otoge-db's title_kana is a sort key: katakana with no dakuten or small kana (雑魚 is サコ).
        # Keep it only when it holds kana; the page uses it for romaji search.
        kana = s.get("title_kana", "")
        if re.search("[぀-ヿ]", kana):
            song["k"] = kana
        # Romaji ("r") and English ("e") for the hover/tap popover and for search.
        romaji, english = translations.get(s["title"], ("", ""))
        if not romaji and re.search("[぀-ヿ]", s["title"]) and not re.search("[一-鿿]", s["title"]):
            romaji = auto_romaji(s["title"])
        if romaji and romaji != s["title"]:
            song["r"] = romaji
        if english and english != s["title"]:
            song["e"] = english
        out.append(song)
    return out


def _int(v):
    try:
        return int(v)
    except (TypeError, ValueError):
        return None


def _date(v) -> int:
    """otoge-db dates are YYYYMMDD strings ('000000' or '' for none); 'release' is YYMMDD."""
    v = str(v or "")
    if v.isdigit() and len(v) == 6 and v != "000000":
        return 20000000 + int(v)
    return int(v) if v.isdigit() and len(v) == 8 else 0


def _notes(rec, prefix):
    total = _int(rec.get(prefix + "_notes"))
    if total is None:
        return 0
    return [total] + [_int(rec.get(prefix + "_notes" + suf)) or 0 for suf in NOTE_SUFFIXES[1:]]


def _bpm_range(bpm: str):
    nums = [float(x) for x in re.findall(r"\d+(?:\.\d+)?", re.sub(r"\*\d+", "", bpm or ""))]
    return (round(min(nums)), round(max(nums))) if nums else None


def load_database(data_dir: Path, translations, usa_hidden, zr=None):
    """One merged list of songs for database.html.

    A song is merged across music-ex.json (Japan), music-ex-intl.json (International) and
    music-ex-deleted.json (removed songs, only when no live record exists). Each chart keeps the level
    and constant for both regions, because they differ.
    """
    def read(name):
        return json.loads((data_dir / name).read_text(encoding="utf-8"))

    def keyed(recs):
        seen, out = {}, {}
        for r in recs:
            if not r.get("title", "").strip():
                continue                                   # placeholder row
            k = (r["title"], r.get("artist", ""), r["image_url"])
            n = seen[k] = seen.get(k, 0) + 1               # a few utage rows share title, artist and jacket
            out[k + (n,)] = r
        return out

    jp = keyed(read("music-ex.json"))
    intl = keyed(read("music-ex-intl.json"))
    dele = keyed(read("music-ex-deleted.json"))

    # titles that already have a live International record; those never need adding (a Japan twin with a
    # different jacket or artist would otherwise show up twice)
    intl_titles = {_zr_key(r["title"]) for r in intl.values() if r.get("intl") != "0"}
    entries = []                                           # (jp record, intl record, jp removed date, intl removed date)
    live = set()
    for k in list(jp) + [k for k in intl if k not in jp]:
        j, i = jp.get(k), intl.get(k)
        if j is not None and j.get("intl") == "2":
            j = None                                       # International-only song listed in the Japan file
        if i is not None and i.get("intl") == "0":
            i = None                                       # Japan-only song listed in the International file
        key = _zr_key(k[0])
        if i is None and j is not None and key in add_intl and key not in intl_titles and not j.get("deleted_date"):
            i = j                                          # International per zetaraku / region-overrides.json, Japan levels
        if i is not None and key in remove_intl:
            i = None
        if j is None and i is None:
            continue
        live.add(k)
        entries.append((j, i, (j or {}).get("deleted_date") or "", (i or {}).get("deleted_date") or ""))
    for k, r in dele.items():
        if k in live or k in jp or k in intl:
            continue                                       # still in the game; the deleted row is an old chart version
        when = r.get("deleted_date") or "removed"
        entries.append((r if r.get("intl") != "2" else None, r if r.get("intl") != "0" else None, when, when))

    genre_ids = {g: n for n, (g, _) in enumerate(GENRES)}
    genre_names = [en for _, en in GENRES]
    songs = []
    for j, i, removed_jp, removed_intl in entries:
        base = j or i
        charts = []
        for ctype, keys in ((0, STD_KEYS), (1, DX_KEYS)):
            for slot, key in enumerate(keys):
                lj = (j or {}).get(key) or None
                li = (i or {}).get(key) or None
                if not lj and not li:
                    continue
                cj = (j or {}).get(key + "_i")
                ci = (i or {}).get(key + "_i")
                src = j if lj else i
                cj = float(cj) if cj else None
                ci = float(ci) if ci else None
                designer = src.get(key + "_designer", "") or ""
                notes = _notes(src, key)
                if zr:
                    z = zr_charts(zr, base["title"], base.get("artist", "")).get((ctype, slot))
                    if z:
                        if cj is None and lj and _label_ok(lj, z[2]):
                            cj = z[2]; ZR_FILLED["const"] += 1
                        if ci is None and li and _label_ok(li, z[3]):
                            ci = z[3]; ZR_FILLED["const"] += 1
                        if not designer and z[4]:
                            designer = z[4]; ZR_FILLED["designer"] += 1
                        if not notes and z[5]:
                            notes = z[5]; ZR_FILLED["notes"] += 1
                charts.append([ctype, slot, lj, cj, li, ci, designer, notes])
        u = None
        for rec in (j, i):
            if rec is not None and rec.get("lev_utage"):
                lab = rec["lev_utage"]
                chart = [2, 0, lab if j else None, None, lab if i else None, None,
                         rec.get("lev_utage_designer", "") or "", _notes(rec, "lev_utage")]
                if rec.get("lev_utage_left_notes"):
                    chart.append([_notes(rec, "lev_utage_left"), _notes(rec, "lev_utage_right")])
                charts.append(chart)
                u = [rec.get("kanji", "") or "", rec.get("comment", "") or ""]
                break
        if not charts:
            continue
        catcode = base.get("catcode", "")
        if catcode not in genre_ids:
            genre_ids[catcode] = len(genre_names)
            genre_names.append(catcode)
        flags = 0
        if (j or {}).get("key") == "○": flags |= F_KEY_JP
        if ((i or j) or {}).get("key_intl") == "○": flags |= F_KEY_INTL
        if any(r and r.get("buddy") == "○" for r in (j, i)): flags |= F_BUDDY
        if any(r and r.get("long") == "1" for r in (j, i)): flags |= F_LONG
        di_src, da_src = (i or j), (j or i)
        song = {
            "t": base["title"], "a": base.get("artist", ""), "b": base.get("bpm", ""),
            "o": int(base.get("version", 0) or 0), "i": base["image_url"], "g": genre_ids[catcode],
            # presence bits: 1 Japan, 2 International, 4 USA (International minus the titles hidden in the USA)
            "p": (1 if j else 0) | (2 if i else 0) | (4 if i and base["title"] not in usa_hidden else 0), "f": flags, "c": charts,
            "d": [_date(da_src.get("date_added")), _date(di_src.get("date_intl_added")),
                  _date(da_src.get("date_updated")), _date(di_src.get("date_intl_updated")), _date(base.get("release"))],
        }
        bpm = _bpm_range(song["b"])
        if bpm:
            song["bl"], song["bh"] = bpm
        if i and base is not i and int(i.get("version", 0) or 0) != song["o"]:
            song["oi"] = int(i.get("version", 0) or 0)      # added in a different game version on International
        if removed_jp:
            song["x"] = _date(removed_jp) or 1              # removed from Japan (date, or 1 when unknown)
        if removed_intl:
            song["xi"] = _date(removed_intl) or 1           # removed from International
        if base.get("wiki_url"):
            song["w"] = base["wiki_url"]
        if u:
            song["u"] = u
        kana = base.get("title_kana", "")
        if re.search("[぀-ヿ]", kana):
            song["k"] = kana
        romaji, english = translations.get(base["title"], ("", ""))
        if not romaji and re.search("[぀-ヿ]", base["title"]) and not re.search("[一-鿿]", base["title"]):
            romaji = auto_romaji(base["title"])
        if romaji and romaji != base["title"]:
            song["r"] = romaji
        if english and english != base["title"]:
            song["e"] = english
        songs.append(song)
    return songs, genre_names


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    flags = {a for a in sys.argv[1:] if a.startswith("--")}
    why = next((f.split("=", 1)[1] for f in flags if f.startswith("--why=")), None)
    flags = {f for f in flags if not f.startswith("--why=")}
    if len(args) > 1 or flags - {"--update", "--no-scrape"}:
        sys.exit(__doc__)
    src = ensure_otoge_db(args[0] if args else None, "--update" in flags)
    run_intl_scraper(skip="--no-scrape" in flags)
    data_dir, jacket_dir = src / "data", src / "jacket"
    for p in (data_dir, jacket_dir):
        if not p.is_dir():
            sys.exit(f"Not found: {p}\nPass the 'maimai' folder of an otoge-db clone.")

    say(f"using otoge-db data in {src}")
    say("reading translations.txt ...")
    translations = load_translations(HERE / "translations.txt")
    usa_hidden = load_usa_hidden(HERE / "usa-hidden-songs.json")
    zr = load_zetaraku(HERE / "zetaraku-extra.json")
    regions = {
        "intl": load_region(data_dir / "music-ex-intl.json", "intl", translations, zr),
        "jp": load_region(data_dir / "music-ex.json", "jp", translations, zr),
    }
    pair_filled = ZR_FILLED["const"]
    db_songs, genres = load_database(data_dir, translations, usa_hidden, zr)
    if zr:
        print(f"zetaraku gap fill (database page): {ZR_FILLED['designer']} designers, {ZR_FILLED['notes']} note counts, "
              f"{ZR_FILLED['const'] - pair_filled} constants; pair page: {pair_filled} constants")
    stale = sorted(t for t in usa_hidden if t not in {s["t"] for s in db_songs if s["p"] & 2})
    if stale:
        say(f"note: {len(stale)} titles in the USA hidden list are not on the International list, e.g. {stale[:3]}")
    known = {s["t"] for songs in list(regions.values()) + [db_songs] for s in songs}
    added = append_missing(HERE / "translations.txt", known)
    if added:
        say(f"translations.txt: appended {added} new titles, edit them and rebuild for English names")
    unknown = [t for t in translations if t not in known]
    if unknown:
        say(f"warning: {len(unknown)} titles in translations.txt are not in the data, e.g. {unknown[:3]}")

    # One shared sprite sheet for every jacket either page uses.
    names = sorted({s["i"] for songs in list(regions.values()) + [db_songs] for s in songs})
    index = {n: k for k, n in enumerate(names)}
    cols = math.ceil(math.sqrt(len(names)))
    rows = math.ceil(len(names) / cols)
    say(f"jackets: resizing {len(names)} images into one sprite sheet ...")
    sheet = Image.new("RGB", (cols * THUMB, rows * THUMB), (24, 32, 46))
    missing = 0
    for done, (n, k) in enumerate(index.items(), 1):
        if done % 300 == 0:
            say(f"jackets: {done}/{len(names)}")
        if not (jacket_dir / n).exists():
            missing += 1                       # leave the cell blank
            continue
        with Image.open(jacket_dir / n) as im:
            im = im.convert("RGBA").resize((THUMB, THUMB), Image.LANCZOS)
            flat = Image.new("RGB", im.size, (24, 32, 46))
            flat.paste(im, mask=im.getchannel("A"))
            im = flat
        sheet.paste(im, ((k % cols) * THUMB, (k // cols) * THUMB))
    if missing:
        say(f"warning: {missing} jackets not found in otoge-db, left blank")

    for songs in list(regions.values()) + [db_songs]:
        for s in songs:
            s["j"] = index[s.pop("i")]

    atlas = {"cols": cols, "rows": rows}
    versions = {"versions": [name for _, name in VERSION_NAMES], "versionStarts": [start for start, _ in VERSION_NAMES]}
    # The pair page builds its USA list from the International one in the browser (International minus these titles).
    built = build_info(src, scraped_on)
    say(f"build stamp shown in the page footers: {built}")
    pair_payload = {**versions, "atlas": atlas, "regions": regions, "usaHidden": sorted(usa_hidden), "built": built}
    db_payload = {**versions, "atlas": atlas, "genres": genres, "songs": db_songs, "built": built}

    dist = HERE                        # write straight into the repo root, overwriting
    say("jackets: encoding jackets.webp (best-quality setting, can take 10-30 s) ...")
    sheet.save(dist / "jackets.webp", "WEBP", quality=WEBP_QUALITY, method=6)
    say("writing index.html and database.html ...")

    shared_css = (HERE / "shared.css").read_text(encoding="utf-8")
    shared_js = (HERE / "shared.js").read_text(encoding="utf-8")
    for template_name, out_name, payload in (("template.html", "index.html", pair_payload),
                                             ("template-database.html", "database.html", db_payload)):
        template = (HERE / template_name).read_text(encoding="utf-8")
        blob = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
        blob = blob.replace("</", "<\\/")    # keep the JSON safe inside a <script> tag
        page = template.replace("/*__SHARED_CSS__*/", shared_css).replace("/*__SHARED_JS__*/", shared_js)
        (dist / out_name).write_text(page.replace("/*__DATA__*/null", blob), encoding="utf-8")

    say(f"pair finder: intl songs {len(regions['intl'])}, jp songs {len(regions['jp'])}")
    say(f"database: {len(db_songs)} songs, {sum(len(s['c']) for s in db_songs)} charts")
    say(f"jackets: {len(names)} in a {cols}x{rows} sheet")
    for f in ("index.html", "database.html", "jackets.webp"):
        say(f"{f}: {(dist / f).stat().st_size / 1024:.0f} KB")
    say("done")


if __name__ == "__main__":
    try:
        sys.stdout.reconfigure(line_buffering=True)
        main()
    except KeyboardInterrupt:
        sys.exit(f"\ncancelled. The last step started was: {_LAST[0] or '(none yet)'}")
