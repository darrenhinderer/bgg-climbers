"""Static Pages site output for the Trending Board Games TRMNL plugin.

Builds the weekly list page, the home page and the per-week JSON that the
script in update.py writes under docs/.
"""

from __future__ import annotations

import html
import json
import os
import re
import time
import urllib.error
import urllib.request
from pathlib import Path

SITE_BASE = "https://darrenhinderer.github.io/trending-board-games/"
GEEKLIST_URL = "https://boardgamegeek.com/geeklist/"
REPO_URL = "https://github.com/darrenhinderer/trending-board-games"
WEEK_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")

# Lines in a geeklist item body written by the weekly list author.
WEIGHT_RE = re.compile(r"^Weight: (\d+(?:\.\d+)?) / 5 \(\d+ weight ratings?\)$")
PLAYERS_RE = re.compile(r"^Players: best (.+?), suggested (.+?) \((\d+) votes?\)$")
TIME_RE = re.compile(r"^Playing time: (\d+(?:[\u2013-]\d+)?) min$")
RANGE = r"\d+(?:[\u2013-]\d+)?"
DESCRIPTION_MAX = 300
API_BASES = ("https://boardgamegeek.com", "https://api.geekdo.com")
USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)


def list_item_details(body: str, full_name: str) -> dict:
    """Read weight, player counts and playing time from the list item text.

    A line that is not there gives None. A line that is there but in another
    shape raises ValueError, so a format change stops the run.
    """
    details = {"weight": None, "players_best": None, "players_suggested": None, "playing_time": None}
    for raw in (body or "").splitlines():
        line = re.sub(r"^\[b\]|\[/b\]$", "", raw.strip())
        if line.startswith("Weight:"):
            match = WEIGHT_RE.match(line)
            if not match:
                raise ValueError(f"{full_name}: cannot read the weight: {line[:80]!r}")
            details["weight"] = float(match.group(1))
        elif line.startswith("Players:"):
            match = PLAYERS_RE.match(line)
            if not match:
                raise ValueError(f"{full_name}: cannot read the player counts: {line[:80]!r}")
            details["players_best"] = match.group(1).strip()
            details["players_suggested"] = match.group(2).strip()
        elif line.startswith("Playing time:"):
            match = TIME_RE.match(line)
            if not match:
                raise ValueError(f"{full_name}: cannot read the playing time: {line[:80]!r}")
            details["playing_time"] = match.group(1) + " min"
    return details


def validate_item_details(game: dict, label: str) -> None:
    """Check the weight, player counts, playing time and description of one weekly game."""
    for key in ("weight", "players_best", "players_suggested", "playing_time"):
        if key not in game:
            raise ValueError(f"{label}: missing {key}")
    weight = game["weight"]
    if weight is not None and (
        not isinstance(weight, (int, float)) or isinstance(weight, bool) or not 0 < weight <= 5
    ):
        raise ValueError(f"{label}: bad weight {weight!r}")
    for key, name in (("players_best", "best player count"), ("players_suggested", "suggested player count")):
        value = game[key]
        if value is not None and (
            not isinstance(value, str) or not re.fullmatch(rf"{RANGE}(?:, {RANGE})*", value)
        ):
            raise ValueError(f"{label}: bad {name} {value!r}")
    playing = game["playing_time"]
    if playing is not None and (
        not isinstance(playing, str) or not re.fullmatch(rf"{RANGE} min", playing)
    ):
        raise ValueError(f"{label}: bad playing time {playing!r}")
    if "description" not in game:
        raise ValueError(f"{label}: missing description")
    desc = game["description"]
    if desc is not None and (
        not isinstance(desc, str) or not desc.strip() or len(desc) > DESCRIPTION_MAX
        or "<" in desc or ">" in desc
    ):
        raise ValueError(f"{label}: bad description {desc!r}")


def validate_description(game: dict, label: str) -> None:
    """Check the short BGG description of one weekly game."""
    if "description" not in game:
        raise ValueError(f"{label}: missing description")
    desc = game["description"]
    if desc is not None and (
        not isinstance(desc, str) or not desc.strip() or len(desc) > DESCRIPTION_MAX
        or "<" in desc or ">" in desc
    ):
        raise ValueError(f"{label}: bad description {desc!r}")


