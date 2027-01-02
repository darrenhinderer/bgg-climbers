# Trending Board Games for TRMNL

This repository updates the TRMNL **Trending Board Games** screen (plugin id
595183) every week with no person and no AI in the loop. It is also the source
of the public TRMNL recipe for the same screen.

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
  in the weekly JSON, the site page and the top 16 in `docs/data.json`.
- `docs/data.json` holds the week, the list id, the top 16 game rows, the 5
  cover images for ranks 1 to 5 as grayscale JPEG data URIs (see **Cover
  sizes** below), and two QR code PNG data URIs. TRMNL never fetches an image
  from BGG, so the "Not rendered yet"
  problem with BGG cover URLs cannot come back. The full list (75 games for
  week ending 2026-12-30) is in `docs/w/<week>/data.json` and
  `docs/w/<week>/index.html`. The weekly JSON has no embedded JPEG data: its
  game rows hold the `cover_url` link to the larger BGG art, not a data URI.
- The TRMNL plugin uses **Strategy = Polling** with the Pages URL as its
  Polling URL. One shared Liquid template (`markup-shared.liquid`) holds all the
  markup for the four recipe views on TRMNL OG and TRMNL X (landscape and
  portrait): Full, Half H, Half V and Quadrant. Each view tab is a thin render
  call into that template, as TRMNL's Trending TV recipe does.
- The QR code in `data.json` opens the weekly list page on the Pages site:
  `https://darrenhinderer.github.io/trending-board-games/` (this week). The page
  is headed "Trending Board Games". Each row is one BoardGameGeek link: the
  larger, uncropped cover art (BGG 350 px fit, full aspect) and the game name
  open the game's BoardGameGeek page together. Under the rating and move, the
  page shows the game's short description from BGG, and its weight, player
  counts (suggested and best) and playing time, read from the geeklist item
  text. The page also links to the week's BGG geeklist, the per-week JSON and
  the GitHub repo. Older weeks stay at
  `https://darrenhinderer.github.io/trending-board-games/w/<week>/` and are
  listed on the home page.

No server, no TRMNL API key and no secrets are needed. The only thing that
changes in the TRMNL account is one edit of the plugin settings, form fields,
markup and icon.

## Data (`docs/data.json`)

| Field | Meaning |
| --- | --- |
| `week` | Week ending date of the list (`YYYY-MM-DD`) |
| `list_id` | BoardGameGeek geeklist id |
| `list_name` | Full geeklist title |
| `qr` | 99 x 99 px pure black and white PNG data URI (33 modules at 3 px) for TRMNL OG |
| `qr_lg` | 231 x 231 px pure black and white PNG data URI (33 modules at 7 px) for TRMNL X |
| `games` | Top 16 games in list order |

Each game row has `name`, `full_name` and `description`. Games 1 to 5 also
have `cover`; games 6 to 16 show as titles only, so they carry no cover data.
The plugin screen shows `full_name` in every title, and uses `name` only when
`full_name` is empty. `description` is the BGG short description with
whitespace normalized, up to 300 characters, or `null` when BGG has none. The
plugin screen shows no rating or move numbers. The rank numbers 5 to 16 in the
Full strip come from the list order, so `docs/data.json` does not carry
`rank`, `avg`, `move` or `bgg_url`.
The full weekly JSON keeps those fields. Both QR codes point to
`https://darrenhinderer.github.io/trending-board-games/`;
they come from the pure-Python `segno` package as 1-bit PNGs with whole-pixel
modules. The URL needs a 33-module (version 4) code, so the PNG sizes are
99 x 99 px and 231 x 231 px. The page for the week links to the BGG geeklist
(`https://boardgamegeek.com/geeklist/<list_id>`), so users can still reach the
forum post after they scan.

### Cover sizes

The covers are cut from each game's BGG **original** image (the full-size
upload, not the 350 px list art), so the screen never scales a cover up. The
high-res count is not hardcoded: the script reads `markup-shared.liquid`, finds
the Full view's top grid loop (`for g in games_list limit: N`) that holds the
`w--full` cover, and uses N. For the current markup N = 4, so ranks 1 to 4 are
high-res covers at 518 x 518 px. 518 px is the largest drawn cover size (Full on
TRMNL X portrait, `lg:portrait:w--72`; the same covers are drawn at 190 px on
TRMNL OG and 450 px on TRMNL X landscape). The other covers (rank 5 and below in
Half H, Half V and Quadrant, all below 350 px drawn) are 350 x 350 px, or
518 x 518 px when the payload budget allows. If an original image is smaller
than its target, the cover is capped at the source size (the script prints a
warning when a high-res cover is then below 518 px). For week ending
2026-12-30 the four high-res sources are 1650, 1457, 2530 and 1006 px on their
short side, and the smallest original in the top 16 is 873 px on its short
side; none of the covers is upscaled.

