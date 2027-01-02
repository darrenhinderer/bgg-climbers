#!/usr/bin/env python3
"""Build the screen data for the "Trending board games" TRMNL plugin.

What it does:
  1. Reads the "BGG Rank and Rating Climbers Index" geeklist on BoardGameGeek
     and picks the newest "BGG Climbers by Rank - Week ending YYYY-MM-DD" list.
  2. Reads every game of that list. Ranking details come from the daily CSV
     files in github.com/beefsack/bgg-ranking-historicals, with the geeklist
     items as a fallback. The top 16 go to the screen.
  3. Turns the covers for the games shown with art into grayscale JPEG data
     URIs at the size the screen draws them, cut from BGG's original images,
     so TRMNL never fetches an image from BGG and never scales a cover up. The
     top covers (the count of w--full covers in the Full view) are 518 x 518 px;
     the other covers are 350 x 350 px, or 518 x 518 px when the size budget
     allows. The games that show as titles only (ranks 6 to 16) carry no cover
     data.
  4. Makes pure black and white QR codes (99 px for TRMNL OG, 231 px for
     TRMNL X) that point to the Trending board games site, as PNG data URIs.
  5. Checks every value, then writes:
       docs/data.json                         the top 16, read by TRMNL
       docs/w/<week>/data.json                the full weekly list as JSON (with cover links)
       docs/w/<week>/index.html               the full weekly list page, with cover art
       docs/index.html                        this week's page, with links to older weeks

The move text is an arrow and a number: "\u2191 825" when a game climbed that
many places, "\u2193 3" when a game dropped.

Safety: if anything fails or looks wrong, the script exits with an error and
writes nothing. The previous docs/data.json stays in place, so TRMNL keeps
showing the previous screen.

Needs the Python standard library, Pillow and Segno.
"""

from __future__ import annotations

import argparse
import base64
import csv
import io
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from datetime import date, timedelta
from pathlib import Path

import segno
from PIL import Image, ImageOps

from site_output import (
    GEEKLIST_URL,
    REPO_URL,
    SITE_BASE,
    WEEK_RE,
    add_descriptions,
    list_item_details,
    read_existing_week,
    render_page,
    serialize,
    validate_item_details,
    write_atomic,
    write_if_changed,
    write_site,
)


REPO_DIR = Path(__file__).resolve().parent.parent
DEFAULT_OUT = REPO_DIR / "docs" / "data.json"

# BGG: the index geeklist holds one entry per weekly list. The JSON API below
# is the public one the boardgamegeek.com web pages use. No key is needed.
INDEX_GEEKLIST_ID = "380974"
API_BASES = ("https://boardgamegeek.com", "https://api.geekdo.com")
ALLOWED_IMAGE_HOST = "https://cf.geekdo-images.com/"
USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)

# Screen rules.
TOP_N = 16                        # the data holds the top 16 trending board games
COVER_N = 5                       # only the games shown with art (ranks 1 to 5) need a cover
NAME_CHARS_FOR_TWO_LINES = 24     # longer names are shortened to fit the screen

# Cover pixel sizes. The Full view draws its top covers with w--full: 190 px on
# TRMNL OG, 450 px on TRMNL X landscape and 518 px on TRMNL X portrait. 518 is
# the largest drawn size, so the high-res covers (the number of w--full covers
# in the Full view, read from the markup) are cut to 518 x 518 px and are never
# scaled up. The other covers (half views draw them at 346 px at most) are
# 350 x 350 px, or 518 x 518 px when the payload budget allows.
HIGH_RES_SIZE = 518
LOW_RES_SIZE = 350
MARKUP_FILE = REPO_DIR / "markup-shared.liquid"

# Payload rules. TRMNL Polling accepts under 100 KB of data per URL; keep a
# margin so the file stays valid when TRMNL adds its envelope.
COVER_QUALITIES = (
    75, 65, 55, 45, 35, 30, 25, 20, 18, 16, 14, 12, 11, 10, 9, 8, 7, 6, 5
)  # lower the JPEG quality if the payload is too big
MAX_PAYLOAD_BYTES = 95 * 1024

# QR code: points to the Trending board games site. The URL stays short enough
# for a 33-module (version 4) code at whole-pixel scales: 99 px for TRMNL OG
# (800 x 480) and 231 px for TRMNL X.
QR_ERROR = "l"
QR_OG_SCALE = 3
QR_X_SCALE = 7
GAME_URL = "https://boardgamegeek.com/boardgame/"
QR_URL = SITE_BASE

