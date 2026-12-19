# MaiDiffFinder

A vibecoded tool that uses data from OtogeDB. It has two pages:

- **Pair finder** (`index.html`): finds maps that 2 players have in common (difficulty wise). P1 and P2 are shown side by side on each song.
- **Database** (`database.html`): browses every chart in OtogeDB. Filter by region, level or constant (single value or range), chart type, difficulty, game version, genre, utage tag, unlock key / NEW / buddy / long flags, BPM, note counts, chart designer and dates. Sort by date added or updated, version, title, artist, difficulty, BPM or note count. Search works with romaji, kana, kanji and English titles on both pages.
- **Random draw** (`random.html`): the database's filters (hidden behind a Filters button) plus a floating Draw button and a song-count stepper (1 to 50). Each press picks that many different songs at random from the ones that match. The button beside Draw switches between replacing the songs shown and adding to them (songs already drawn are never drawn twice while adding); while adding, a Clear button removes everything after a confirmation. It is built from the same template as the database page, see below.

Both pages have three regions: **USA** (the default), **International** and **Japan**. USA is the International
list minus the songs the USA release does not have. That list is `usa-hidden-songs.json`, kept by
[zetaraku](https://github.com/zetaraku/arcade-songs-fetch/blob/master/data/maimai/usa-hidden-songs.json);
`build.py` downloads it on every run (and keeps the copy in this repo as a fallback).

OtogeDB is the source of truth. Where it leaves a chart's designer, note counts or internal-level constant empty,
`build.py` fills the gap from zetaraku's published [arcade-songs](https://github.com/zetaraku/arcade-songs) data
(`zetaraku-extra.json` is the small cached extract). The song facts originate from SEGA; the internal-level
constants come from community spreadsheets that arcade-songs collects, so credit the sources if you redistribute. It never overwrites an OtogeDB value, and a constant is only used if it fits the chart's level
label. If the download and the cache are both missing, the build continues with OtogeDB alone. To build offline,
point `MAIMAI_ZETARAKU_FILE` at a saved copy of `data.json`.

Both pages are laid out as one column on phones.

## Building

```
pip install pillow pykakasi
python3 build.py                  # fetches the newest otoge-db into ./otoge-db (needs git), then builds
python3 build.py PATH --update    # or use your own otoge-db clone's maimai folder, running git pull in it first
```

## Keeping the data current

`.github/workflows/update-data.yml` does this for you: every night it runs `python3 build.py` and commits the
rebuilt files if anything changed (scheduled workflows run on the default branch; use "Run workflow" on the Actions
tab to update immediately). You never have to build by hand, and `region-overrides.json` is optional.

Song data is layered, newest wins:

1. **OtogeDB** has every song and chart. Its International availability comes from a hand-edited wiki, so it can
   trail the real game by weeks. `build.py` prints a note when the newest International song is over 30 days old.
2. **zetaraku's arcade-songs data** adds songs it lists on International that OtogeDB lacks (they keep their Japan
   levels) and fills designers, note counts and constants.
3. **The official International site** (`fetch_intl.py`) lists exactly what the game has right now, but only to a
   logged-in SEGA ID, which is how zetaraku gets it too. `build.py` runs it on every build and adds every song on
   the list it writes (`intl-songs.json`). To set it up:
   - `pip install playwright beautifulsoup4 requests && playwright install chromium`
   - `cp .env.example .env` and put your SEGA ID and password in `.env` (it is gitignored, never commit it).
   - Use an account you can afford to risk, since automated logins can go against SEGA's terms.

   With no credentials the step is skipped, and if it fails (login, site change) the build carries on with the
   existing `intl-songs.json`. `python3 build.py --no-scrape` skips it on purpose. For the nightly job, add the same
   two values as repository secrets named `MAIMAI_INTL_SEGA_ID` and `MAIMAI_INTL_SEGA_PASSWORD`; they take the place
   of `.env` there.
4. **`region-overrides.json`** is yours. Put exact song titles in `add_intl` for songs that are on International but
   neither source has caught up on (they appear on International and USA with their Japan levels), or in
   `remove_intl` to drop one. Delete a title once the sources list it. `build.py` prints what it added.

**USA overrides.** The USA lists are International minus zetaraku's hidden list. A utage chart is also hidden when
its base song is on that list (it uses the same music), which the list itself does not always say. If you know better,
put exact titles in `hide_usa` or `show_usa` in `region-overrides.json`; `show_usa` wins over everything. `build.py`
prints which utage charts it hid this way.

**International dates.** Songs added this way have no International "date added" in otoge-db, which only matters
for sorting (the database's default sort is Date added). Such a song is sorted by an estimate: International gets
songs in Japan release order, so it counts as added no earlier than the dated songs released in Japan before it
(the details panel says "sorted as about <date>"). A date replaces the estimate as soon as one is known: from your
override (`{"title": "...", "added": "2026-12-05"}` instead of a plain title; `updated` is optional), from the day
`fetch_intl.py` first saw the song on the official list (`first_seen` in `intl-songs.json`, recorded from the second
fetch on), or from otoge-db itself, which always wins.

`build.py` writes `index.html`, `database.html`, `random.html` and `jackets.webp` next to itself. The pages come from
`template.html` and `template-database.html` (which builds both the database and the random draw page: blocks marked `<db>` or `<rnd>` belong to one page only); `shared.css` and `shared.js` are inlined into both, so edit those
(not the generated HTML) and rebuild. `translations.txt` holds the romaji and English titles.

## Settings (accent color)

The **Settings** button at the top right of every page opens a small panel where visitors can pick the accent color: eight presets, any custom color, or Reset for the default teal. The choice is saved in the browser (`localStorage` key `maimai-accent`) and shared by both pages. `accent.js` holds the color logic. It is inlined into the `<head>` by `build.py`, so the saved color applies before the page paints, and it adjusts light and dark mode shades so text stays readable (contrast of at least 4.5:1) whichever color is picked.

## Favorites

Every song card has a star. Favorites are saved in the browser only (`localStorage` key `maimai-favorites-v1`) and shared by all three pages. A song is identified by its title and artist, so two utage charts with the same title and artist (a handful of them) count as one favorite.

- **Pair finder:** favorites are listed first in the results, in the order the chosen sort gives, followed by the rest. Starring a song doesn't move its card at once, so the list doesn't jump under your finger; it moves up on the next search, sort or filter change.
- **Database and random draw:** favorites stay where they are and get a soft outline in the accent color.
- **Settings:** *Export* downloads `maimai-favorites.json` (readable: title and artist per song). *Import* reads such a file and adds its songs to the ones already saved; nothing is removed.
