# BGG Climbers for TRMNL

This repository updates the TRMNL "BGG Climbers" screen (plugin id 595183) every
week with no person and no AI in the loop. It is also the source of the public
TRMNL recipe for the same screen.

- A GitHub Action runs on a schedule. It finds the newest
  "BGG Climbers by Rank - Week ending YYYY-MM-DD" geeklist on BoardGameGeek,
  reads the top 5 games, and writes `docs/data.json` to GitHub Pages.
- `docs/data.json` holds the week, the 5 game rows, and the 5 cover images as
  144 x 144 grayscale JPEG data URIs. TRMNL never fetches an image from BGG, so
  the "Not rendered yet" problem with BGG cover URLs cannot come back.
- The TRMNL plugin uses **Strategy = Polling** with the Pages URL as its
  Polling URL. One shared Liquid template (`markup-shared.liquid`) holds all the
  markup for the four recipe views on TRMNL OG and TRMNL X (landscape and
  portrait): Full, Half H, Half V and Quadrant. Each view tab is a thin render
  call into that template, as TRMNL's Trending TV recipe does.

No server, no TRMNL API key and no secrets are needed. The only thing that
changes in the TRMNL account is one edit of the plugin settings and markup.

## Files

| File | Purpose |
| --- | --- |
| `markup-shared.liquid` | Markup for the Shared tab: one Liquid template (`main`) with all the markup for the four views |
| `markup-full-polling.liquid` | Markup for the Full tab: thin render call (OG columns, X rows) |
| `markup-half-horizontal.liquid` | Markup for the Half H tab: thin render call (OG columns, X rows, X portrait list) |
| `markup-half-vertical.liquid` | Markup for the Half V tab: thin render call (rows with cover, name and "Avg X.X · move") |
| `markup-quadrant.liquid` | Markup for the Quadrant tab: thin render call (rows with rank, name and move; cover on X only) |
| `scripts/update.py` | Finds the newest list, builds and checks `docs/data.json` |
| `.github/workflows/update.yml` | Runs the script on a schedule or by hand |
| `docs/data.json` | The data TRMNL polls (written by the script; do not edit by hand) |
| `docs/index.html` | A small status page for the Pages site (written by the script) |
| `requirements.txt` | Python package the script needs (Pillow) |

## Weekly run

The Action runs on Wednesdays at 18:17, 19:17, 20:17, 21:17, 22:17 and 23:17
UTC, plus a daily catch-up at 06:17 UTC. When a new "by Rank" list is posted it
builds `docs/data.json` and commits it. If the newest list is already published,
nothing changes.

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

TRMNL puts the Shared tab in front of every view tab before it renders. The
Shared file defines `{% template main %}` with the layout, the item loops and
the title bar; a view tab only calls `{% render "main", ... %}` and passes
`trmnl`, `games`, `week`, the view name and the item counts (`totalCount`,
`ogCount`, `lgCount`, `lgPortraitCount`). The counts hide items per device width
with `forloop.index`. The template gets its data as parameters; it uses no
globals. It reads the top-level `games` and `week` variables that the TRMNL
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
- **Plugin shows an error**: open
  `https://darrenhinderer.github.io/bgg-climbers/data.json` in a browser. It must
  show JSON.
- **The Action failed**: the log names the failed step (for example "GET ...
  returned HTTP 403"). Nothing was published and the device still shows the
  previous week.