# Structured ranking data: daily CSV snapshots from beefsack/bgg-ranking-historicals.
# The weekly list compares the snapshot from the day after the week ends with
# the one 7 days before it, for games with at least 200 ratings.
RANKINGS_BASE = "https://raw.githubusercontent.com/beefsack/bgg-ranking-historicals/master/"
RANKINGS_PERIOD_DAYS = 7
RANKINGS_MIN_RATINGS = 200
RANKING_COLUMNS = ("ID", "Name", "Year", "Rank", "Average", "Bayes average", "Users rated", "URL", "Thumbnail")

LIST_NAME_RE = re.compile(r"^BGG Climbers by Rank - Week ending (\d{4}-\d{2}-\d{2})$")
MOVE_RE = re.compile(r"^(\u2191|\u2193) [1-9]\d*$")
AVG_RE = re.compile(r"^\d{1,2}\.\d$")
CLIMB_RE = re.compile(r"(Climbed|Dropped) (\d+) places?: #(\d+) (?:\u2192|->) #(\d+)")


class UpdateError(Exception):
    """A problem that must stop the run without publishing anything."""


# --------------------------------------------------------------------------
# HTTP
# --------------------------------------------------------------------------

def http_get(url: str, accept: str, retries: int = 3, timeout: int = 30) -> bytes:
    last_error = None
    for attempt in range(1, retries + 1):
        request = urllib.request.Request(
            url, headers={"User-Agent": USER_AGENT, "Accept": accept}
        )
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                if response.status != 200:
                    raise UpdateError(f"GET {url} returned HTTP {response.status}")
                return response.read()
        except urllib.error.HTTPError as exc:
            last_error = f"GET {url} returned HTTP {exc.code}"
            if exc.code not in (429, 500, 502, 503, 504):
                break
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            last_error = f"GET {url} failed: {exc}"
        if attempt < retries:
            time.sleep(2 * attempt)
    raise UpdateError(last_error or f"GET {url} failed")


def api_get(path: str):
    errors = []
    for base in API_BASES:
        try:
            raw = http_get(base + path, "application/json")
            return json.loads(raw.decode("utf-8"))
        except (UpdateError, ValueError) as exc:
            errors.append(str(exc))
    raise UpdateError("; ".join(errors))


# --------------------------------------------------------------------------
# BGG reading
# --------------------------------------------------------------------------

def find_newest_list() -> tuple[str, str, str]:
    """Return (list_id, week, list_name) for the newest "by Rank" weekly list."""
    page = 1
    candidates: dict[str, tuple[str, str]] = {}
    while True:
        data = api_get(f"/api/listitem?listid={INDEX_GEEKLIST_ID}&page={page}")
        items = data.get("data")
        pagination = data.get("pagination") or {}
        if not isinstance(items, list) or not items:
            raise UpdateError(f"index geeklist page {page}: no items in the answer")
        for entry in items:
            item = entry.get("item") or {}
            name = " ".join((item.get("name") or "").split())
            list_id = str(item.get("id") or "")
            match = LIST_NAME_RE.match(name)
            if item.get("type") == "geeklist" and list_id.isdigit() and match:
                candidates[list_id] = (match.group(1), name)
        try:
            total = int(pagination.get("total") or 0)
            per_page = int(pagination.get("perPage") or 0)
        except (TypeError, ValueError):
            total = per_page = 0
        if per_page <= 0 or page * per_page >= total or page >= 40:
            break
        page += 1

    if not candidates:
        raise UpdateError(
            "no 'BGG Climbers by Rank - Week ending ...' list found in the index geeklist"
        )

    list_id = max(candidates, key=lambda key: candidates[key][0])
    week, name = candidates[list_id]

    # Confirm that the list itself carries the same name (the index may lag).
    meta = api_get(f"/api/geeklist/{list_id}")
    if str(meta.get("id")) != list_id or " ".join((meta.get("name") or "").split()) != name:
        raise UpdateError(
            f"geeklist {list_id} name does not match the index: {meta.get('name')!r}"
        )
    try:
        date.fromisoformat(week)
    except ValueError as exc:
        raise UpdateError(f"week ending {week!r} is not a real date") from exc
    return list_id, week, name