def item_description(data: dict, full_name: str, game_id: str) -> str | None:
    """Read the short BGG description for one game, as plain text."""
    item = data.get("item") if isinstance(data, dict) else None
    if not isinstance(item, dict) or str(item.get("id")) != game_id:
        raise ValueError(f"{full_name}: game {game_id} not in the BGG geekitems answer")
    value = item.get("short_description")
    if value is None:
        return None
    if not isinstance(value, str):
        raise ValueError(f"{full_name}: bad BGG description {value!r}")
    text = " ".join(html.unescape(value).split())
    if not text:
        return None
    if len(text) > DESCRIPTION_MAX or "<" in text or ">" in text:
        raise ValueError(f"{full_name}: odd BGG description {text[:80]!r}")
    return text


def _get_json(path: str):
    """Fetch one BGG JSON path, trying the two API domains."""
    errors = []
    for base in API_BASES:
        url = base + path
        for attempt in range(1, 4):
            request = urllib.request.Request(
                url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"}
            )
            try:
                with urllib.request.urlopen(request, timeout=30) as response:
                    if response.status != 200:
                        raise ValueError(f"GET {url} returned HTTP {response.status}")
                    return json.loads(response.read().decode("utf-8"))
            except urllib.error.HTTPError as exc:
                errors.append(f"GET {url} returned HTTP {exc.code}")
                if exc.code not in (429, 500, 502, 503, 504):
                    break
            except (urllib.error.URLError, TimeoutError, OSError, ValueError) as exc:
                errors.append(f"GET {url} failed: {exc}")
            if attempt < 3:
                time.sleep(2 * attempt)
    raise ValueError(errors[-1] if errors else f"GET {path} failed")


def item_original_image(data: dict, full_name: str, game_id: str) -> str | None:
    """Read the original (full size) BGG image URL for one game, if present."""
    item = data.get("item") if isinstance(data, dict) else None
    if not isinstance(item, dict) or str(item.get("id")) != game_id:
        raise ValueError(f"{full_name}: game {game_id} not in the BGG geekitems answer")
    images = item.get("images") if isinstance(item.get("images"), dict) else {}
    value = images.get("original")
    if not isinstance(value, str) or not value.startswith("https://cf.geekdo-images.com/"):
        return None
    return value


def read_description(game_id: str, full_name: str) -> tuple[str | None, str | None]:
    """Read the short BGG description and original image URL for one game."""
    data = _get_json(f"/api/geekitems?objectid={game_id}&objecttype=thing")
    time.sleep(0.15)
    return item_description(data, full_name, game_id), item_original_image(data, full_name, game_id)


def add_descriptions(games: list[dict]) -> None:
    """Add and check the short BGG description and original cover URL for every weekly game."""
    for game in games:
        game_id = str(game.get("bgg_url", "")).rsplit("/", 1)[-1]
        full_name = game.get("full_name") or ""
        if not game_id.isdigit():
            raise ValueError(f"{full_name or 'game'}: bad BGG link {game.get('bgg_url')!r}")
        description, original_image = read_description(game_id, full_name)
        game["description"] = description
        validate_description(game, f"full list game {game.get('rank')}")
        game["original_image_url"] = original_image


def description_html(game: dict) -> str:
    """Return the short BGG description line for one game."""
    text = game.get("description")
    if not text:
        return ""
    return f'<span class="desc">{html.escape(text)}</span>'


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


def details_html(game: dict) -> str:
    """Return the weight, player counts and playing time line for one game."""
    parts = []
    weight = game.get("weight")
    if weight is not None:
        parts.append(f"Weight {weight:.2f}/5")
    best = game.get("players_best")
    suggested = game.get("players_suggested")
    if best and suggested:
        parts.append(f"Players {suggested}, best {best}")
    elif best:
        parts.append(f"Players: best {best}")
    elif suggested:
        parts.append(f"Players {suggested}")
    playing = game.get("playing_time")
    if playing:
        parts.append(playing)
    if not parts:
        return ""
    return f'<span class="details">{html.escape(" \u00b7 ".join(parts))}</span>'


