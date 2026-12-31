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
        bits = 0                                            # regions the song is live in: 1 Japan, 2 International, 4 USA
        for sh in s.get("sheets", []):
            rg = sh.get("regions") or {}
            bits |= (1 if rg.get("jp") else 0) | (2 if rg.get("intl") else 0) | (4 if rg.get("usa") else 0)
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
        if rows or bits:
            out.append([s["title"], s.get("artist", ""), rows, bits])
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
            say("zetaraku data.json: downloading (about 5 MB, up to 60 s) ...")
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
        say(f"zetaraku data: {'read locally' if local else 'downloaded'}, {len(compact)} songs, updated {data.get('updateTime', '?')[:10]}")
    except Exception as e:
        if not cache.exists():
            say(f"warning: could not get zetaraku data ({e}) and there is no cached {cache.name}; using otoge-db only")
            return {}
        say(f"warning: could not get zetaraku data ({e}); using the cached copy")
        text = cache.read_text(encoding="utf-8")
    index = {}
    for title, artist, rows, *rest in json.loads(text)["songs"]:
        index.setdefault(_zr_key(title), []).append((artist, {(r[0], r[1]): r for r in rows}, rest[0] if rest else 0))
    return index


def zr_charts(zr: dict, title: str, artist: str):
    """The zetaraku charts of one song, or {} when it is not found or is ambiguous."""
    cands = zr.get(_zr_key(title), [])
    if len(cands) > 1:
        cands = [c for c in cands if _zr_key(c[0]) == _zr_key(artist)]
        if len(cands) != 1:
            return {}
    return cands[0][1] if cands else {}


def zr_intl_keys(zr: dict) -> set:
    """Normalised titles zetaraku lists as live on the International version."""
    return {k for k, cands in zr.items() if any(c[2] & 2 for c in cands)}


def load_intl_scrape(path: Path):
    """intl-songs.json from fetch_intl.py (the official player site's list): returns (normalised titles, date fetched,
    {normalised title: the day the scraper first saw it, as YYYYMMDD})."""
    if not path.exists():
        return set(), "", {}
    try:
        d = json.loads(path.read_text(encoding="utf-8"))
        keys = {_zr_key(title) for title in d["songs"]}
        if len(keys) < 1000:
            raise ValueError(f"only {len(keys)} songs")
        seen = {_zr_key(t): _iso_date(v, "intl-songs.json first_seen") for t, v in (d.get("first_seen") or {}).items()}
        return keys, str(d.get("fetched", "")), seen
    except Exception as e:
        say(f"warning: ignoring {path.name} ({e})")
        return set(), "", {}


_UTAGE_TAG = re.compile(r"^\[[^\]]{1,3}\]")


def usa_hidden_title(title: str, is_utage: bool, hidden, show=frozenset()) -> bool:
    """Whether a song is missing from the USA version. A utage chart uses the same music as its base song, so it is
    hidden too when the base song ('[音]Title' -> 'Title') is hidden, even if the list does not name the chart itself."""
    if title in show:
        return False
    return title in hidden or (is_utage and _UTAGE_TAG.sub("", title, count=1) in hidden)


def load_usa_overrides(path: Path):
    """region-overrides.json: {"hide_usa": [exact titles], "show_usa": [exact titles]}, both optional."""
    if not path.exists():
        return set(), set()
    try:
        d = json.loads(path.read_text(encoding="utf-8"))
        return set(d.get("hide_usa", [])), set(d.get("show_usa", []))
    except Exception as e:
        sys.exit(f"Could not read {path.name}: {e}")


def _iso_date(v, what: str) -> int:
    """'2026-12-01' -> 20261201 (0 when empty)."""
    if not v:
        return 0
    try:
        from datetime import date
        return int(date.fromisoformat(str(v)).strftime("%Y%m%d"))
    except ValueError:
        sys.exit(f"{what} must look like 2026-12-01, got {v!r}")