def read_list_meta(list_id: str) -> tuple[str, str]:
    """Return (week, list_name) for one geeklist id, checking the list name."""
    meta = api_get(f"/api/geeklist/{list_id}")
    name = " ".join((meta.get("name") or "").split())
    match = LIST_NAME_RE.match(name)
    if not match or str(meta.get("id")) != list_id:
        raise UpdateError(
            f"geeklist {list_id} is not a 'BGG Climbers by Rank - Week ending ...' list: {name!r}"
        )
    try:
        date.fromisoformat(match.group(1))
    except ValueError as exc:
        raise UpdateError(f"week ending {match.group(1)!r} is not a real date") from exc
    return match.group(1), name


def move_text(body: str, full_name: str) -> str:
    """Read "Climbed/Dropped N places: #before \u2192 #after" and return the screen text.

    A climb shows "\u2191 N" (up N places); a drop shows "\u2193 N" (down N places).
    """
    first_line = body.split("\n", 1)[0].strip()
    match = CLIMB_RE.search(first_line)
    if not match:
        raise UpdateError(
            f"{full_name}: cannot read the climb from the list item text: {first_line[:80]!r}"
        )
    direction, count, before, after = match.group(1), int(match.group(2)), int(match.group(3)), int(match.group(4))
    if count < 1:
        raise UpdateError(f"{full_name}: move count is zero: {first_line[:80]!r}")
    if direction == "Climbed":
        if before - after != count:
            raise UpdateError(f"{full_name}: climb text does not add up: {first_line[:80]!r}")
        return f"\u2191 {count}"
    if after - before != count:
        raise UpdateError(f"{full_name}: drop text does not add up: {first_line[:80]!r}")
    return f"\u2193 {count}"


def cover_url_of(entry: dict, full_name: str) -> str:
    """Return the BGG cover URL for a list item (175 x 175 listitem image first)."""
    item = entry.get("item") or {}
    linked = (entry.get("linkedImage") or {}).get("image") or {}
    sets = item.get("imageSets") or {}
    square = sets.get("square100") or {} if isinstance(sets, dict) else {}
    for candidate in (
        linked.get("src"),
        linked.get("src@2x"),
        square.get("src@2x"),
        square.get("src"),
        square.get("src@2x"),
    ):
        if isinstance(candidate, str) and candidate.startswith(ALLOWED_IMAGE_HOST):
            return candidate
    raise UpdateError(f"{full_name}: no cover image URL in the list item")


def shorten_name(full_name: str) -> str:
    """Keep a game name to NAME_CHARS_FOR_TWO_LINES or less.

    Subtitle first ("Dune: Imperium - Uprising" -> "Dune: Imperium"), then the
    part before a colon, then a word boundary. The full name goes in the alt text.
    """
    limit = NAME_CHARS_FOR_TWO_LINES
    name = " ".join(full_name.split())
    if len(name) <= limit:
        return name

    dash_head = None
    for separator in (" \u2013 ", " \u2014 ", " - "):
        if separator in name:
            dash_head = name.split(separator, 1)[0].strip()
            break
    if dash_head and len(dash_head) <= limit:
        return dash_head

    colon_head = name.split(":", 1)[0].strip() if ":" in name else None
    if colon_head and len(colon_head) <= limit:
        return colon_head

    return _trim_to_words(colon_head or dash_head or name, limit)


def _trim_to_words(text: str, limit: int) -> str:
    text = " ".join(text.split())
    if len(text) <= limit:
        return text
    cut = text[: limit + 1]
    if " " in cut.strip():
        cut = cut[: cut.rindex(" ")]
    else:
        cut = text[:limit]
    cut = cut.rstrip(" \u2013\u2014-:,;.")
    return cut[:limit]


def read_list_items(list_id: str) -> list[dict]:
    """Return every entry of a geeklist, page by page, in list order."""
    entries: list[dict] = []
    page = 1
    while True:
        data = api_get(f"/api/listitem?listid={list_id}&page={page}")
        items = data.get("data")
        pagination = data.get("pagination") or {}
        if not isinstance(items, list) or not items:
            raise UpdateError(f"geeklist {list_id} page {page}: no items in the answer")
        entries.extend(items)
        try:
            total = int(pagination.get("total") or 0)
            per_page = int(pagination.get("perPage") or 0)
        except (TypeError, ValueError):
            total = per_page = 0
        if per_page <= 0 or page * per_page >= total or page >= 40:
            break
        page += 1
    if len(entries) < TOP_N:
        raise UpdateError(
            f"geeklist {list_id}: expected at least {TOP_N} items, got {len(entries)}"
        )
    return entries