def render_page(week: str, list_name: str, list_id: str, games: list[dict], archive: list[str], is_home: bool) -> str:
    """Build one static weekly list page, made for phones first."""
    rows = []
    for game in games:
        rows.append(
            "      <li class=\"row\">"
            f"<span class=\"rank\" aria-hidden=\"true\">{game['rank']}</span>"
            f"<a class=\"game\" href=\"{html.escape(game['bgg_url'])}\">"
            f"<img class=\"cover\" src=\"{html.escape(game['cover_url'])}\" alt=\"\" loading=\"lazy\" decoding=\"async\">"
            "<span class=\"info\">"
            f"<span class=\"title\">{html.escape(game['name'])}</span>"
            f"{description_html(game)}"
            "<span class=\"meta\">"
            f"<span class=\"avg\">Avg {html.escape(game['avg'])}</span>"
            f"{move_html(game['move'])}"
            "</span>"
            f"{details_html(game)}"
            "</span>"
            "</a>"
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
    geeklist = f"{GEEKLIST_URL}{list_id}"
    canonical = SITE_BASE if is_home else week_url(week)
    json_href = f"/w/{week}/data.json"
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>Trending Board Games - week ending {week}</title>
  <meta name="description" content="The {count} trending board games on BoardGameGeek, week ending {week}.">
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
    .week {{ margin: 0 0 4px; font-size: 1rem; font-weight: 600; }}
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
      grid-template-columns: 1.6rem minmax(0, 1fr);
      gap: 8px;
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
    .game {{
      display: grid;
      grid-template-columns: auto minmax(0, 1fr);
      gap: 12px;
      align-items: center;
      color: inherit;
      text-decoration: none;
    }}
    .cover {{
      display: block;
      width: 6rem;
      max-width: 100%;
      height: auto;
      border-radius: 8px;
      background: var(--line);
      box-shadow: 0 1px 3px rgba(20, 20, 20, 0.18);
    }}
    .info {{ min-width: 0; }}
    .title {{
      display: block;
      color: var(--ink);
      font-weight: 700;
      font-size: 1.02rem;
      overflow-wrap: anywhere;
    }}
    .game:hover .title, .game:focus .title {{ color: var(--accent); text-decoration: underline; }}
    .desc {{
      display: block;
      margin-top: 2px;
      color: var(--muted);
      font-size: 0.84rem;
      line-height: 1.3;
      overflow-wrap: anywhere;
    }}
    .meta {{
      display: block;
      margin-top: 4px;
      color: var(--muted);
      font-size: 0.86rem;
      font-variant-numeric: tabular-nums;
    }}
    .avg {{ margin-right: 10px; }}
    .details {{
      display: block;
      margin-top: 3px;
      color: var(--muted);
      font-size: 0.78rem;
      line-height: 1.3;
      font-variant-numeric: tabular-nums;
    }}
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
      .week {{ font-size: 1.1rem; }}
      .row {{ grid-template-columns: 2rem minmax(0, 1fr); gap: 10px; padding: 14px 18px; }}
      .cover {{ width: 9rem; }}
      .title {{ font-size: 1.08rem; }}
      .desc {{ font-size: 0.9rem; }}
      .meta {{ font-size: 0.9rem; }}
      .details {{ font-size: 0.84rem; }}
    }}
  </style>
</head>
<body>
  <div class="wrap">
    <header>
      <h1>Trending Board Games</h1>
      <p class="week">Week ending <span class="date">{week}</span></p>
      <p class="lede">{count} trending board games on BoardGameGeek this week, in rank order. Tap a game or its cover to open its BoardGameGeek page.</p>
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
      The Trending Board Games TRMNL plugin is on
      <a href="{REPO_URL}">GitHub</a>.
    </p>{archive_html}
  </div>
</body>
</html>
"""


def write_site(out_dir: Path, week: str, list_id: str, list_name: str, games: list[dict]) -> None:
    """Write the full weekly list JSON and page, and the home page for this week."""
    full_games = []
    for game in games:
        item = {
            "rank": game["rank"],
            "name": game["full_name"],
            "avg": game["avg"],
            "move": game["move"],
            "bgg_url": game["bgg_url"],
            "cover_url": game.get("art_url") or game["cover_url"],
        }
        for key in (
            "year", "bgg_rank", "prev_bgg_rank", "geek_rating", "ratings", "new_ratings", "avg_change",
            "weight", "players_best", "players_suggested", "playing_time", "description",
        ):
            if key in game:
                item[key] = game[key]
        full_games.append(item)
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
