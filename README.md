# BGG Climbers for TRMNL

This repository updates the TRMNL "BGG Climbers" screen (plugin id 595183) every
week with no person and no AI in the loop. It is also the source of the public
TRMNL recipe for the same screen.

- A GitHub Action runs on a schedule. It finds the newest
  "BGG Climbers by Rank - Week ending YYYY-MM-DD" geeklist on BoardGameGeek,
  reads every game in it (all pages), and writes `docs/data.json`, the full
  weekly list on the Pages site, and the site pages. Rank, rating, year,
  previous rank, Geek Rating, rating count and rating change come from the
  structured daily CSV files in
  [beefsack/bgg-ranking-historicals](https://github.com/beefsack/bgg-ranking-historicals),
  the source the weekly geeklist is built from. The geeklist items are the
  fallback and supply the game order and art links. The item text also holds
  the weight, player counts (best and suggested) and playing time; the script
  reads those lines for every game and puts them in the weekly JSON and page.
  The BGG game details also supply each game's short description, which goes
  in the weekly JSON and page.
- `docs/data.json` holds the week, the list id, the top 10 game rows, the 10
  cover images as 144 x 144 grayscale JPEG data URIs, and two QR code PNG data
  URIs. TRMNL never fetches an image from BGG, so the "Not rendered yet"
  problem with BGG cover URLs cannot come back. The full list (75 games for
  week ending 2026-12-30) is in `docs/w/<week>/data.json` and
  `docs/w/<week>/index.html`.
- The TRMNL plugin uses **Strategy = Polling** with the Pages URL as its
  Polling URL. One shared Liquid template (`markup-shared.liquid`) holds all the
  markup for the four recipe views on TRMNL OG and TRMNL X (landscape and
  portrait): Full, Half H, Half V and Quadrant. Each view tab is a thin render
  call into that template, as TRMNL's Trending TV recipe does.
- The QR code in `data.json` opens the weekly list page on the Pages site:
  `https://darrenhinderer.github.io/bgg-climbers/` (this week). The page is
  headed "Trending board games". Each row is one BoardGameGeek link: the
  larger, uncropped cover art (BGG 350 px fit, full aspect) and the game name
  open the game's BoardGameGeek page together. Under the rating and move, the
  page shows the game's short description from BGG, and its weight, player
  counts (suggested and best) and playing time, read from the geeklist item
  text. The page also links to the
  week's BGG geeklist, the per-week JSON and the GitHub repo. Older weeks stay
  at `https://darrenhinderer.github.io/bgg-climbers/w/<week>/` and are listed
  on the home page.

No server, no TRMNL API key and no secrets are needed. The only thing that
changes in the TRMNL account is one edit of the plugin settings, form fields,
markup and icon.

## Data (`docs/data.json`)

| Field | Meaning |
| --- | --- |
| `week` | Week ending date of the list (`YYYY-MM-DD`) |
| `list_id` | BoardGameGeek geeklist id |
| `list_name` | Full geeklist title |
| `qr` | 87 x 87 px pure black and white PNG data URI (29 modules at 3 px) for TRMNL OG |
| `qr_lg` | 203 x 203 px pure black and white PNG data URI (29 modules at 7 px) for TRMNL X |
| `games` | Top 10 games in list order |

Each game row has `rank`, `name`, `full_name`, `avg`, `move` and `cover`.
`move` is a symbol and a number: `↑ 5` for a climb and `↓ 3` for a drop. The
arrow glyphs `↑` and `↓` exist in the TRMNL pixel fonts. The average rating uses
the short label `Avg 8.2`, because the TRMNL pixel fonts have no star glyph.
Both QR codes point to `https://darrenhinderer.github.io/bgg-climbers/`; they
come from the pure-Python `segno` package as 1-bit PNGs with whole-pixel modules.
The URL is short enough for a 29-module code, so the PNG sizes stay 87 x 87 px
and 203 x 203 px. The page for the week links to the BGG geeklist
(`https://boardgamegeek.com/geeklist/<list_id>`), so users can still reach the
forum post after they scan.

The script checks the payload against TRMNL's polling limit (combined data must
stay under 100 KB). It tries cover JPEG quality 75, 65, 55 and 45 and fails
without writing anything if the payload stays over 90 KB. The current file is
about 79 KB with 10 covers at quality 75.