def art_url_of(entry: dict, full_name: str) -> str:
    """Return a larger BGG art URL (350 px fit, no crop) for the site page."""
    linked = (entry.get("linkedImage") or {}).get("image") or {}
    for key in ("src@2x", "src"):
        candidate = linked.get(key)
        if isinstance(candidate, str) and candidate.startswith(ALLOWED_IMAGE_HOST):
            return candidate
    return cover_url_of(entry, full_name)


def read_games_from_entries(list_id: str, entries: list[dict]) -> list[dict]:
    """Read games from BGG geeklist entries, in list order (rank 1 = first item)."""
    games = []
    for position, entry in enumerate(entries, start=1):
        item = entry.get("item") or {}
        full_name = " ".join((item.get("name") or "").split())
        if not full_name:
            raise UpdateError(f"item {position} of geeklist {list_id} has no game name")

        stats = entry.get("stats") or {}
        average = stats.get("average")
        if not isinstance(average, (int, float)) or isinstance(average, bool) or not 1 <= average <= 10:
            raise UpdateError(f"{full_name}: average rating is missing or odd: {average!r}")

        game_id = str(item.get("id") or "")
        if not game_id.isdigit():
            raise UpdateError(f"{full_name}: game id is missing or odd: {game_id!r}")

        games.append(
            {
                "id": game_id,
                "rank": position,
                "name": shorten_name(full_name),
                "full_name": full_name,
                "avg": f"{average:.1f}",
                "move": move_text(entry.get("body") or "", full_name),
                "bgg_url": GAME_URL + game_id,
                "cover_url": cover_url_of(entry, full_name),
                "art_url": art_url_of(entry, full_name),
                **list_item_details(entry.get("body") or "", full_name),
            }
        )
    return games


def read_games(list_id: str) -> list[dict]:
    """Read every game of a geeklist from the BoardGameGeek listitem API."""
    return read_games_from_entries(list_id, read_list_items(list_id))


def read_ranking_csv(day: str) -> dict[str, dict]:
    """Read one daily bgg-ranking-historicals CSV file into an ID -> row dict."""
    url = f"{RANKINGS_BASE}{day}.csv"
    raw = http_get(url, "text/csv")
    text = raw.decode("utf-8-sig")
    reader = csv.DictReader(io.StringIO(text))
    if not reader.fieldnames or any(col not in reader.fieldnames for col in RANKING_COLUMNS):
        raise UpdateError(f"ranking CSV {day}: unexpected columns {reader.fieldnames!r}")
    rows: dict[str, dict] = {}
    for row in reader:
        game_id = (row.get("ID") or "").strip()
        if not game_id.isdigit():
            continue
        rows[game_id] = row
    if len(rows) < TOP_N:
        raise UpdateError(f"ranking CSV {day}: only {len(rows)} games in the file")
    return rows


def read_structured_games(week: str) -> list[dict]:
    """Build the weekly ranking from two daily ranking snapshots.

    The weekly list "Week ending W" compares the snapshot from W + 1 day with
    the one 7 days before it, and keeps games with at least 200 ratings.
    Returns every candidate in rank order, with extra structured fields.
    """
    end = date.fromisoformat(week) + timedelta(days=1)
    start = end - timedelta(days=RANKINGS_PERIOD_DAYS)
    new_rows = read_ranking_csv(end.isoformat())
    old_rows = read_ranking_csv(start.isoformat())
    candidates = []
    for game_id, new in new_rows.items():
        old = old_rows.get(game_id)
        if old is None:
            continue
        try:
            new_rank = int(new["Rank"])
            old_rank = int(old["Rank"])
            ratings = int(new["Users rated"])
            old_ratings = int(old["Users rated"])
            average = float(new["Average"])
            old_average = float(old["Average"])
            geek = float(new["Bayes average"])
        except (TypeError, ValueError):
            continue
        if new_rank <= 0 or old_rank <= 0 or ratings < RANKINGS_MIN_RATINGS:
            continue
        if old_rank == new_rank:
            continue
        full_name = " ".join((new["Name"] or "").split())
        if not full_name or not 1 <= average <= 10:
            continue
        delta = old_rank - new_rank
        move = f"\u2191 {delta}" if delta > 0 else f"\u2193 {-delta}"
        year = (new.get("Year") or "").strip()
        candidates.append(
            (
                old_rank / new_rank,
                {
                    "id": game_id,
                    "name": shorten_name(full_name),
                    "full_name": full_name,
                    "avg": f"{average:.1f}",
                    "move": move,
                    "bgg_url": GAME_URL + game_id,
                    "year": int(year) if year.isdigit() else None,
                    "bgg_rank": new_rank,
                    "prev_bgg_rank": old_rank,
                    "geek_rating": round(geek, 3),
                    "ratings": ratings,
                    "new_ratings": max(ratings - old_ratings, 0),
                    "avg_change": round(average - old_average, 2),
                },
            )
        )
    candidates.sort(key=lambda item: -item[0])
    games = [game for _, game in candidates]
    for rank, game in enumerate(games, start=1):
        game["rank"] = rank
    return games


