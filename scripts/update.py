#!/usr/bin/env python3
"""Build the screen data for the "BGG Climbers" TRMNL plugin.

What it does:
  1. Reads the "BGG Rank and Rating Climbers Index" geeklist on BoardGameGeek
     and picks the newest "BGG Climbers by Rank - Week ending YYYY-MM-DD" list.
  2. Reads every game of that list from the BoardGameGeek JSON API, page by
     page, and keeps the top 10 for the screen.
  3. Downloads the 10 covers and turns each one into a 144 x 144 grayscale JPEG
     data URI. TRMNL never has to fetch an image from BGG.
  4. Makes a black and white QR code (29 modules, whole pixels, no grey) that
     points to the BGG Climbers site (https://darrenhinderer.github.io/bgg-climbers/),
     at 87 px (for TRMNL OG) and 203 px (for TRMNL X), and adds both as PNG
     data URIs.
  5. Checks every value, then writes:
       docs/data.json                         the top 10, read by TRMNL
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
import html
import io
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from datetime import date
from pathlib import Path

import segno
from PIL import Image, ImageOps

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
TOP_N = 10                        # the data holds the top 10 climbers (5 for the
                                  # default layout, 10 for the dense layouts)
NAME_CHARS_FOR_TWO_LINES = 24     # longer names are shortened to fit the screen
IMAGE_SIZE = 144                  # px; matches w--36 h--36 in the markup

# Payload rules. TRMNL Polling accepts under 100 KB of data per URL; keep a
# margin so the file stays valid when TRMNL adds its envelope.
COVER_QUALITIES = (75, 65, 55, 45)  # lower the JPEG quality if the payload is too big
MAX_PAYLOAD_BYTES = 90 * 1024

# QR code: points to the BGG Climbers site. The URL stays short enough for a
# 29-module (version 3) code at whole-pixel scales: 87 px for TRMNL OG
# (800 x 480) and 203 px for TRMNL X (shown at 96 CSS px, about 173 device px
# on the 1.8x panel).
SITE_BASE = "https://darrenhinderer.github.io/bgg-climbers/"
QR_ERROR = "l"
QR_OG_SCALE = 3
QR_X_SCALE = 7
GEEKLIST_URL = "https://boardgamegeek.com/geeklist/"
GAME_URL = "https://boardgamegeek.com/boardgame/"
REPO_URL = "https://github.com/darrenhinderer/bgg-climbers"
QR_URL = SITE_BASE

LIST_NAME_RE = re.compile(r"^BGG Climbers by Rank - Week ending (\d{4}-\d{2}-\d{2})$")
WEEK_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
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


def read_games(list_id: str) -> list[dict]:
    """Read every game of a geeklist, in list order (rank 1 = first item)."""
    entries = read_list_items(list_id)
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
                "rank": position,
                "name": shorten_name(full_name),
                "full_name": full_name,
                "avg": f"{average:.1f}",
                "move": move_text(entry.get("body") or "", full_name),
                "bgg_url": GAME_URL + game_id,
                "cover_url": cover_url_of(entry, full_name),
            }
        )
    return games


# --------------------------------------------------------------------------
# Covers
# --------------------------------------------------------------------------

def fetch_cover(url: str) -> Image.Image:
    """Download one cover and return it as a square 144 x 144 grayscale image."""
    raw = http_get(url, "image/*")
    try:
        with Image.open(io.BytesIO(raw)) as img:
            img = ImageOps.exif_transpose(img)
            grey = img.convert("L")
            if grey.width < 40 or grey.height < 40:
                raise UpdateError(f"cover image is too small ({grey.width} x {grey.height}): {url}")
            return ImageOps.fit(grey, (IMAGE_SIZE, IMAGE_SIZE), method=Image.Resampling.LANCZOS)
    except UpdateError:
        raise
    except Exception as exc:
        raise UpdateError(f"cannot read the cover image from {url}: {exc}") from exc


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

def validate(payload: dict) -> None:
    """Refuse anything that would put a wrong or broken screen on the device."""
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
        if game.get("rank") != index:
            raise UpdateError(f"game {index}: rank is {game.get('rank')!r}")

        name = game.get("name", "")
        if not isinstance(name, str) or not 1 <= len(name) <= NAME_CHARS_FOR_TWO_LINES:
            raise UpdateError(f"game {index}: name {name!r} does not fit two lines")
        if not isinstance(game.get("full_name"), str) or not game["full_name"].strip():
            raise UpdateError(f"game {index}: missing full name")
        if name in seen:
            raise UpdateError(f"game {index}: duplicate game {name!r}")
        seen.add(name)

        if not isinstance(game.get("avg"), str) or not AVG_RE.match(game["avg"]):
            raise UpdateError(f"game {index}: bad average {game.get('avg')!r}")
        move = game.get("move")
        if not isinstance(move, str) or not MOVE_RE.match(move):
            raise UpdateError(f"game {index}: bad move text {move!r}, expected '\u2191 N' or '\u2193 N'")

        cover = game.get("cover", "")
        if not isinstance(cover, str) or not cover.startswith("data:image/jpeg;base64,"):
            raise UpdateError(f"game {index}: cover is not a JPEG data URI")
        try:
            jpeg = base64.b64decode(cover.split(",", 1)[1], validate=True)
        except Exception as exc:
            raise UpdateError(f"game {index}: cover data is not valid base64") from exc
        if len(jpeg) < 500:
            raise UpdateError(f"game {index}: cover JPEG is suspiciously small ({len(jpeg)} bytes)")
        try:
            with Image.open(io.BytesIO(jpeg)) as img:
                if img.size != (IMAGE_SIZE, IMAGE_SIZE) or img.mode != "L":
                    raise UpdateError(
                        f"game {index}: cover is {img.size} {img.mode}, "
                        f"expected {IMAGE_SIZE}x{IMAGE_SIZE} L"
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


def serialize(payload: dict) -> bytes:
    return (json.dumps(payload, ensure_ascii=False, indent=2) + "\n").encode("utf-8")


def read_existing_week(path: Path) -> str | None:
    try:
        existing = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    week = existing.get("week") if isinstance(existing, dict) else None
    return week if isinstance(week, str) else None


def write_if_changed(path: Path, content: bytes) -> None:
    if path.exists() and path.read_bytes() == content:
        return
    write_atomic(path, content)


def write_atomic(path: Path, content: bytes) -> None:
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_bytes(content)
    os.replace(tmp, path)


def week_url(week: str) -> str:
    return f"{SITE_BASE}w/{week}/"


def move_html(move: str) -> str:
    """Return the move text with a style class for climb or drop."""
    direction = "up" if move.startswith("\u2191") else "down"
    return f'<span class="move {direction}">{html.escape(move)}</span>'


def render_page(week: str, list_name: str, list_id: str, games: list[dict], archive: list[str], is_home: bool) -> str:
    """Build one static weekly list page, made for phones first."""
    rows = []
    for game in games:
        rows.append(
            "      <li class=\"row\">"
            f"<span class=\"rank\" aria-hidden=\"true\">{game['rank']}</span>"
            f"<img class=\"cover\" src=\"{html.escape(game['cover_url'])}\" alt=\"\" width=\"56\" height=\"56\" loading=\"lazy\" decoding=\"async\">"
            "<div class=\"body\">"
            f"<a class=\"game\" href=\"{html.escape(game['bgg_url'])}\">{html.escape(game['name'])}</a>"
            "<div class=\"meta\">"
            f"<span class=\"avg\">Avg {html.escape(game['avg'])}</span>"
            f"{move_html(game['move'])}"
            "</div>"
            "</div>"
            "</li>"
        )
    rows_html = "\n".join(rows)
    archive_html = ""
    if archive:
        links = "\n".join(
            f'      <li><a href="/w/{w}/">Week ending {w}</a></li>' for w in archive
        )
        archive_html = f"""
  <section class="archive">
    <h2>Earlier weeks</h2>
    <ul>
{links}
    </ul>
  </section>"""
    count = len(games)
    noun = "climber" if count == 1 else "climbers"
    geeklist = f"{GEEKLIST_URL}{list_id}"
    canonical = SITE_BASE if is_home else week_url(week)
    json_href = f"/w/{week}/data.json"
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>BGG Climbers - week ending {week}</title>
  <meta name="description" content="The {count} games that climbed the most on BoardGameGeek, week ending {week}.">
  <link rel="canonical" href="{canonical}">
  <style>
    :root {{
      --ink: #141414;
      --muted: #5c5a54;
      --paper: #f6f4ee;
      --card: #ffffff;
      --line: #e3dfd4;
      --accent: #1d5c45;
      --up: #1d5c45;
      --down: #9a3412;
    }}
    * {{ box-sizing: border-box; }}
    html {{ background: var(--paper); }}
    body {{
      margin: 0;
      color: var(--ink);
      background: var(--paper);
      font-family: system-ui, -apple-system, "Segoe UI", Roboto, Helvetica, Arial, sans-serif;
      font-size: 16px;
      line-height: 1.4;
      -webkit-text-size-adjust: 100%;
    }}
    .wrap {{ max-width: 720px; margin: 0 auto; padding: 28px 16px 48px; }}
    header {{ margin-bottom: 20px; }}
    .brand {{
      display: inline-block;
      font-size: 0.78rem;
      font-weight: 700;
      letter-spacing: 0.09em;
      text-transform: uppercase;
      color: var(--accent);
      text-decoration: none;
    }}
    h1 {{ margin: 8px 0 6px; font-size: 1.55rem; line-height: 1.15; letter-spacing: -0.02em; }}
    .date {{ white-space: nowrap; }}
    .lede {{ margin: 0; color: var(--muted); font-size: 0.98rem; }}
    .list {{
      list-style: none;
      margin: 20px 0 0;
      padding: 0;
      background: var(--card);
      border: 1px solid var(--line);
      border-radius: 14px;
      overflow: hidden;
    }}
    .row {{
      display: grid;
      grid-template-columns: 1.6rem 3.5rem minmax(0, 1fr);
      gap: 10px;
      align-items: center;
      padding: 12px 14px;
      border-bottom: 1px solid var(--line);
    }}
    .row:last-child {{ border-bottom: 0; }}
    .rank {{
      color: var(--muted);
      font-size: 0.85rem;
      font-variant-numeric: tabular-nums;
      text-align: right;
    }}
    .cover {{
      display: block;
      width: 3.5rem;
      height: 3.5rem;
      object-fit: cover;
      border-radius: 8px;
      background: var(--line);
      border: 1px solid var(--line);
    }}
    .game {{
      color: var(--ink);
      font-weight: 700;
      font-size: 1.02rem;
      text-decoration: none;
      overflow-wrap: anywhere;
    }}
    .game:hover, .game:focus {{ color: var(--accent); text-decoration: underline; }}
    .meta {{
      margin-top: 3px;
      color: var(--muted);
      font-size: 0.86rem;
      font-variant-numeric: tabular-nums;
    }}
    .avg {{ margin-right: 10px; }}
    .move {{ font-weight: 600; }}
    .move.up {{ color: var(--up); }}
    .move.down {{ color: var(--down); }}
    .actions {{
      display: flex;
      flex-wrap: wrap;
      gap: 10px;
      margin-top: 22px;
    }}
    .button {{
      display: inline-block;
      padding: 11px 16px;
      border-radius: 10px;
      font-weight: 600;
      font-size: 0.95rem;
      text-decoration: none;
      color: #fff;
      background: var(--accent);
    }}
    .button.secondary {{
      color: var(--ink);
      background: var(--card);
      border: 1px solid var(--line);
    }}
    .foot {{
      margin-top: 26px;
      color: var(--muted);
      font-size: 0.86rem;
    }}
    .foot a {{ color: var(--accent); }}
    .archive {{ margin-top: 30px; }}
    .archive h2 {{ margin: 0 0 8px; font-size: 1rem; }}
    .archive ul {{ margin: 0; padding: 0; list-style: none; }}
    .archive li {{ margin: 0 0 6px; }}
    .archive a {{ color: var(--accent); font-weight: 600; text-decoration: none; }}
    .archive a:hover {{ text-decoration: underline; }}
    @media (min-width: 640px) {{
      .wrap {{ padding: 44px 24px 64px; }}
      h1 {{ font-size: 2.3rem; }}
      .row {{ grid-template-columns: 2rem 4rem minmax(0, 1fr); gap: 12px; padding: 14px 18px; }}
      .cover {{ width: 4rem; height: 4rem; }}
      .game {{ font-size: 1.08rem; }}
      .meta {{ font-size: 0.9rem; }}
    }}
  </style>
</head>
<body>
  <div class="wrap">
    <header>
      <a class="brand" href="/">BGG Climbers</a>
      <h1>Week ending <span class="date">{week}</span></h1>
      <p class="lede">{count} {noun} on BoardGameGeek this week, in rank order. Tap a game to open its BoardGameGeek page.</p>
    </header>
    <ol class="list">
{rows_html}
    </ol>
    <div class="actions">
      <a class="button" href="{html.escape(geeklist)}">Open the BGG geeklist</a>
      <a class="button secondary" href="{json_href}">JSON data</a>
    </div>
    <p class="foot">
      Source: {html.escape(list_name)} on BoardGameGeek.
      The BGG Climbers TRMNL plugin is on
      <a href="{REPO_URL}">GitHub</a>.
    </p>{archive_html}
  </div>
</body>
</html>
"""