## Screen options (custom field `layout`)

| Choice | Stored value | What the screen shows |
| --- | --- | --- |
| 5 games with covers | `covers` | The original look: top 5 games with covers (default) |
| 10 games, compact | `compact` | Top 10 games with small covers |
| 10 games, text only | `text` | Top 10 games, text only, no images |

With no field value, or any unknown value, the screen uses `covers`. The `text`
option never uses `cover`, `qr` or `qr_lg`: the file works with those fields
missing. TRMNL X Quadrant (OG and portrait) shows no cover in `compact` mode
because the tile is too narrow; all other views show a small cover.

Where a cover is at least 48 CSS px wide, the rank is a small black pill with
white text on the cover image, at its bottom right corner. A small rank column
stays where there is no cover (all `text` views, and Quadrant on OG and portrait)
or where the cover is too small for a badge (`compact` on OG and Quadrant, and
Half H landscape `compact`). The QR code shows in the Full view only, for the
`covers` and `compact` layouts, in the bottom right corner: under the list on
TRMNL OG (87 x 87 px) and beside the list at the bottom on TRMNL X (96 CSS px,
about 173 device px). It has no caption text. On every view the game name is the
largest text in its row, larger than the rank, move and average text.

## Files

| File | Purpose |
| --- | --- |
| `markup-shared.liquid` | Markup for the Shared tab: one Liquid template (`main`) with all the markup for the four views, the three layout options, the rank badge on covers and the corner QR code |
| `markup-full-polling.liquid` | Markup for the Full tab: thin render call (columns on OG, rows with QR code on X) |
| `markup-half-horizontal.liquid` | Markup for the Half H tab: thin render call (columns on OG, rows on X) |
| `markup-half-vertical.liquid` | Markup for the Half V tab: thin render call (rows with cover, name and "Avg X.X · move") |
| `markup-quadrant.liquid` | Markup for the Quadrant tab: thin render call (rows with rank, name and move; cover on X landscape and in compact mode) |
| `assets/icon.svg` | Plugin icon: plain board game meeple silhouette, black on transparent, 512 x 512 |
| `assets/icon.png` | PNG export of the icon (512 x 512, transparent) |
| `scripts/update.py` | Finds the newest list, reads all games, builds and checks `docs/data.json` and the site pages |
| `scripts/site_output.py` | Builds the site pages and the per-week JSON that `scripts/update.py` writes under `docs/`; also reads and checks the weight, player counts, playing time and BGG short description |
| `.github/workflows/update.yml` | Runs the script on a schedule or by hand |
| `docs/data.json` | The top 10 for TRMNL (written by the script; do not edit by hand) |
| `docs/index.html` | This week's full list page, the QR target (written by the script) |
| `docs/w/<week>/index.html` | Full list page for one week, with cover art (written by the script; older weeks are kept) |
| `docs/w/<week>/data.json` | Full weekly list as JSON: rank, name, avg, move, BGG link, large art link, plus `year`, `bgg_rank`, `prev_bgg_rank`, `geek_rating`, `ratings`, `new_ratings`, `avg_change`, `weight` (0–5, or `null`), `players_best` and `players_suggested` (text such as `5–6`, or `null`), `playing_time` (text such as `30 min` or `30–60 min`, or `null`), and `description` (short text from the BGG game page, or `null`) (written by the script) |
| `requirements.txt` | Python packages the script needs (Pillow, Segno) |

## Weekly run

The Action runs on Wednesdays at 18:17, 19:17, 20:17, 21:17, 22:17 and 23:17
UTC, plus a daily catch-up at 06:17 UTC. When a new "by Rank" list is posted it
reads every game, builds `docs/data.json`, `docs/index.html` and
`docs/w/<week>/`, and commits them. The structured weekly ranking uses the
daily snapshots from the day after the week ends and 7 days earlier; if those
snapshots are not there yet, or do not match the geeklist order, the script
falls back to the BGG geeklist items for the week. If the newest list is already published,
nothing changes. Older pages under `docs/w/` stay in place.

