#!/usr/bin/env python3
"""Fetch the list of songs that are live on maimai DX International, straight from the official player site.

Why: otoge-db takes International availability from a hand-edited wiki, which can trail the game by weeks. The
official site (maimaidx-eng.com) lists exactly what the game has now, but only to a logged-in SEGA ID, so this
needs an account. This follows the same method as zetaraku's arcade-songs-fetch
(https://github.com/zetaraku/arcade-songs-fetch, MIT, Copyright (c) 2022 Raku Zeta): log in, then read the
account's music list page for every genre and difficulty.

Usage:
    pip install playwright beautifulsoup4 requests && playwright install chromium
    cp .env.example .env        # then put your SEGA ID and password in .env (it is gitignored)
    python3 fetch_intl.py       # build.py runs this for you on every build

Writes intl-songs.json next to this file, which build.py picks up automatically. Credentials come from .env (or
real environment variables, which win) and are never printed or saved. Use a SEGA ID you don't mind dedicating to this: automated logins can
go against SEGA's terms of service and the account is yours to risk. The existing file is left alone when anything
fails, so a bad run never costs you data.
"""
import json
import os
import sys
import time
from datetime import date
from pathlib import Path

OUT = Path(__file__).resolve().parent / "intl-songs.json"
ENV_FILE = Path(__file__).resolve().parent / ".env"
STEP_TIMEOUT_MS = 45_000     # every browser step gives up after this, so a stuck page cannot hang the build
_T0 = time.time()


def log(msg: str) -> None:
    print(f"    [fetch_intl {time.time() - _T0:5.1f}s] {msg}", flush=True)
BASE = "https://maimaidx-eng.com/maimai-mobile/record/musicGenre/search/"
LOGIN = ("https://lng-tgk-aime-gw.am-all.net/common_auth/login"
         "?site_id=maimaidxex&redirect_url=https%3A%2F%2Fmaimaidx-eng.com%2Fmaimai-mobile%2F")
DEFAULT_UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
              "Chrome/124.0.0.0 Safari/537.36")

GENRES = {"POPS＆アニメ": 101, "niconico＆ボーカロイド": 102, "東方Project": 103,
          "ゲーム＆バラエティ": 104, "maimai": 105, "オンゲキ＆CHUNITHM": 106}
DIFFS = ["basic", "advanced", "expert", "master", "remaster"]
MIN_SONGS = 1000          # a real list has about 1500; anything much smaller means the scrape went wrong


def load_env(path: Path = ENV_FILE) -> None:
    """Reads KEY=VALUE lines from .env into os.environ without overriding variables that are already set."""
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.removeprefix("export ").partition("=")
        key, value = key.strip(), value.strip()
        if value and value[0] in "\"'" and value.count(value[0]) >= 2:
            value = value[1:value.index(value[0], 1)]            # quoted: everything up to the closing quote
        else:
            value = value.split(" #")[0].strip()                 # unquoted: a ' #' starts a comment
        os.environ.setdefault(key, value)


def login(sega_id: str, password: str, user_agent: str) -> str:
    """Logs in with a headless browser and returns the userId cookie the music pages need."""
    from playwright.sync_api import sync_playwright
    log("starting the headless browser (the first run after installing can be slow) ...")
    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = None
        step = "starting"
        try:
            ctx = browser.new_context(user_agent=user_agent)
            page = ctx.new_page()
            page.set_default_timeout(STEP_TIMEOUT_MS)
            for step, action in (
                ("opening the SEGA login page", lambda: page.goto(LOGIN)),
                ("accepting the terms checkbox", lambda: page.click("#agree-maimaidxex #agree")),
                ("choosing 'SEGA ID' login", lambda: page.click(".c-button--openid--segaId")),
                ("entering the SEGA ID", lambda: page.fill("#sid", sega_id)),
                ("entering the password", lambda: page.fill("#password", password)),
            ):
                log(f"{step} ...")
                action()
            step = "submitting and waiting for the redirect"
            log(f"{step} (up to {STEP_TIMEOUT_MS // 1000} s) ...")
            with page.expect_navigation():
                page.click("#btnSubmit")
            cookies = {c["name"]: c["value"] for c in ctx.cookies()}
            log(f"login page finished, {len(cookies)} cookies received")
        except Exception as e:
            where = ""
            if page is not None:
                try:
                    from urllib.parse import urlsplit
                    u = urlsplit(page.url)
                    where = f" The browser was on {u.netloc}{u.path} ({page.title()!r})."
                except Exception:
                    pass
            first = str(e).strip().splitlines()[0] if str(e).strip() else type(e).__name__
            raise RuntimeError(f"stopped while {step}: {first}.{where} If the site's login page changed, the "
                               f"selectors at the top of login() need updating.") from None
        finally:
            browser.close()
    if not cookies.get("userId"):
        raise RuntimeError("login finished but there is no userId cookie: check the SEGA ID and password, and that "
                           "the account has maimai DX International data")
    log("logged in")
    return cookies["userId"]