# --------------------------------------------------------------------------
# Covers
# --------------------------------------------------------------------------

W_FULL_IMG_RE = re.compile(r'<img\b[^>]*\bclass="[^"]*\bw--full\b')
FEATURED_LOOP_RE = re.compile(
    r"\{%-?\s*for g in games_list\s+limit:\s*(\d+)(.*?)\{%-?\s*endfor\s*-?%\}", re.S
)


def featured_cover_count(markup_path: Path = MARKUP_FILE) -> int:
    """Return how many covers the Full view draws with w--full.

    The count is read from the markup, not hardcoded: the first img with
    w--full sits in the Full view's top grid loop. If the Full view shows more
    or fewer featured games, the same number of covers stays high-res.
    """
    try:
        text = markup_path.read_text(encoding="utf-8")
    except OSError as exc:
        raise UpdateError(f"cannot read the markup to count w--full covers: {exc}") from exc
    counts = [
        int(match.group(1))
        for match in FEATURED_LOOP_RE.finditer(text)
        if W_FULL_IMG_RE.search(match.group(2))
    ]
    if not counts:
        raise UpdateError(
            f"no games_list loop with a w--full cover found in {markup_path.name}"
        )
    if len(set(counts)) != 1:
        raise UpdateError(
            f"more than one w--full cover count in {markup_path.name}: {counts}"
        )
    count = counts[0]
    if not 1 <= count <= COVER_N:
        raise UpdateError(
            f"the Full view draws {count} w--full covers, but data.json carries {COVER_N} covers"
        )
    return count


def fetch_cover(url: str) -> Image.Image:
    """Download one cover and return the full-size grayscale image."""
    raw = http_get(url, "image/*")
    try:
        with Image.open(io.BytesIO(raw)) as img:
            img = ImageOps.exif_transpose(img)
            grey = img.convert("L")
            if grey.width < 40 or grey.height < 40:
                raise UpdateError(f"cover image is too small ({grey.width} x {grey.height}): {url}")
            return grey
    except UpdateError:
        raise
    except Exception as exc:
        raise UpdateError(f"cannot read the cover image from {url}: {exc}") from exc


def square_cover(grey: Image.Image, target: int) -> Image.Image:
    """Crop a grayscale cover to a square of target px; never scale it up."""
    size = min(target, grey.width, grey.height)
    return ImageOps.fit(grey, (size, size), method=Image.Resampling.LANCZOS)


def encode_cover(square: Image.Image, quality: int) -> str:
    out = io.BytesIO()
    square.save(out, format="JPEG", quality=quality, optimize=True)
    return "data:image/jpeg;base64," + base64.b64encode(out.getvalue()).decode("ascii")


# --------------------------------------------------------------------------
# QR code
# --------------------------------------------------------------------------

def qr_matrix(url: str) -> list[list[bool]]:
    """Return the QR modules for url as rows of True (dark) and False (light)."""
    qr = segno.make(url, error=QR_ERROR, micro=False)
    return [[bool(cell) for cell in row] for row in qr.matrix]


def encode_qr(url: str, scale: int) -> str:
    """Return a pure black and white PNG data URI with whole-pixel modules."""
    qr = segno.make(url, error=QR_ERROR, micro=False)
    out = io.BytesIO()
    qr.save(out, kind="png", scale=scale, border=0, dark="#000000", light="#ffffff")
    return "data:image/png;base64," + base64.b64encode(out.getvalue()).decode("ascii")


