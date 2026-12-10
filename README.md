# MaiDiffFinder

A vibecoded tool that uses data from OtogeDB. It has two pages:

- **Pair finder** (`index.html`): finds maps that 2 players have in common (difficulty wise). P1 and P2 are shown side by side on each song.
- **Database** (`database.html`): browses every chart in OtogeDB. Filter by region, level or constant (single value or range), chart type, difficulty, game version, genre, utage tag, unlock key / NEW / buddy / long flags, BPM, note counts, chart designer and dates. Sort by date added or updated, version, title, artist, difficulty, BPM or note count. Search works with romaji, kana, kanji and English titles on both pages.

Both pages have three regions: **USA** (the default), **International** and **Japan**. USA is the International
list minus the songs the USA release does not have. That list is `usa-hidden-songs.json`, kept by
[zetaraku](https://github.com/zetaraku/arcade-songs-fetch/blob/master/data/maimai/usa-hidden-songs.json);
`build.py` downloads it on every run (and keeps the copy in this repo as a fallback).

Both pages are laid out as one column on phones.

## Building

```
pip install pillow pykakasi
git clone --depth 1 https://github.com/zvuc/otoge-db.git
python3 build.py ./otoge-db/maimai
```

`build.py` writes `index.html`, `database.html` and `jackets.webp` next to itself. The pages come from
`template.html` and `template-database.html`; `shared.css` and `shared.js` are inlined into both, so edit those
(not the generated HTML) and rebuild. `translations.txt` holds the romaji and English titles.
