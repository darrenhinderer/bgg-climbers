# BGG Climbers for TRMNL

This repository updates the TRMNL "BGG Climbers" screen (plugin id 595183) every
week with no person and no AI in the loop.

- A GitHub Action runs on a schedule. It finds the newest
  "BGG Climbers by Rank - Week ending YYYY-MM-DD" geeklist on BoardGameGeek,
  reads the top 5 games, and writes `docs/data.json` to GitHub Pages.
- `docs/data.json` holds the week, the 5 game rows, and the 5 cover images as
  144 x 144 grayscale JPEG data URIs. TRMNL never fetches an image from BGG, so
  the "Not rendered yet" problem with BGG cover URLs cannot come back.
- The TRMNL plugin uses **Strategy = Polling** with the Pages URL as its
  Polling URL. Its Full markup (`markup-full-polling.liquid`) renders the same
  screen as the approved Static version: 800 x 480 Full layout, "BGG Climbers"
  title bar, 5 equal columns, and the same footer.

No server, no TRMNL API key and no secrets are needed. The only thing that
changes in the TRMNL account is one edit of the plugin settings and markup.

## Files

| File | Purpose |
| --- | --- |
| `markup-full-polling.liquid` | Markup for the TRMNL plugin, Full tab (paste once) |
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
`https://darrenhinderer.github.io/bgg-climbers/data.json`, then paste
`markup-full-polling.liquid` into **Edit Markup -> Full**.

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
