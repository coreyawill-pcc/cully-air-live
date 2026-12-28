# Cully Air Quality: Live Monitors

A live map of air quality in and around Portland's Cully neighborhood, built
with Neighbors for Clean Air. It puts three monitoring networks in one view:

| Monitor | ID | Network |
|---|---|---|
| Roselawn | PurpleAir 300661 | PurpleAir (community) |
| NE 52nd Ave | PurpleAir 161607 | PurpleAir (community) |
| Cully Grove | PurpleAir 120479 | PurpleAir (community) |
| Roseway | PurpleAir 240943 | PurpleAir (community) |
| Portland McDaniel High School | AQS 41-051-0039 | Oregon DEQ |
| Portland Cully Helensview (Helensview School) | AQS 41-051-2011 | Oregon DEQ (also a DEQ air toxics site) |
| Portland NATTS, Humboldt School | AQS 41-051-2010 | EPA air toxics trends station, run by DEQ |

Pins are colored by AQI and shaped by network (circle PurpleAir, square DEQ,
diamond EPA). Selecting a monitor shows its 24 h / 72 h / 7-day history, with
the other monitors drawn faintly behind it for comparison.

## How it works

```
Cloudflare Worker (worker/, every 15 min) ──starts──► GitHub Action (.github/workflows/update-data.yml)
                                                        └─ scripts/fetch_stations.py
                                                             ├─ PurpleAir API  → EPA correction → AQI
                                                             ├─ AirNow hourly files (no key) → DEQ/EPA NowCast AQI
                                                             └─ stations.json → branch `data` (one commit)
index.html (GitHub Pages) ──reads──► raw.githubusercontent.com/<owner>/<repo>/data/stations.json
```

No server and no keys in the page: the PurpleAir key lives in a GitHub secret.

| Path | What it is |
|---|---|
| `index.html` | The map (Leaflet 1.9.4, esri-leaflet 3, Esri basemaps, Cully boundary from ArcGIS Online) |
| `stations_config.json` | Which monitors are shown. Add a PurpleAir `sensor_index` or a 9-digit AQS site ID; no code change |
| `scripts/fetch_stations.py` | Builds `stations.json`, keeps 7 days of history, backfills gaps |
| `scripts/aq_common.py` | EPA PurpleAir correction, A/B channel check, PM2.5 → AQI |
| `worker/` | Cloudflare Worker that runs the workflow on time |
| `tests/` | `python3 tests/test_aq_common.py`, `python3 tests/test_purpleair_schedule.py` |

## Data sources and methods

**PurpleAir.** `/v1/sensors?show_only=…` with `pm2.5_atm_a`, `pm2.5_atm_b`,
`humidity`. A and B channels are averaged when they agree (within 5 µg/m³ or
70%, EPA's hourly rule); otherwise the lower one is used and the monitor is
flagged. PM2.5 is corrected with the full piecewise US EPA equation, the same
one the PurpleAir map applies under *Apply conversion → US EPA* (Barkjohn et
al. 2021, extended for smoke; ranges 0–30, 30–50, 50–210, 210–260, ≥260 µg/m³;
50% humidity assumed if the sensor reports none). The first run pulls 7 days of
hourly history per sensor.

To save API points, PurpleAir is checked about once an hour while the air is
clean, and on every 15-minute run while any sensor's last AQI is above 50
(`PA_WATCH_AQI` in `scripts/fetch_stations.py`). Runs in between reuse the last
readings. Names and coordinates come from `stations_config.json`.

After an outage, Actions → *Update air quality data* → **Run workflow** with
**Fill holes** ticked pulls the missing hours (last 7 days) from PurpleAir.

**Oregon DEQ and EPA.** aqi.oregon.gov's API needs a logged-in browser session,
so it isn't scripted. DEQ sends the same real-time readings to EPA's AirNow,
which posts them as hourly files at `files.airnowtech.org` (no key; posted
~:35 past each hour, refreshed for 72 h). Monitors are matched by AQS site ID.
Values are PM2.5 NowCast AQI plus the hourly concentration; ozone, NO₂ and
PM10 AQI appear as chips where a site measures them. Each run re-reads the last
6 hours (24 on the first run), so late runs leave no gaps.

EPA's AirData / AQS holds validated data only, months after collection, so it
can't drive a live map. Air toxics at Cully Helensview and the NATTS site are
lab samples and are not live; the map's station notes say so.

All readings are preliminary. PurpleAir values are 2-minute readings, DEQ/EPA
values are hourly NowCast, so community sensors react faster.

## Setup

1. **Create the repo** `cully-air-live` (public, so Pages and raw data are free) and push this folder to `main`.
2. **PurpleAir key:** Settings → Secrets and variables → Actions → New repository secret `PURPLEAIR_API_KEY` (your *read* key).
3. **Pages:** Settings → Pages → Deploy from branch `main`, folder `/ (root)`. The map is then at `https://<owner>.github.io/cully-air-live/`.
4. **First data:** Actions → *Update air quality data* → **Run workflow**. The log should end with `purpleair: ok: 4/4` and `airnow: ok: 3/3`. A monitor shown as *Not reporting* is missing from that source.
5. **Worker:** see below.

Embedding on Squarespace: `<iframe src="https://<owner>.github.io/cully-air-live/" width="100%" height="640" style="border:0" title="Cully air quality, live"></iframe>`

## Cloudflare Worker (runs the workflow every 15 minutes)

GitHub runs scheduled workflows late or skips them on busy days; the Worker
calls GitHub's "run workflow" API on a reliable clock. The GitHub schedule in
the workflow stays as a backup. The free Workers plan is plenty (96 runs a day).

**GitHub token.** github.com → Settings → Developer settings → Fine-grained
tokens → Generate: *Repository access* only `cully-air-live`; *Permissions →
Actions: Read and write*. Copy it.

**Option A, dashboard (no install).** Cloudflare dashboard → Workers & Pages →
Create → Worker → name it `cully-air-live-cron` → Deploy → Edit code → paste
`worker/index.js` → Deploy. Then in the Worker:
- Settings → Variables and Secrets: variables `REPO` = `coreyawill-pcc/cully-air-live`, `WORKFLOW` = `update-data.yml`, `BRANCH` = `main`; secrets `GITHUB_TOKEN` = the token and, optionally, `RUN_KEY` = a passphrase.
- Settings → Triggers → Cron Triggers → Add `*/15 * * * *`.

**Option B, command line.** `cd worker && npx wrangler deploy && npx wrangler secret put GITHUB_TOKEN` (and optionally `npx wrangler secret put RUN_KEY`).

**Check it.** Open the Worker's URL (`https://cully-air-live-cron.<you>.workers.dev/`): it shows the last workflow run. `…/?run=<RUN_KEY>` starts one now (PurpleAir is only re-checked if its hourly or 15-minute wait is up). The Actions tab shows runs as *workflow_dispatch* when they come from the Worker.

## Adding a monitor

Add a line to `stations_config.json`:

```json
{"source": "purpleair", "sensor_index": 12345, "lat": 45.56, "lon": -122.60, "name": "My sensor", "network": "PurpleAir", "operator": "Community sensor"}
{"source": "airnow", "aqs": "410510080", "name": "Portland SE Lafayette", "network": "Oregon DEQ", "operator": "Oregon DEQ", "lat": 45.4966, "lon": -122.6024}
```

The PurpleAir `sensor_index` is the number after `select=` in a PurpleAir map
link. AQS IDs are on aqi.oregon.gov station pages and EPA AirData.