def fetch_page(user_id: str, genre: int, diff: int, user_agent: str) -> str:
    import requests
    r = requests.get(BASE, params={"genre": genre, "diff": diff}, headers={"Cookie": f"userId={user_id};",
                     "User-Agent": user_agent}, timeout=(10, 60))
    r.raise_for_status()
    return r.text


def parse_page(html: str, diff: str):
    """[(title, type or None, level)] for one genre/difficulty page. diff is 'basic'..'remaster' or 'utage'."""
    from bs4 import BeautifulSoup
    soup = BeautifulSoup(html, "html.parser")
    if "ERROR CODE" in soup.get_text():
        raise RuntimeError("the site returned an error page")
    out = []
    for block in soup.select(f".music_{diff}_score_back"):
        name = block.select_one(".music_name_block")
        if name is None:
            continue
        title = name.get_text()                       # not stripped on purpose: titles are matched exactly
        level = (block.select_one(".music_lv_block").get_text().strip() if block.select_one(".music_lv_block") else "")
        kind = None
        for sib in block.parent.children if block.parent else []:
            classes = getattr(sib, "get", lambda *_: None)("class") or []
            if sib is not block and ("music_kind_icon" in classes or f"music_{diff}_btn_on" in classes):
                src = sib.get("src", "")
                kind = "dx" if src.endswith("music_dx.png") else "std" if src.endswith("music_standard.png") else None
                break
        out.append((title.strip(), kind, level))
    return out


def collect(user_id: str, user_agent: str, fetch=fetch_page, pause: float = 0.5):
    """{title: [[type, slot, level], ...]} for every song the site lists."""
    songs = {}
    total = len(GENRES) * len(DIFFS)
    n = 0
    log(f"reading the music list: {total} pages, about {max(1, round(total * (pause + 1) / 60))} min at a polite pace ...")
    for name, genre in GENRES.items():
        for slot, diff in enumerate(DIFFS):
            n += 1
            rows = parse_page(fetch(user_id, genre, slot, user_agent), diff)
            for title, kind, level in rows:
                songs.setdefault(title, []).append([kind, slot, level])
            log(f"page {n}/{total}: {name} / {diff}: {len(rows)} charts ({len(songs)} songs so far)")
            time.sleep(pause)
    try:                                              # utage songs; the page is not always available
        rows = parse_page(fetch(user_id, 99, 10, user_agent), "utage")
        for title, _, level in rows:
            songs.setdefault(title, []).append(["utage", 0, level])
        log(f"utage page: {len(rows)} charts")
    except Exception as e:
        log(f"utage page not available, skipping it ({str(e).splitlines()[0] if str(e) else type(e).__name__})")
    return songs


def write(songs: dict, out: Path = OUT) -> None:
    if len(songs) < MIN_SONGS:
        raise RuntimeError(f"only {len(songs)} songs found (expected well over {MIN_SONGS}); keeping the existing file")
    today = date.today().isoformat()
    # first_seen: the day a song first showed up on the official list. It only starts once there is an earlier list
    # to compare with, so songs that were already there are never mislabelled as new. build.py uses it as the
    # International "date added" of songs otoge-db has no date for (only the sort order uses it).
    try:
        old_data = json.loads(out.read_text(encoding="utf-8"))
        old_songs, seen = set(old_data["songs"]), dict(old_data.get("first_seen") or {})
    except Exception:
        old_data, old_songs, seen = {}, None, {}
    if old_songs is not None:
        for title in songs:
            if title not in old_songs and title not in seen:
                seen[title] = today
                log(f"new on the official list: {title}")
    seen = {t: d for t, d in sorted(seen.items()) if t in songs}
    data = {"fetched": today, "songs": dict(sorted(songs.items()))}
    if seen:
        data["first_seen"] = seen
    text = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
    # keep the file byte-identical when nothing but the date changed, so the nightly job does not commit noise
    if old_songs is not None and old_data["songs"] == data["songs"] and (old_data.get("first_seen") or {}) == seen:
        log(f"{len(songs)} songs, unchanged since the last fetch")
        return
    out.write_text(text, encoding="utf-8")
    log(f"{len(songs)} songs written to {out.name}")


def main() -> int:
    log(f"starting. .env: {'found' if ENV_FILE.exists() else 'not found'}")
    load_env()
    sega_id, password = os.environ.get("MAIMAI_INTL_SEGA_ID"), os.environ.get("MAIMAI_INTL_SEGA_PASSWORD")
    if not sega_id or not password:
        print("No credentials: put MAIMAI_INTL_SEGA_ID and MAIMAI_INTL_SEGA_PASSWORD in .env (copy .env.example).",
              file=sys.stderr)
        return 2
    log("credentials found" + (", using your USER_AGENT" if os.environ.get("USER_AGENT") else ""))
    ua = os.environ.get("USER_AGENT") or DEFAULT_UA
    try:
        user_id = login(sega_id, password, ua)
        write(collect(user_id, ua))
    except Exception as e:
        print(f"fetch_intl failed: {e}", file=sys.stderr)       # never echoes the credentials
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