def load_overrides(path: Path):
    """region-overrides.json. add_intl entries are a title, or {"title": ..., "added": "2026-12-01", "updated": ...}.
    Returns (keys to add, keys to remove, {key: (added, updated)} for the entries that give dates)."""
    if not path.exists():
        return set(), set(), {}
    try:
        d = json.loads(path.read_text(encoding="utf-8"))
        add, dates = set(), {}
        for x in d.get("add_intl", []):
            title = x["title"] if isinstance(x, dict) else x
            add.add(_zr_key(title))
            if isinstance(x, dict) and (x.get("added") or x.get("updated")):
                dates[_zr_key(title)] = (_iso_date(x.get("added"), f"region-overrides.json: 'added' of {title}"),
                                         _iso_date(x.get("updated"), f"region-overrides.json: 'updated' of {title}"))
        rem = {_zr_key(x) for x in d.get("remove_intl", [])}
    except SystemExit:
        raise
    except Exception as e:
        sys.exit(f"Could not read {path.name}: {e}")
    return add, rem, dates


def intl_extra_records(jp_records, add_keys, have_keys):
    """Japan records to treat as International songs: listed by zetaraku or region-overrides.json but missing
    from otoge-db's International list. They keep their Japan levels (International levels are the same for
    almost every song)."""
    out = []
    for r in jp_records:
        k = _zr_key(r.get("title", ""))
        if k in add_keys and k not in have_keys and not r.get("deleted_date") and r.get("intl") != "2":
            out.append(dict(r, intl="1"))
    return out