On any error the job fails, writes nothing, and the old `data.json` (and the old
screen) stays in place. The log names the failed step.

## Manual runs

**Actions -> Update BGG Climbers screen -> Run workflow** has three optional
inputs:

- `list_id`: publish a specific geeklist id instead of the newest list.
- `force`: rebuild even if that week is already published.
- `dry_run`: build and check everything but write no file.

No secrets are needed. The workflow uses the built-in `GITHUB_TOKEN`.

## TRMNL setup (one time)

Plugin **BGG Climbers** (id 595183): Strategy = **Polling**, Polling URL
`https://darrenhinderer.github.io/bgg-climbers/data.json`. Then paste one file
into each markup tab of the plugin (or of the public recipe). Fill **Shared
first**: it defines the template that every view tab calls.

| Tab | File |
| --- | --- |
| Shared | `markup-shared.liquid` (first) |
| Full | `markup-full-polling.liquid` |
| Half H | `markup-half-horizontal.liquid` |
| Half V | `markup-half-vertical.liquid` |
| Quadrant | `markup-quadrant.liquid` |

Paste this into the **Form Fields** editor (YAML). It keeps the existing
`author_bio` field and adds the `layout` select field. Select label/value pairs
must be unquoted YAML mappings, not quoted strings, or TRMNL rejects the field:

```yaml
- keyname: about
  name: About This Plugin
  category: games
  field_type: author_bio
  description: "Top 10 trending board games on BoardGameGeek each week, taken from the weekly BGG Climbers by Rank geeklist. Each row shows the rank, the game name, the average rating and the move (↑ climb, ↓ drop). The Full view shows a QR code that opens the full weekly list on the weekly list site. Choose 5 games with covers, 10 games with small covers, or 10 games text only. Data updates every week by itself; no API key is needed."
  github_url: https://github.com/darrenhinderer/bgg-climbers
  email_address: darren.hinderer@gmail.com
- keyname: layout
  name: Layout
  field_type: select
  description: "How many games to show and whether to show covers"
  options:
  - 5 games with covers: covers
  - 10 games, compact: compact
  - 10 games, text only: text
  default: covers
```

Upload `assets/icon.png` (or `assets/icon.svg`) as the plugin icon on the TRMNL
edit page.

TRMNL puts the Shared tab in front of every view tab before it renders. The
Shared file defines `{% template main %}` with the layout, the item loops and
the title bar; a view tab only calls `{% render "main", ... %}` and passes
`trmnl`, `games`, `week`, `qr`, `qr_lg`, the layout field value
(`trmnl.plugin_settings.custom_fields_values.layout`), the view name and the
item counts. The template gets its data as parameters; it uses no globals. It
reads the top-level `games`, `week`, `qr` and `qr_lg` variables that the TRMNL
renderer gives every tab. Do not rely on `merge_variables` inside
`{% render %}`: on the TRMNL renderer it arrives empty there.

A public recipe needs all four views, because people can place the recipe next
to others in a mashup. Each rendered view has one `layout` and one `title_bar`
that follows it, as the TRMNL framework requires. The markup uses framework
classes only, with no custom fonts or inline CSS.

## Troubleshooting

- **Screen did not change after Wednesday**: read the last Action run. If it is
  green with "Already published", BGG has not posted the new list yet; the next
  run picks it up. Then click **Force refresh** on the plugin settings page.
- **QR code opens the wrong week**: the QR points to the site home page, which
  always shows the newest week. The device QR is rebuilt with each `data.json`.
- **Plugin shows an error**: open
  `https://darrenhinderer.github.io/bgg-climbers/data.json` in a browser. It must
  show JSON.
- **The Action failed**: the log names the failed step (for example "GET ...
  returned HTTP 403"). Nothing was published and the device still shows the
  previous week.