def write_site(out_dir: Path, week: str, list_id: str, list_name: str, games: list[dict]) -> None:
    """Write the full weekly list JSON and page, and the home page for this week."""
    full_games = [
        {
            "rank": game["rank"],
            "name": game["full_name"],
            "avg": game["avg"],
            "move": game["move"],
            "bgg_url": game["bgg_url"],
            "cover_url": game["cover_url"],
        }
        for game in games
    ]
    week_dir = out_dir / "w" / week
    week_dir.mkdir(parents=True, exist_ok=True)
    week_json = {
        "week": week,
        "list_id": list_id,
        "list_name": list_name,
        "list_url": GEEKLIST_URL + list_id,
        "count": len(full_games),
        "games": full_games,
    }
    write_if_changed(week_dir / "data.json", serialize(week_json))

    older = sorted(
        (
            path.name
            for path in (out_dir / "w").iterdir()
            if path.is_dir() and WEEK_RE.match(path.name) and path.name != week
            and (path / "index.html").exists()
        ),
        reverse=True,
    )
    write_if_changed(
        week_dir / "index.html",
        render_page(week, list_name, list_id, full_games, older, is_home=False).encode("utf-8"),
    )
    write_if_changed(
        out_dir / "index.html",
        render_page(week, list_name, list_id, full_games, older, is_home=True).encode("utf-8"),
    )