def build_info(src: Path, scraped_on: str) -> str:
    """One line for the page footers: when this build ran and which data went into it."""
    import subprocess
    from datetime import datetime, timezone
    parts = [datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")]
    try:
        r = subprocess.run(["git", "log", "-1", "--format=%cs"], cwd=src, capture_output=True, text=True, timeout=20)
        if r.returncode == 0 and r.stdout.strip():
            parts.append(f"otoge-db {r.stdout.strip()}")
    except Exception:
        pass
    parts.append(f"official International list {scraped_on}" if scraped_on else "no official International list")
    return ", ".join(parts)


def explain_title(query, jp_records, intl_records, zr, scraped_keys, scraped_data, ov_add, ov_remove, db_songs, regions):
    """--why: where one title came from, so a missing song can be traced to the source that lacks it."""
    k = _zr_key(query)
    hits = sorted({r["title"] for r in jp_records + intl_records if k in _zr_key(r.get("title", ""))})
    say(f"why: searching for '{query}'. otoge-db titles containing it: {hits[:8] or 'none'}")
    exact = [h for h in hits if _zr_key(h) == k] or hits[:1]
    title = exact[0] if exact else query
    key = _zr_key(title)
    def flags(records):
        return [(r.get("intl"), "deleted " + str(r.get("deleted_date")) if r.get("deleted_date") else "live", "utage" if r.get("lev_utage") else "normal")
                for r in records if _zr_key(r.get("title", "")) == key]
    say(f"  otoge-db Japan file:         {flags(jp_records) or 'not listed'}")
    say(f"  otoge-db International file: {flags(intl_records) or 'not listed'}   (intl flag: 1 = on International, 0 = Japan only)")
    zc = zr.get(key, [])
    say(f"  zetaraku data:               " + (f"listed, live in region bits {[c[2] for c in zc]} (1 Japan, 2 International, 4 USA)" if zc else "not listed"))
    official = [t for t in scraped_data if _zr_key(t) == key]
    say(f"  official International list: " + (f"listed {official}" if official else ("not listed" if scraped_keys else "no list loaded (intl-songs.json missing, too small, or --no-scrape)")))
    say(f"  region-overrides.json:       add_intl={key in ov_add}, remove_intl={key in ov_remove}")
    ds = [s for s in db_songs if _zr_key(s["t"]) == key]
    names = lambda p: [n for bit, n in ((1, "Japan"), (2, "International"), (4, "USA")) if p & bit] or ["none"]
    for s in ds:
        say(f"  RESULT database page: {s['t']} is in {', '.join(names(s['p']))}" + (" (removed)" if s.get("x") or s.get("xi") else ""))
    if not ds:
        say("  RESULT database page: not present at all (otoge-db has no record of it, so there is no chart data to show)")
    for r, songs in regions.items():
        say(f"  RESULT pair finder {r}: {'present' if any(_zr_key(s['t']) == key for s in songs) else 'absent'}")


def estimate_intl_added(db_songs) -> int:
    """For International songs with no International date, adds "ei": an estimate used only for sorting.
    International gets songs in roughly Japan release order, so a song with no date came after the dated songs
    released in Japan before it: take the latest International date among the 3 nearest of those (never earlier than
    the song's own Japan date). Returns how many songs got an estimate. Real dates always win in the page."""
    import bisect
    dated = sorted((s["d"][0], s["d"][1]) for s in db_songs if s["p"] & 6 and s["d"][0] and s["d"][1])
    jp_dates = [j for j, _ in dated]
    n = 0
    for s in db_songs:
        if s["p"] & 6 and s["d"][0] and not s["d"][1]:
            j = s["d"][0]
            near = dated[max(0, bisect.bisect_right(jp_dates, j) - 3):bisect.bisect_right(jp_dates, j)]
            s["ei"] = max([x for _, x in near] + [j])
            n += 1
    return n


def run_intl_scraper(skip: bool = False) -> None:
    """Runs fetch_intl.py (the official International song list) on every build. It never stops the build: with no
    credentials it is skipped, and when it fails the existing intl-songs.json is used."""
    import subprocess
    if skip:
        say("official International list: skipped (--no-scrape)")
        return
    say("official International list: running fetch_intl.py (logs in to the official site, about a minute) ...")
    r = subprocess.run([sys.executable, "-u", str(HERE / "fetch_intl.py")])     # -u: its progress shows up live
    if r.returncode == 2:
        say("official International list: skipped, no SEGA ID in .env (see README); using the existing intl-songs.json if any")
    elif r.returncode != 0:
        say("warning: the official International list could not be fetched; using the existing intl-songs.json if any")


def ensure_otoge_db(arg, update: bool) -> Path:
    """The otoge-db 'maimai' folder to build from, fetching or updating it with git when asked."""
    import subprocess
    def git(*a, cwd):
        return subprocess.run(["git", *a], cwd=cwd, capture_output=True, text=True)
    if arg:
        path = Path(arg).resolve()
        if update:
            r = git("pull", "--ff-only", cwd=path)
            say("otoge-db: " + (r.stdout.strip().splitlines() or ["pull finished"])[-1] if r.returncode == 0
                  else f"warning: git pull failed in {path} ({r.stderr.strip()[:120]}); using it as it is")
        return path
    repo = HERE / "otoge-db"
    try:
        if not (repo / ".git").exists():
            say(f"otoge-db: first run, cloning into {repo} (data plus about 1500 jackets, around 100 MB, can take a few minutes) ...")
            subprocess.run(["git", "clone", "--depth", "1", "--filter=blob:none", "--sparse",
                            "https://github.com/zvuc/otoge-db.git", str(repo)], check=True)
            say("otoge-db: downloading the data and jacket files (the slow part of a first run) ...")
            subprocess.run(["git", "sparse-checkout", "set", "maimai/data", "maimai/jacket"], cwd=repo, check=True)
        else:                                               # our own throwaway cache, so discarding local state is fine
            say("otoge-db: checking for updates ...")
            subprocess.run(["git", "fetch", "--depth", "1", "origin", "HEAD"], cwd=repo, check=True)
            subprocess.run(["git", "reset", "--hard", "FETCH_HEAD"], cwd=repo, check=True)
        when = git("log", "-1", "--format=%cs", cwd=repo).stdout.strip()
        say(f"otoge-db: up to date (latest commit {when})")
    except Exception as e:
        if not (repo / "maimai" / "data").is_dir():
            sys.exit(f"Could not fetch otoge-db ({e}). Install git, or clone https://github.com/zvuc/otoge-db yourself "
                     f"and run: python3 build.py PATH/maimai")
        say(f"warning: could not update otoge-db ({e}); using the copy in {repo}")
    return repo / "maimai"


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


def load_region(path: Path, region: str, translations, zr=None, extra=(), remove=frozenset()):
    songs = json.loads(path.read_text(encoding="utf-8")) + list(extra)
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
        # needs an unlock key in this region (the database page's "Unlockable" flag)
        if s.get("key" if region == "jp" else "key_intl") == "○":
            song["ul"] = 1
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


def load_database(data_dir: Path, translations, usa_hidden, zr=None, add_intl=frozenset(), remove_intl=frozenset(), intl_dates=None, usa_show=frozenset()):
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
            # International per the official list / zetaraku / region-overrides.json: Japan levels, and an International
            # date when we know one (an override, else the day the scraper first saw the song)
            a, u = (intl_dates or {}).get(key, (0, 0))
            i = dict(j, date_intl_added=str(a) if a else j.get("date_intl_added"),
                     date_intl_updated=str(u) if u else j.get("date_intl_updated"))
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
            "p": (1 if j else 0) | (2 if i else 0) | (4 if i and not usa_hidden_title(base["title"], bool(u), usa_hidden, usa_show) else 0), "f": flags, "c": charts,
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


def pick_mode(template: str, mode: str) -> str:
    """template-database.html builds two pages (database.html and random.html) from one source. Blocks wrapped in
    <!--<db>-->...<!--</db>--> or /*<db>*/.../*</db>*/ (and <rnd> likewise) belong to one page only: the other page's
    blocks are cut out and the markers of this page's blocks are removed."""
    other = "rnd" if mode == "db" else "db"
    opened, closed = r"(?:<!--|/\*)", r"(?:-->|\*/)"
    template = re.sub(f"{opened}<{other}>{closed}.*?{opened}</{other}>{closed}", "", template, flags=re.S)
    return re.sub(f"{opened}</?{mode}>{closed}", "", template)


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
    usa_hide, usa_show = load_usa_overrides(HERE / "region-overrides.json")
    usa_hidden = usa_hidden | usa_hide
    zr = load_zetaraku(HERE / "zetaraku-extra.json")
    # International availability: otoge-db's list, plus what zetaraku lists, plus region-overrides.json
    ov_add, ov_remove, ov_dates = load_overrides(HERE / "region-overrides.json")
    scraped, scraped_on, first_seen = load_intl_scrape(HERE / "intl-songs.json")
    # International dates for songs otoge-db has none for: the day the scraper first saw them, unless you give one
    intl_dates = {k: (v, v) for k, v in first_seen.items() if v}
    for k, (a, u) in ov_dates.items():
        old = intl_dates.get(k, (0, 0))
        intl_dates[k] = (a or old[0], u or old[1])
    if intl_dates:
        say(f"International dates known for {len(intl_dates)} songs (first seen by the scraper, or from region-overrides.json)")
    zr_keys = zr_intl_keys(zr)
    add_intl = ov_add | zr_keys | scraped
    jp_records = json.loads((data_dir / "music-ex.json").read_text(encoding="utf-8"))
    intl_records = json.loads((data_dir / "music-ex-intl.json").read_text(encoding="utf-8"))
    have = {_zr_key(r.get("title", "")) for r in intl_records if r.get("intl") == "1"}
    extra = intl_extra_records(jp_records, add_intl - ov_remove, have)
    # official-site titles that still did not land on the International list (no otoge-db record to take charts from)
    jp_keys = {_zr_key(r.get("title", "")) for r in jp_records if not r.get("deleted_date") and r.get("intl") != "2"}
    orphan = sorted(k for k in scraped if k not in have and k not in jp_keys)
    if orphan:
        say(f"official site list: {len(orphan)} titles have no otoge-db record, so they cannot be shown yet "
            f"(otoge-db has no chart data for them): {', '.join(orphan[:5])}{' ...' if len(orphan) > 5 else ''}")
    if extra:
        def source_of(r):
            k = _zr_key(r["title"])
            return "official site" if k in scraped else "zetaraku" if k in zr_keys else "region-overrides.json"
        by = collections.Counter(source_of(r) for r in extra)
        say(f"International availability: {len(extra)} songs added that otoge-db lacks "
              f"({', '.join(f'{n} from {s}' for s, n in by.items())}): "
              f"{', '.join(sorted({r['title'] for r in extra})[:6])}{' ...' if len(extra) > 6 else ''}")
    if ov_remove:
        say(f"International availability: {len(ov_remove)} titles removed by region-overrides.json")
    newest_intl = max((str(r.get("date_intl_added") or r.get("date_intl_updated") or "") for r in intl_records), default="")
    if scraped:
        from datetime import date
        try:
            days = (date.today() - date.fromisoformat(scraped_on)).days
        except ValueError:
            days = 0
        say(f"official site list: {len(scraped)} songs, fetched {scraped_on}"
              + (f" ({days} days old; run fetch_intl.py or check the nightly job)" if days > 7 else ""))
    if newest_intl.isdigit() and len(newest_intl) == 8 and not scraped:
        from datetime import date, datetime
        age = (date.today() - datetime.strptime(newest_intl, "%Y%m%d").date()).days
        if age > 30:
            say(f"note: otoge-db's newest International song was added {newest_intl} ({age} days ago). Its International "
                  f"data comes from a hand-edited wiki and can lag. Run fetch_intl.py (see README) to read the official site, or use region-overrides.json")
    say("building the pair finder's song lists (International and Japan) ...")
    regions = {
        "intl": load_region(data_dir / "music-ex-intl.json", "intl", translations, zr, extra, ov_remove),
        "jp": load_region(data_dir / "music-ex.json", "jp", translations, zr),
    }
    pair_filled = ZR_FILLED["const"]
    say("building the database's song list (merging Japan, International and removed songs) ...")
    db_songs, genres = load_database(data_dir, translations, usa_hidden, zr, add_intl - ov_remove, ov_remove, intl_dates, usa_show)
    if zr:
        say(f"zetaraku gap fill (database page): {ZR_FILLED['designer']} designers, {ZR_FILLED['notes']} note counts, "
              f"{ZR_FILLED['const'] - pair_filled} constants; pair page: {pair_filled} constants")
    if why:
        scraped_data = json.loads((HERE / "intl-songs.json").read_text(encoding="utf-8"))["songs"] if scraped else {}
        explain_title(why, jp_records, intl_records, zr, scraped, scraped_data, ov_add, ov_remove, db_songs, regions)
        return
    n_est = estimate_intl_added(db_songs)
    if n_est:
        say(f"{n_est} International songs have no International date in otoge-db; they are sorted by an estimate "
            f"(after the songs released in Japan before them)")
    derived = sorted(s["t"] for s in db_songs if s.get("u") and s["p"] & 2 and not s["p"] & 4 and s["t"] not in usa_hidden)
    if derived:
        say(f"USA: {len(derived)} utage charts hidden because their base song is hidden: {', '.join(derived[:6])}"
            f"{' ...' if len(derived) > 6 else ''}")
    known = {s["t"] for s in db_songs}
    for t in sorted((usa_hide | usa_show) - known):
        say(f"warning: region-overrides.json names '{t}' for the USA lists, but no song has that exact title")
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

    atlas = {"cols": cols, "rows": rows, "names": names}   # names: to fetch a full-size jacket
    versions = {"versions": [name for _, name in VERSION_NAMES], "versionStarts": [start for start, _ in VERSION_NAMES]}
    # The pair page builds its USA list from the International one in the browser (International minus these titles).
    built = build_info(src, scraped_on)
    say(f"build stamp shown in the page footers: {built}")
    pair_payload = {**versions, "atlas": atlas, "regions": regions, "usaHidden": sorted(usa_hidden - usa_show), "built": built}
    db_payload = {**versions, "atlas": atlas, "genres": genres, "songs": db_songs, "built": built}

    dist = HERE                        # write straight into the repo root, overwriting
    say("jackets: encoding jackets.webp (best-quality setting, can take 10-30 s) ...")
    sheet.save(dist / "jackets.webp", "WEBP", quality=WEBP_QUALITY, method=6)
    say("writing index.html, database.html and random.html ...")

    shared_css = (HERE / "shared.css").read_text(encoding="utf-8")
    shared_js = (HERE / "shared.js").read_text(encoding="utf-8")
    accent_js = (HERE / "accent.js").read_text(encoding="utf-8")
    for template_name, out_name, payload, mode in (("template.html", "index.html", pair_payload, None),
                                                    ("template-database.html", "database.html", db_payload, "db"),
                                                    ("template-database.html", "random.html", db_payload, "rnd")):
        template = (HERE / template_name).read_text(encoding="utf-8")
        if mode:
            template = pick_mode(template, mode)
        blob = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
        blob = blob.replace("</", "<\\/")    # keep the JSON safe inside a <script> tag
        page = template.replace("/*__SHARED_CSS__*/", shared_css).replace("/*__SHARED_JS__*/", shared_js).replace("/*__ACCENT_JS__*/", accent_js)
        (dist / out_name).write_text(page.replace("/*__DATA__*/null", blob), encoding="utf-8")

    say(f"pair finder: intl songs {len(regions['intl'])}, jp songs {len(regions['jp'])}")
    say(f"database: {len(db_songs)} songs, {sum(len(s['c']) for s in db_songs)} charts")
    say(f"jackets: {len(names)} in a {cols}x{rows} sheet")
    for f in ("index.html", "database.html", "random.html", "jackets.webp"):
        say(f"{f}: {(dist / f).stat().st_size / 1024:.0f} KB")
    say("done")


if __name__ == "__main__":
    try:
        sys.stdout.reconfigure(line_buffering=True)
        main()
    except KeyboardInterrupt:
        sys.exit(f"\ncancelled. The last step started was: {_LAST[0] or '(none yet)'}")
