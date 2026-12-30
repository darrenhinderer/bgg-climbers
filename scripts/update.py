#!/usr/bin/env python3
"""Build the screen data for the "BGG Climbers" TRMNL plugin.

What it does:
  1. Reads the "BGG Rank and Rating Climbers Index" geeklist on BoardGameGeek
     and picks the newest "BGG Climbers by Rank - Week ending YYYY-MM-DD" list.
  2. Reads the top 5 games of that list from the BoardGameGeek JSON API.
  3. Downloads the 5 covers and turns each one into a 144 x 144 grayscale JPEG
     data URI. TRMNL never has to fetch an image from BGG.
  4. Checks every value, then writes docs/data.json (read by the TRMNL plugin
     with the Polling strategy) and docs/index.html.

Safety: if anything fails or looks wrong, the script exits with an error and
writes nothing. The previous docs/data.json stays in place, so TRMNL keeps
showing the previous screen.

Needs only the Python standard library and Pillow.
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

# Screen rules (same as the approved screen).
TOP_N = 5
MOVE_UP_FROM = 10                 # climb of 10+ places shows "up N", else "#a to #b"
NAME_CHARS_FOR_TWO_LINES = 24     # longer names are shortened to fit two lines
IMAGE_SIZE = 144                  # px; matches w--36 h--36 in the markup

# Payload rules. TRMNL Polling allows up to 100 KB of data per URL.
COVER_QUALITIES = (75, 65, 55)    # lower the JPEG quality if the payload is too big
MAX_PAYLOAD_BYTES = 90 * 1024

LIST_NAME_RE = re.compile(r"^BGG Climbers by Rank - Week ending (\d{4}-\d{2}-\d{2})$")
WEEK_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
MOVE_RE = re.compile(r"^(up \d+|#\d+ to #\d+)$")
AVG_RE = re.compile(r"^\d{1,2}\.\d$")
CLIMB_RE = re.compile(r"Climbed (\d+) places?: #(\d+) (?:\u2192|->) #(\d+)")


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
    """Read "Climbed N places: #before -> #after" and return the screen text."""
    first_line = body.split("\n", 1)[0].strip()
    match = CLIMB_RE.search(first_line)
    if not match:
        raise UpdateError(
            f"{full_name}: cannot read the climb from the list item text: {first_line[:80]!r}"
        )
    climb, before, after = (int(group) for group in match.groups())
    if climb < 1 or before - after != climb:
        raise UpdateError(f"{full_name}: climb text does not add up: {first_line[:80]!r}")
    return f"up {climb}" if climb >= MOVE_UP_FROM else f"#{before} to #{after}"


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


def read_top_games(list_id: str) -> list[dict]:
    """Read the first TOP_N games of a geeklist, in list order."""
    data = api_get(f"/api/listitem?listid={list_id}&page=1")
    items = data.get("data")
    if not isinstance(items, list) or len(items) < TOP_N:
        count = len(items) if isinstance(items, list) else "none"
        raise UpdateError(f"geeklist {list_id}: expected at least {TOP_N} items, got {count}")

    games = []
    for position, entry in enumerate(items[:TOP_N], start=1):
        item = entry.get("item") or {}
        full_name = " ".join((item.get("name") or "").split())
        if not full_name:
            raise UpdateError(f"item {position} of geeklist {list_id} has no game name")

        stats = entry.get("stats") or {}
        average = stats.get("average")
        if not isinstance(average, (int, float)) or isinstance(average, bool) or not 1 <= average <= 10:
            raise UpdateError(f"{full_name}: average rating is missing or odd: {average!r}")

        games.append(
            {
                "rank": position,
                "name": shorten_name(full_name),
                "full_name": full_name,
                "avg": f"{average:.1f}",
                "move": move_text(entry.get("body") or "", full_name),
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
            raise UpdateError(f"game {index}: bad move text {move!r}")
        if move.startswith("up "):
            if int(move.split()[1]) < MOVE_UP_FROM:
                raise UpdateError(
                    f"game {index}: a climb under {MOVE_UP_FROM} must show '#a to #b', got {move!r}"
                )
        else:
            before, after = (int(part) for part in re.findall(r"#(\d+)", move))
            if not 0 < before - after < MOVE_UP_FROM:
                raise UpdateError(f"game {index}: move {move!r} does not fit the rule")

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


def serialize(payload: dict) -> bytes:
    return (json.dumps(payload, ensure_ascii=False, indent=2) + "\n").encode("utf-8")


def read_existing_week(path: Path) -> str | None:
    try:
        existing = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    week = existing.get("week") if isinstance(existing, dict) else None
    return week if isinstance(week, str) else None


def write_atomic(path: Path, content: bytes) -> None:
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_bytes(content)
    os.replace(tmp, path)


def write_index(path: Path, payload: dict) -> None:
    """Write a small status page. It is not used by TRMNL; it shows Pages is live."""
    rows = "\n".join(
        "      <tr><td>{rank}</td><td>{name}</td><td>{avg}</td><td>{move}</td></tr>".format(
            rank=game["rank"],
            name=html.escape(game["name"]),
            avg=html.escape(game["avg"]),
            move=html.escape(game["move"]),
        )
        for game in payload["games"]
    )
    document = f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>BGG Climbers - week ending {payload["week"]}</title>
  <style>
    body {{ font-family: system-ui, sans-serif; margin: 24px; color: #111; }}
    td, th {{ padding: 4px 12px 4px 0; text-align: left; }}
  </style>
</head>
<body>
  <h1>BGG Climbers</h1>
  <p>Week ending {payload["week"]} (geeklist <a href="https://boardgamegeek.com/geeklist/{payload["list_id"]}">{payload["list_id"]}</a>).</p>
  <p>This page is written by <code>scripts/update.py</code>. The TRMNL plugin reads
  <a href="data.json">data.json</a> from this site.</p>
  <table>
    <thead><tr><th>Rank</th><th>Game</th><th>Avg</th><th>Move</th></tr></thead>
    <tbody>
{rows}
    </tbody>
  </table>
</body>
</html>
"""
    content = document.encode("utf-8")
    if path.exists() and path.read_bytes() == content:
        return
    write_atomic(path, content)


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

        games = read_top_games(list_id)
        print(f"List: {name} (geeklist {list_id})")
        for game in games:
            print(
                f"  #{game['rank']} {game['name']} | avg {game['avg']} | "
                f"{game['move']} | full name: {game['full_name']}"
            )

        squares = [fetch_cover(game.pop("cover_url")) for game in games]

        payload = None
        data = None
        for quality in COVER_QUALITIES:
            candidate = {
                "week": week,
                "list_id": list_id,
                "list_name": name,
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
        write_atomic(out_path, data)
        write_index(out_path.parent / "index.html", payload)
        print(f"Wrote {out_path} ({len(data)} bytes) and {out_path.parent / 'index.html'}.")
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