# --------------------------------------------------------------------------
# Main
# --------------------------------------------------------------------------

def _env_flag(name: str) -> bool:
    return os.environ.get(name, "").strip().lower() in ("1", "true", "yes", "on")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Build docs/data.json for the BGG Climbers TRMNL plugin."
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

        all_games = read_games(list_id)
        validate_full_list(week, all_games)
        games = [dict(game) for game in all_games[:TOP_N]]
        print(f"List: {name} (geeklist {list_id}, {len(all_games)} games)")
        for game in games:
            print(
                f"  #{game['rank']} {game['name']} | avg {game['avg']} | "
                f"{game['move']} | full name: {game['full_name']}"
            )

        squares = [fetch_cover(game.pop("cover_url")) for game in games]
        qr_og = encode_qr(QR_URL, QR_OG_SCALE)
        qr_x = encode_qr(QR_URL, QR_X_SCALE)
        print(f"QR code URL: {QR_URL} ({len(qr_matrix(QR_URL))} modules, {QR_OG_SCALE} px and {QR_X_SCALE} px modules)")

        payload = None
        data = None
        for quality in COVER_QUALITIES:
            candidate = {
                "week": week,
                "list_id": list_id,
                "list_name": name,
                "qr": qr_og,
                "qr_lg": qr_x,
                "games": [
                    dict(game, cover=encode_cover(square, quality))
                    for game, square in zip(games, squares)
                ],
            }
            validate(candidate)
            blob = serialize(candidate)
            print(f"Cover JPEG quality {quality}: data.json would be {len(blob)} bytes")
            if len(blob) <= MAX_PAYLOAD_BYTES:
                payload, data = candidate, blob
                break
        if data is None or payload is None:
            raise UpdateError(
                f"data.json stays over {MAX_PAYLOAD_BYTES} bytes even at the lowest cover quality"
            )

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
    except UpdateError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        print(
            "Nothing was changed. The previous data.json (and the previous screen) stays in place.",
            file=sys.stderr,
        )
        return 1


if __name__ == "__main__":
    sys.exit(main())