The script checks the payload against TRMNL's polling limit (combined data must
stay under 100 KB). It tries cover JPEG quality 75, 65, 55, 45, 35, 30, 25, 20,
18, 16, 14, 12, 11, 10, 9, 8, 7, 6 and 5 and picks the highest quality that
keeps `docs/data.json` at or under 95 KB (97280 bytes). The high-res covers keep
their size; any leftover room is then spent raising the other covers to
518 px. It fails without writing anything if even the lowest quality is over
95 KB. The workflow also checks that `docs/data.json` stays under the 100 KB
limit (102400 bytes). For week ending 2026-12-30 the file is 94281 bytes: ranks
1 to 4 are 518 x 518 px grayscale JPEG at quality 11, and rank 5 is 350 x 350 px
grayscale JPEG at quality 11. Each cover is a `data:image/jpeg;base64,` URI.

## Plugin layout

| View | What it shows |
| --- | --- |
| Full | 12 games. Four featured games across the top with bigger covers, title and short description. A compact strip below, set off by a larger gap, is a flex row with a 12 px gap: games 5 to 8 and games 9 to 12 as title-only lists with the rank before each title, plus the QR code in the right column, bottom aligned in the strip. |
| Half H | Games 1 to 5 in one row with cover and title. On TRMNL X portrait each game also shows its short description. |
| Half V | Games 1 to 5 in rows with cover, title and short description. |
| Quadrant | Games 1 to 5 in rows with small cover and title. |

There are no averages or moves on the screen: the list order reads left to
right on the Full top row and Half H, and top to bottom on Half V and
Quadrant. On the Full view the compact strip prints ranks 5 to 12 before the
titles; those numbers come from the list order, not from a `rank` field in
`docs/data.json`. The title bar says **Trending Board Games**. The Full view
keeps the 4-column Trending TV rhythm on top and adds the compact strip to
show more games. It renders 12 games, half of the 16 game rows in
`docs/data.json`. The top covers fill their column width (`w--full`), so the
art is 190 px square on TRMNL OG (was 144 px) and 450 px square on TRMNL X
landscape (was 432 px), with little space between the covers and between the
top row and the strip. On TRMNL X only (through `lg:`, `lg:portrait:` and
`lg:landscape:` classes, so TRMNL OG gets none of the extra X rules), the Full
top grid drops to two columns in portrait (`lg:portrait:grid--cols-2`) and the
top covers are 72 (`lg:portrait:w--72 lg:portrait:h--72`, 518 px square) in
portrait, the featured titles use `lg:text--large` (21 px;
the framework stylesheet lets `text--base` win over `lg:title--base`, so
`lg:text--large` is used instead), the featured descriptions use
`description--large` (16 px), the Full layout gap between the top covers grid
and the strip row grows to `lg:landscape:gap--xxlarge` (40 px; the layout keeps
`gap--medium` on OG and X portrait), and the two strip lists keep
`lg:landscape:gap--medium` with `lg:landscape:text--large` (21 px, one line
each).
On Half H on TRMNL X (landscape and portrait), the titles add
`lg:text--large` (21 px). On Half H in TRMNL X portrait only, each game also
shows its short description (`description--large`, 12 words, hidden on OG and
X landscape), and the title clamp opens to `data-clamp-lg="3"` on X
landscape and `data-clamp-lg-portrait="5"` on X portrait. On TRMNL X,
Half V titles add `lg:text--large` with `data-clamp-lg="3"`, Half V
descriptions use `lg:description--large` (16 px) without `text--small`
(because `text--small` beats the larger size), Half V covers grow to
28 in landscape and 32 in portrait, and Quadrant titles add `lg:text--large`
(21 px) and covers grow to 14 in
landscape and 16 in portrait. Titles use the
regular weight title style (`title text--base text--regular`): 16 px on
TRMNL OG, and 21 px on TRMNL X in Full (featured titles and strip titles in
landscape), Half H, Half V and Quadrant. On TRMNL X portrait the Full strip
titles stay at 16 px.
Descriptions use
`description text--small text--regular`, also regular weight (font weight 400):
12 px on TRMNL OG and 13 px on TRMNL X. On TRMNL X, Full and Half V
descriptions use `description--large` (16 px). The framework's high-density small size
(`--font-small-font-size`) is 13 px on TRMNL X; it has no 12 px text role on
that screen. `text--regular` keeps both at weight 400, and the title stays one
native size step larger than the description on every view. Titles show
`full_name` from `docs/data.json` (`name` is the fallback when `full_name` is
empty). The four featured titles on Full, and every title on Half H, Half V
and Quadrant, wrap to at most two lines with the framework Clamp engine
(`data-clamp="2"`; Half V adds `data-clamp-lg="3"` for TRMNL X). The 8
additional titles in the Full strip (ranks 5 to 12)
stay on one line (`data-clamp="1"`), so each row keeps a fixed height. The
Clamp engine cuts at the line limit with an ellipsis and keeps the original
title in `data-clamp-original`. Short titles stay on one line. Descriptions are cut at
word boundaries with a real ellipsis character (`…`): Full descriptions use up
to 12 words on TRMNL OG and 20 words on TRMNL X, Half H descriptions on TRMNL X
portrait use up to 12 words, and Half V descriptions use up to 11 words. The markup uses no inline styles, no `<style>` block and no bold
class. The QR code shows in the
Full view only: 96 px on TRMNL OG and 230 px on TRMNL X, in the right column
of the compact strip, at the bottom so it sits level with the last game row. Each rendered view has one `layout` and one `title_bar`
that follows it. On Half V and Quadrant the title bar shows the brand and the
week date only, so both fit in the narrow view.