def validate_qr(label: str, uri: str, scale: int, url: str) -> None:
    """Check that the QR data URI is a pure 1-bit PNG that encodes url."""
    if not isinstance(uri, str) or not uri.startswith("data:image/png;base64,"):
        raise UpdateError(f"{label}: QR is not a PNG data URI")
    try:
        raw = base64.b64decode(uri.split(",", 1)[1], validate=True)
    except Exception as exc:
        raise UpdateError(f"{label}: QR data is not valid base64") from exc
    matrix = qr_matrix(url)
    modules = len(matrix)
    expected = modules * scale
    try:
        with Image.open(io.BytesIO(raw)) as img:
            if img.mode not in ("1", "L"):
                raise UpdateError(f"{label}: QR PNG mode is {img.mode}, expected 1-bit")
            if img.size != (expected, expected):
                raise UpdateError(
                    f"{label}: QR is {img.size}, expected {expected}x{expected} ({modules} modules at {scale} px)"
                )
            grey = img.convert("L")
            values = set(grey.tobytes())
            if not values <= {0, 255}:
                raise UpdateError(f"{label}: QR has grey values: {sorted(values)[:5]}")
            px = grey.load()
            for row in range(modules):
                for col in range(modules):
                    want = 0 if matrix[row][col] else 255
                    for dy in range(scale):
                        for dx in range(scale):
                            if px[col * scale + dx, row * scale + dy] != want:
                                raise UpdateError(f"{label}: QR pixels do not match the code")
    except UpdateError:
        raise
    except Exception as exc:
        raise UpdateError(f"{label}: QR PNG cannot be read: {exc}") from exc


# --------------------------------------------------------------------------
# Payload check and output
# --------------------------------------------------------------------------

def validate(payload: dict, cover_sizes: list[int]) -> None:
    """Refuse anything that would put a wrong or broken screen on the device."""
    if len(cover_sizes) != COVER_N:
        raise UpdateError(f"expected {COVER_N} cover sizes, found {len(cover_sizes)}")
    week = payload.get("week", "")
    if not isinstance(week, str) or not WEEK_RE.match(week):
        raise UpdateError(f"bad week: {week!r}")
    try:
        date.fromisoformat(week)
    except ValueError as exc:
        raise UpdateError(f"bad week date: {week!r}") from exc

    list_id = payload.get("list_id", "")
    if not isinstance(list_id, str) or not list_id.isdigit():
        raise UpdateError(f"bad list_id: {list_id!r}")
    if not isinstance(payload.get("list_name"), str) or not payload["list_name"].strip():
        raise UpdateError("missing list_name")
    validate_qr("qr", payload.get("qr"), QR_OG_SCALE, QR_URL)
    validate_qr("qr_lg", payload.get("qr_lg"), QR_X_SCALE, QR_URL)

    games = payload.get("games")
    if not isinstance(games, list) or len(games) != TOP_N:
        count = len(games) if isinstance(games, list) else "none"
        raise UpdateError(f"expected {TOP_N} games, found {count}")

    seen = set()
    for index, game in enumerate(games, start=1):
        name = game.get("name", "")
        if not isinstance(name, str) or not 1 <= len(name) <= NAME_CHARS_FOR_TWO_LINES:
            raise UpdateError(f"game {index}: name {name!r} does not fit two lines")
        if not isinstance(game.get("full_name"), str) or not game["full_name"].strip():
            raise UpdateError(f"game {index}: missing full name")
        if name in seen:
            raise UpdateError(f"game {index}: duplicate game {name!r}")
        seen.add(name)

        if index > COVER_N:
            if "cover" in game:
                raise UpdateError(f"game {index}: cover is only for the top {COVER_N} games")
            continue

        cover = game.get("cover", "")
        if not isinstance(cover, str) or not cover.startswith("data:image/jpeg;base64,"):
            raise UpdateError(f"game {index}: cover is not a JPEG data URI")
        try:
            jpeg = base64.b64decode(cover.split(",", 1)[1], validate=True)
        except Exception as exc:
            raise UpdateError(f"game {index}: cover data is not valid base64") from exc
        if len(jpeg) < 500:
            raise UpdateError(f"game {index}: cover JPEG is suspiciously small ({len(jpeg)} bytes)")
        expected = cover_sizes[index - 1]
        try:
            with Image.open(io.BytesIO(jpeg)) as img:
                if img.size != (expected, expected) or img.mode != "L" or img.format != "JPEG":
                    raise UpdateError(
                        f"game {index}: cover is {img.size} {img.mode} {img.format}, "
                        f"expected {expected}x{expected} L JPEG"
                    )
        except UpdateError:
            raise
        except Exception as exc:
            raise UpdateError(f"game {index}: cover JPEG cannot be read: {exc}") from exc