## Files

| File | Purpose |
| --- | --- |
| `markup-shared.liquid` | Markup for the Shared tab: one Liquid template (`main`) with all the markup for the four views |
| `markup-full-polling.liquid` | Markup for the Full tab: thin render call |
| `markup-half-horizontal.liquid` | Markup for the Half H tab: thin render call |
| `markup-half-vertical.liquid` | Markup for the Half V tab: thin render call |
| `markup-quadrant.liquid` | Markup for the Quadrant tab: thin render call |
| `assets/icon.svg` | Plugin icon: board game meeple silhouette (round head, wide arms that flare out past the legs and angle down with rounded ends, splayed legs with a V notch, rounded corners), solid black on transparent, 512 x 512. The icon shape is from the [meeple icon by Delapouite at game-icons.net](https://game-icons.net/1x1/delapouite/meeple.html), licensed [CC BY 3.0](https://creativecommons.org/licenses/by/3.0/). |
| `assets/icon.png` | PNG export of the icon (512 x 512, transparent) |
| `scripts/update.py` | Finds the newest list, reads all games, builds and checks `docs/data.json` and the site pages |
| `scripts/site_output.py` | Builds the site pages and the per-week JSON that `scripts/update.py` writes under `docs/`; also reads and checks the weight, player counts, playing time, BGG short description and original cover image URL |
| `.github/workflows/update.yml` | Runs the script on a schedule or by hand |
| `docs/data.json` | The top 16 for TRMNL (written by the script; do not edit by hand) |
| `docs/index.html` | This week's full list page, the QR target (written by the script) |
| `docs/w/<week>/index.html` | Full list page for one week, with cover art (written by the script; older weeks are kept) |
| `docs/w/<week>/data.json` | Full weekly list as JSON: rank, name, avg, move, BGG link, large art link (`cover_url`), plus `year`, `bgg_rank`, `prev_bgg_rank`, `geek_rating`, `ratings`, `new_ratings`, `avg_change`, `weight` (0–5, or `null`), `players_best` and `players_suggested` (text such as `5–6`, or `null`), `playing_time` (text such as `30 min` or `30–60 min`, or `null`), and `description` (short text from the BGG game page, or `null`) (written by the script) |
| `requirements.txt` | Python packages the script needs (Pillow, Segno) |

## Weekly run

The Action runs on Wednesdays at 18:17, 19:17, 20:17, 21:17, 22:17 and 23:17
UTC, plus a daily catch-up at 06:17 UTC. When a new "by Rank" list is posted it
reads every game, builds `docs/data.json`, `docs/index.html` and
`docs/w/<week>/`, and commits them. Each run downloads the BGG original cover
images for ranks 1 to 5, cuts the high-res covers for the Full view's `w--full`
top row (count read from the markup), and lowers the JPEG quality to keep
`docs/data.json` at or under 95 KB. The workflow then fails the job if
`docs/data.json` is 102400 bytes or more. The structured weekly ranking uses the
daily snapshots from the day after the week ends and 7 days earlier; if those
snapshots are not there yet, or do not match the geeklist order, the script
falls back to the BGG geeklist items for the week. If the newest list is already
published, nothing changes. Older pages under `docs/w/` stay in place.

On any error the job fails, writes nothing, and the old `data.json` (and the old
screen) stays in place. The log names the failed step.

## Manual runs

**Actions -> Update Trending Board Games screen -> Run workflow** has three
optional inputs:

- `list_id`: publish a specific geeklist id instead of the newest list.
- `force`: rebuild even if that week is already published.
- `dry_run`: build and check everything but write no file.

No secrets are needed. The workflow uses the built-in `GITHUB_TOKEN`.

## TRMNL setup (one time)

Plugin **Trending Board Games** (id 595183): Strategy = **Polling**, Polling URL
`https://darrenhinderer.github.io/trending-board-games/data.json`. Then paste
one file into each markup tab of the plugin (or of the public recipe). Fill
**Shared first**: it defines the template that every view tab calls.

| Tab | File |
| --- | --- |
| Shared | `markup-shared.liquid` (first) |
| Full | `markup-full-polling.liquid` |
| Half H | `markup-half-horizontal.liquid` |
| Half V | `markup-half-vertical.liquid` |
| Quadrant | `markup-quadrant.liquid` |

Paste this into the **Form Fields** editor (YAML). The old `layout` select
field is no longer used; remove it if it is still in the plugin settings.

```yaml
- keyname: about
  name: About This Plugin
  category: games
  field_type: author_bio
  description: "Shows the board games climbing BoardGameGeek's weekly ranking list, with covers for the leaders and a QR code to the <a href=\"https://darrenhinderer.github.io/trending-board-games/\" class=\"underline\">full weekly list</a>. It updates every week with no setup. Built by Darren Hinderer; source code is on <a href=\"https://github.com/darrenhinderer/trending-board-games/\" class=\"underline\">GitHub</a>, email <a href=\"mailto:darren.hinderer@gmail.com\" class=\"underline\">Darren</a> with questions, and the meeple icon is by <a href=\"https://game-icons.net/1x1/delapouite/meeple.html\" class=\"underline\">Delapouite on game-icons.net</a>, licensed <a href=\"https://creativecommons.org/licenses/by/3.0/\" class=\"underline\">CC BY 3.0</a>."
  github_url: https://github.com/darrenhinderer/trending-board-games
  email_address: darren.hinderer@gmail.com
```

The plugin's short **Description** field is `BoardGameGeek trending board games`
(34 characters, under the 35-character limit).

Upload `assets/icon.png` (or `assets/icon.svg`) as the plugin icon on the TRMNL
edit page.

TRMNL puts the Shared tab in front of every view tab before it renders. The
Shared file defines `{% template main %}` with the layout, the item loops and
the title bar; a view tab only calls `{% render "main", ... %}` and passes
`trmnl`, `games`, `week`, `qr`, `qr_lg`, the view name and `showTitleBar`. The
template gets its data as parameters; it uses no globals. It reads the top-level
`games`, `week`, `qr` and `qr_lg` variables that the TRMNL renderer gives every
tab. Do not rely on `merge_variables` inside `{% render %}`: on the TRMNL
renderer it arrives empty there.

A public recipe needs all four views, because people can place the recipe next
to others in a mashup. Each rendered view has one `layout` and one `title_bar`
that follows it, as the TRMNL framework requires. The markup uses framework
classes, with no custom fonts, no inline styles and no `<style>` block. The
title spans use the framework Clamp engine: `data-clamp="2"` for the featured
and other-view titles (Half V adds `data-clamp-lg="3"`, Half H adds
`data-clamp-lg="3"` and `data-clamp-lg-portrait="5"` for TRMNL X), and
`data-clamp="1"` for the 8 Full strip titles.

## Troubleshooting

- **Screen did not change after Wednesday**: read the last Action run. If it is
  green with "Already published", BGG has not posted the new list yet; the next
  run picks it up. Then click **Force refresh** on the plugin settings page.
- **QR code opens the wrong week**: the QR points to the site home page, which
  always shows the newest week. The device QR is rebuilt with each `data.json`.
- **Plugin shows an error**: open
  `https://darrenhinderer.github.io/trending-board-games/data.json` in a
  browser. It must show JSON.
- **The Action failed**: the log names the failed step (for example "GET ...
  returned HTTP 403"). Nothing was published and the device still shows the
  previous week.