def validate_full_list(week: str, games: list[dict]) -> None:
    """Check the full weekly list that goes to the site page and JSON."""
    if not isinstance(games, list) or len(games) < TOP_N:
        count = len(games) if isinstance(games, list) else "none"
        raise UpdateError(f"full list: expected at least {TOP_N} games, found {count}")
    for index, game in enumerate(games, start=1):
        if game.get("rank") != index:
            raise UpdateError(f"full list game {index}: rank is {game.get('rank')!r}")
        name = game.get("full_name", "")
        if not isinstance(name, str) or not name.strip():
            raise UpdateError(f"full list game {index}: missing full name")
        if not isinstance(game.get("avg"), str) or not AVG_RE.match(game["avg"]):
            raise UpdateError(f"full list game {index}: bad average {game.get('avg')!r}")
        move = game.get("move")
        if not isinstance(move, str) or not MOVE_RE.match(move):
            raise UpdateError(f"full list game {index}: bad move text {move!r}")
        url = game.get("bgg_url", "")
        if not isinstance(url, str) or not url.startswith(GAME_URL) or not url[len(GAME_URL):].isdigit():
            raise UpdateError(f"full list game {index}: bad BGG link {url!r}")
        cover = game.get("cover_url", "")
        if not isinstance(cover, str) or not cover.startswith(ALLOWED_IMAGE_HOST):
            raise UpdateError(f"full list game {index}: bad cover URL {cover!r}")
        validate_item_details(game, f"full list game {index}")


# --------------------------------------------------------------------------
# Main
# --------------------------------------------------------------------------

def _env_flag(name: str) -> bool:
    return os.environ.get(name, "").strip().lower() in ("1", "true", "yes", "on")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Build docs/data.json for the Trending board games TRMNL plugin."
    )
    parser.add_argument(
        "--list-id",
        default=os.environ.get("LIST_ID", "").strip() or None,
        help="BGG geeklist id to publish instead of the newest list",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        default=_env_flag("FORCE"),
        help="rebuild even if this week is already published",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        default=_env_flag("DRY_RUN"),
        help="check everything, but do not write any file",
    )
    parser.add_argument("--out", default=str(DEFAULT_OUT), help="path of data.json to write")
    args = parser.parse_args(argv)

    out_path = Path(args.out)
    try:
        if args.list_id:
            list_id = str(args.list_id).strip()
            if not list_id.isdigit():
                raise UpdateError(f"--list-id must be digits, got {list_id!r}")
            week, name = read_list_meta(list_id)
        else:
            list_id, week, name = find_newest_list()

        published_week = read_existing_week(out_path)
        if published_week == week and not args.force:
            print(f"Already published: week ending {week} (geeklist {list_id}). Nothing to do.")
            print("Tick 'force' in Run workflow, or pass --force, to rebuild this week.")
            return 0

        entries = read_list_items(list_id)
        entry_by_id = {str((e.get("item") or {}).get("id") or ""): e for e in entries}
        try:
            structured = read_structured_games(week)
            ordered_ids = [g["id"] for g in structured[: len(entries)]]
            if ordered_ids != list(entry_by_id.keys()):
                raise UpdateError("the ranking snapshots do not match the geeklist order")
            all_games = structured[: len(entries)]
            for game in all_games:
                entry = entry_by_id[game["id"]]
                game["cover_url"] = cover_url_of(entry, game["full_name"])
                game["art_url"] = art_url_of(entry, game["full_name"])
                game.update(list_item_details(entry.get("body") or "", game["full_name"]))
            print(
                f"Data source: beefsack/bgg-ranking-historicals "
                f"({(date.fromisoformat(week) + timedelta(days=1)).isoformat()} and "
                f"{(date.fromisoformat(week) - timedelta(days=RANKINGS_PERIOD_DAYS - 1)).isoformat()})"
            )
        except UpdateError as exc:
            print(f"Structured ranking data not used ({exc}); reading the BGG geeklist items instead.")
            all_games = read_games_from_entries(list_id, entries)
        add_descriptions(all_games)
        validate_full_list(week, all_games)
        top_games = all_games[:TOP_N]
        games = [
            {key: game[key] for key in ("name", "full_name", "description")}
            for game in top_games
        ]
        print(f"List: {name} (geeklist {list_id}, {len(all_games)} games)")
        for game in games:
            print(f"  {game['name']} | full name: {game['full_name']}")

        high_res_n = featured_cover_count()
        print(
            f"Full view draws {high_res_n} w--full covers: rankings 1 to {high_res_n} "
            f"use {HIGH_RES_SIZE} x {HIGH_RES_SIZE} px covers"
        )
        sources: list[Image.Image] = []
        for index, game in enumerate(top_games[:COVER_N], start=1):
            source_url = game.get("original_image_url") or game["cover_url"]
            if not isinstance(source_url, str) or not source_url.startswith(ALLOWED_IMAGE_HOST):
                raise UpdateError(f"rank {index}: bad cover source URL {source_url!r}")
            grey = fetch_cover(source_url)
            sources.append(grey)
            fitted = square_cover(grey, HIGH_RES_SIZE if index <= high_res_n else LOW_RES_SIZE)
            print(
                f"  Cover rank {index}: source {grey.width} x {grey.height} px, "
                f"stored {fitted.width} x {fitted.width} px"
            )
            if index <= high_res_n and fitted.width < HIGH_RES_SIZE:
                print(
                    f"  WARNING: rank {index} source is smaller than the drawn "
                    f"{HIGH_RES_SIZE} px cover; it would be scaled up on TRMNL X portrait"
                )

        square_cache: dict[tuple[int, int], Image.Image] = {}

        def fitted_cover(index: int, size: int) -> Image.Image:
            key = (index, size)
            if key not in square_cache:
                square_cache[key] = square_cover(sources[index], size)
            return square_cache[key]

        def build_candidate(sizes: list[int], quality: int) -> tuple[dict, bytes, list[int]]:
            encoded = []
            actual = []
            for index in range(COVER_N):
                square = fitted_cover(index, sizes[index])
                actual.append(square.width)
                encoded.append(encode_cover(square, quality))
            candidate = {
                "week": week,
                "list_id": list_id,
                "list_name": name,
                "qr": qr_og,
                "qr_lg": qr_x,
                "games": [
                    dict(game, cover=encoded[index]) if index < COVER_N else dict(game)
                    for index, game in enumerate(games)
                ],
            }
            validate(candidate, actual)
            return candidate, serialize(candidate), actual

        qr_og = encode_qr(QR_URL, QR_OG_SCALE)
        qr_x = encode_qr(QR_URL, QR_X_SCALE)
        print(f"QR code URL: {QR_URL} ({len(qr_matrix(QR_URL))} modules, {QR_OG_SCALE} px and {QR_X_SCALE} px modules)")

        payload = None
        data = None
        chosen_sizes = None
        for quality in COVER_QUALITIES:
            sizes = [HIGH_RES_SIZE if i < high_res_n else LOW_RES_SIZE for i in range(COVER_N)]
            candidate, blob, actual = build_candidate(sizes, quality)
            print(f"Cover JPEG quality {quality}: data.json would be {len(blob)} bytes")
            if len(blob) > MAX_PAYLOAD_BYTES:
                continue
            # Spend leftover budget on the rest: raise each remaining cover to
            # the high-res size when the whole payload still fits.
            for i in range(high_res_n, COVER_N):
                if sizes[i] >= HIGH_RES_SIZE:
                    continue
                trial_sizes = list(sizes)
                trial_sizes[i] = HIGH_RES_SIZE
                trial_candidate, trial_blob, trial_actual = build_candidate(trial_sizes, quality)
                if len(trial_blob) <= MAX_PAYLOAD_BYTES:
                    sizes, candidate, blob, actual = trial_sizes, trial_candidate, trial_blob, trial_actual
                    print(f"  Cover rank {i + 1} raised to {actual[i]} px (data.json {len(blob)} bytes)")
            payload, data, chosen_sizes = candidate, blob, actual
            break
        if data is None or payload is None or chosen_sizes is None:
            raise UpdateError(
                f"data.json stays over {MAX_PAYLOAD_BYTES} bytes even at the lowest cover quality"
            )
        print(f"Chosen covers: quality {quality}, " + ", ".join(
            f"rank {i + 1} {size} x {size} px" for i, size in enumerate(chosen_sizes)
        ))

        if args.dry_run:
            print("Dry run: all checks passed. No file was written.")
            return 0

        out_path.parent.mkdir(parents=True, exist_ok=True)
        write_site(out_path.parent, week, list_id, name, all_games)
        write_atomic(out_path, data)
        print(
            f"Wrote {out_path} ({len(data)} bytes), the full list at "
            f"{out_path.parent / 'w' / week} ({len(all_games)} games), and {out_path.parent / 'index.html'}."
        )
        return 0
    except (UpdateError, ValueError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        print(
            "Nothing was changed. The previous data.json (and the previous screen) stays in place.",
            file=sys.stderr,
        )
        return 1


if __name__ == "__main__":
    sys.exit(main())
