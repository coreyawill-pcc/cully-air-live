#!/usr/bin/env python3
"""Combine PurpleAir sensors and DEQ/EPA regulatory monitors into one feed.

Usage: fetch_stations.py CONFIG_JSON PREV_JSON OUT_JSON

Sources
  PurpleAir  api.purpleair.com/v1/sensors (env PURPLEAIR_API_KEY), EPA-corrected.
  DEQ / EPA  AirNow hourly observation files (files.airnowtech.org, no key).
             Oregon DEQ sends its real-time monitor data to EPA's AirNow, so
             this is the same reading aqi.oregon.gov shows, keyed by AQS site ID.
             (EPA's AQS / AirData holds validated data only, months later.)

Output (stations.json)
  {"updated": unix, "sources": {...status per source...},
   "stations": [{"id","name","network","operator","lat","lon","aqi","pm",
                 "pollutant","measured","qc","note","also","extra",
                 "hist": [[unix, aqi], ...]}]}
"""
import csv
import io
import json
import os
import sys
import time
import urllib.parse
from datetime import datetime, timedelta, timezone

from aq_common import combine_channels, epa_correct_atm, http_get, http_json, pm25_to_aqi

KEEP_SECONDS = 7 * 86400
PA_API = "https://api.purpleair.com/v1/sensors"
# Every field costs API points per sensor per run, so names and coordinates come
# from stations_config.json instead of being requested each time.
# PurpleAir is checked about hourly while the air is clean and on every 15-minute
# run while any sensor's last AQI is above PA_WATCH_AQI. Each check costs points.
PA_WATCH_AQI = 50
PA_CLEAN_WAIT = 50 * 60  # a bit under 60 min, so slightly early runs still count
PA_WATCH_WAIT = 10 * 60  # skips the GitHub backup run right after a Worker run
PA_FIELDS = "humidity,pm2.5_atm_a,pm2.5_atm_b,last_seen"
AIRNOW_FILE = "https://files.airnowtech.org/airnow/{y}/{ymd}/HourlyAQObs_{ymdh}.dat"
AIRNOW_COLS = ["AQSID", "SiteName", "Status", "EPARegion", "Latitude", "Longitude",
               "Elevation", "GMTOffset", "CountryCode", "StateName", "ValidDate",
               "ValidTime", "DataSource", "ReportingArea_PipeDelimited", "OZONE_AQI",
               "PM10_AQI", "PM25_AQI", "NO2_AQI", "Ozone_Measured", "PM10_Measured",
               "PM25_Measured", "NO2_Measured", "PM25", "PM25_Unit", "OZONE",
               "OZONE_Unit", "NO2", "NO2_Unit", "CO", "CO_Unit", "SO2", "SO2_Unit",
               "PM10", "PM10_Unit"]


def log(*a):
    print(*a, file=sys.stderr)


def num(v):
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return None if f < -900 else f  # AirNow uses -999 for missing


def merge_hist(old, new_points, now):
    """Merge [t, aqi] points, de-duplicated by timestamp, last 7 days, sorted."""
    pts = {int(t): a for t, a in (old or []) if t >= now - KEEP_SECONDS}
    for t, a in new_points:
        if a is not None and t >= now - KEEP_SECONDS:
            pts[int(t)] = a
    return [[t, pts[t]] for t in sorted(pts)]


# ---------------------------------------------------------------- PurpleAir
def pa_value(row, ix):
    pm_atm, qc = combine_channels(row[ix("pm2.5_atm_a")], row[ix("pm2.5_atm_b")])
    pm = epa_correct_atm(pm_atm, row[ix("humidity")])
    if row[ix("humidity")] is None and pm is not None:
        qc = qc + "+no_humidity"
    return pm, qc


def pa_backfill(sid, key, now, start=None, end=None):
    """Hourly history (costs API points): 7 days by default, or start..end."""
    q = urllib.parse.urlencode({
        "fields": "humidity,pm2.5_atm_a,pm2.5_atm_b", "average": 60,
        "start_timestamp": start or now - KEEP_SECONDS, "end_timestamp": end or now})
    d = http_json(f"{PA_API}/{sid}/history?{q}", {"X-API-Key": key})
    ix = d["fields"].index
    pts = []
    for row in d["data"]:
        pm, _ = pa_value(row, ix)
        pts.append([row[ix("time_stamp")], pm25_to_aqi(pm)])
    return pts


def fill_gaps(sid, key, hist, now):
    """Fetch hourly history for every hole over 3 h in the last 7 days."""
    new = []
    for (a, _), (b, _) in zip(hist, hist[1:]):
        if b - a > 3 * 3600:
            new += [p for p in pa_backfill(sid, key, now, a, b) if a < p[0] < b]
    log(f"PurpleAir {sid}: filled {len(new)} missing hours")
    return new


def purpleair_wait(cfgs, prev, checked, now):
    """Seconds until the next PurpleAir check is due (0 or less = check now)."""
    last = [prev.get(f"pa{c['sensor_index']}") for c in cfgs]
    if not checked or None in last:  # first run, or a sensor was just added
        return 0
    watch = any((s.get("aqi") or 0) > PA_WATCH_AQI for s in last)
    return (PA_WATCH_WAIT if watch else PA_CLEAN_WAIT) - (now - checked)


def reuse_purpleair(cfgs, prev, now):
    """Last readings, unchanged, for runs that skip the PurpleAir check."""
    out = []
    for c in cfgs:
        sid_key = f"pa{c['sensor_index']}"
        base = base_station(c, sid_key)
        out.append({**prev[sid_key], **{k: base[k] for k in
                    ("name", "network", "operator", "note", "also", "lat", "lon")}})
    return out


def fetch_purpleair(cfgs, prev, now, checked=0):
    key = os.environ.get("PURPLEAIR_API_KEY")
    if not cfgs:
        return [], "not configured"
    if not key:
        return [], "skipped: PURPLEAIR_API_KEY not set"
    fill = os.environ.get("FILL_GAPS") == "true"
    if not fill and purpleair_wait(cfgs, prev, checked, now) > 0:
        return reuse_purpleair(cfgs, prev, now), \
            f"ok: reused readings checked {round((now - checked) / 60)} min ago (saves points)"
    q = urllib.parse.urlencode({
        "fields": PA_FIELDS,
        "show_only": ",".join(str(c["sensor_index"]) for c in cfgs)})
    d = http_json(f"{PA_API}?{q}", {"X-API-Key": key})
    ix = d["fields"].index
    rows = {r[ix("sensor_index")]: r for r in d["data"]}
    fetch_purpleair.checked = now
    out = []
    for c in cfgs:
        sid = c["sensor_index"]
        sid_key = f"pa{sid}"
        old = prev.get(sid_key, {}).get("hist", [])
        r = rows.get(sid)
        st = base_station(c, sid_key)
        st["link"] = f"https://map.purpleair.com/?select={sid}#14/{c.get('lat', 45.556)}/{c.get('lon', -122.6)}"
        if r is None:
            st.update(qc="not_reporting", hist=old)
            out.append(st)
            continue
        pm, qc = pa_value(r, ix)
        aqi = pm25_to_aqi(pm)
        seen = r[ix("last_seen")] or now
        new = [[seen, aqi]]
        if not old:
            try:
                new = pa_backfill(sid, key, now) + new
            except Exception as e:  # history is a bonus; never fail the run
                log(f"PurpleAir history for {sid} failed: {e}")
        elif fill:
            try:
                new += fill_gaps(sid, key, merge_hist(old, new, now), now)
            except Exception as e:
                log(f"PurpleAir gap fill for {sid} failed: {e}")
        st.update(aqi=aqi, pm=None if pm is None else round(pm, 1), pollutant="PM2.5",
                  measured=seen, qc=qc, hist=merge_hist(old, new, now))
        if now - seen > 3 * 3600:
            st["qc"] = "stale"
        out.append(st)
    return out, f"ok: {len(rows)}/{len(cfgs)} sensors reporting"


# ------------------------------------------------------------------- AirNow
def airnow_rows(hour_utc):
    url = AIRNOW_FILE.format(y=f"{hour_utc:%Y}", ymd=f"{hour_utc:%Y%m%d}",
                             ymdh=f"{hour_utc:%Y%m%d%H}")
    text = http_get(url, timeout=90).decode("utf-8", "replace")
    for rec in csv.reader(io.StringIO(text)):
        if not rec or rec[0].strip().upper() == "AQSID":
            continue  # header row, if the file has one
        yield dict(zip(AIRNOW_COLS, (v.strip() for v in rec)))


def airnow_time(r):
    # AirNow's fact sheet says mm/dd/yy, but the live files use mm/dd/yyyy
    stamp = f"{r['ValidDate']} {r['ValidTime']}"
    for fmt in ("%m/%d/%Y %H:%M", "%m/%d/%y %H:%M"):
        try:
            dt = datetime.strptime(stamp, fmt)
            break
        except ValueError:
            continue
    else:
        raise ValueError(f"unrecognized AirNow date {stamp!r}")
    return int(dt.replace(tzinfo=timezone.utc).timestamp())


def pm_aqi_of(r):
    """NowCast PM2.5 AQI from AirNow, or, when AirNow leaves it blank but has a
    raw hourly PM2.5 value, the AQI of that hourly value."""
    aqi = num(r["PM25_AQI"])
    if aqi is not None:
        return int(round(aqi))
    raw = num(r["PM25"])
    return pm25_to_aqi(raw) if raw is not None else None


def fetch_airnow(cfgs, prev, now, hours_back):
    if not cfgs:
        return [], "not configured"
    want = {c["aqs"][-9:]: c for c in cfgs}
    found = {}   # aqs -> list of rows, newest first
    files = 0
    near_rows, hours_back_newest = [], [True]
    top = datetime.fromtimestamp(now, timezone.utc).replace(minute=0, second=0, microsecond=0)
    for h in range(0, hours_back + 1):
        hour = top - timedelta(hours=h)
        try:
            rows = list(airnow_rows(hour))
        except Exception as e:
            log(f"AirNow file {hour:%Y%m%d%H} not available: {e}")
            continue
        files += 1
        for r in rows:
            k = r.get("AQSID", "")[-9:]
            if k in want:
                found.setdefault(k, []).append(r)
            if hours_back_newest[0] is not None:
                near_rows.append(r)
        hours_back_newest[0] = None  # only scan the newest file for nearby sites
    out = []
    for k, c in want.items():
        sid_key = f"aqs{k}"
        old = prev.get(sid_key, {}).get("hist", [])
        st = base_station(c, sid_key)
        st["aqs"] = f"{k[:2]}-{k[2:5]}-{k[5:]}"
        st["link"] = "https://aqi.oregon.gov/"
        rows = sorted(found.get(k, []), key=airnow_time, reverse=True)
        pts = []
        latest = None
        for r in rows:
            aqi = pm_aqi_of(r)
            if aqi is not None:
                pts.append([airnow_time(r) + 3600, aqi])
                latest = latest or r
        if latest is None and rows:
            latest = rows[0]
        if latest is None:
            st.update(qc="not_reporting", hist=old)
            out.append(st)
            continue
        pm_aqi = pm_aqi_of(latest)
        nowcast = num(latest["PM25_AQI"]) is not None
        extra = {}
        for p, label, unit in (("OZONE", "Ozone", "ppb"), ("NO2", "NO₂", "ppb"), ("PM10", "PM10", "µg/m³"),
                               ("CO", "CO", "ppm"), ("SO2", "SO₂", "ppb")):
            v = num(latest.get(f"{p}_AQI"))
            raw = num(latest.get(p))
            if v is not None:
                extra[label] = f"AQI {int(round(v))}"
            elif raw is not None:
                extra[label] = f"{raw:g} {unit}"
        st.update(lat=num(latest["Latitude"]) or st["lat"], lon=num(latest["Longitude"]) or st["lon"],
                  aqi=None if pm_aqi is None else int(round(pm_aqi)),
                  pm=num(latest["PM25"]),
                  pollutant="PM2.5 (NowCast)" if nowcast else "PM2.5 (hourly)",
                  measured=airnow_time(latest) + 3600,  # value covers the hour starting ValidTime
                  qc="ok" if pm_aqi is not None else "no_pm25",
                  extra=extra, airnow_name=latest["SiteName"],
                  hist=merge_hist(old, pts, now))
        if now - st["measured"] > 4 * 3600:
            st["qc"] = "stale"
        out.append(st)
    # Diagnostics: AirNow sites within ~1 km of each configured monitor, so a
    # monitor reported under a different AQS ID is easy to spot in stations.json.
    near = {}
    for st in out:
        if st["lat"] is None:
            continue
        hits = []
        for r in near_rows:
            la, lo = num(r["Latitude"]), num(r["Longitude"])
            if la is None or lo is None:
                continue
            if abs(la - st["lat"]) < 0.009 and abs(lo - st["lon"]) < 0.013:
                hits.append({"aqs": r["AQSID"], "name": r["SiteName"], "pm25_aqi": r["PM25_AQI"],
                             "pm25": r["PM25"], "measures": "".join(
                                 k[0] for k in ("Ozone", "PM10", "PM25", "NO2") if r.get(f"{k}_Measured") == "1")})
        near[st["name"]] = hits
    fetch_airnow.diagnostics = near
    n = sum(1 for s in out if s["qc"] in ("ok", "no_pm25"))
    return out, f"ok: {n}/{len(cfgs)} sites from {files} hourly files"


def base_station(c, sid_key):
    return {"id": sid_key, "name": c["name"], "network": c["network"],
            "operator": c.get("operator", ""), "note": c.get("note", ""),
            "also": c.get("also", ""), "lat": c.get("lat"), "lon": c.get("lon"),
            "aqi": None, "pm": None, "pollutant": "PM2.5", "measured": None,
            "qc": "", "extra": {}, "hist": []}


def main():
    cfg_path, prev_path, out_path = sys.argv[1:4]
    now = int(time.time())
    cfg = json.load(open(cfg_path))["stations"]
    try:
        prev_doc = json.load(open(prev_path))
        prev = {s["id"]: s for s in prev_doc.get("stations", [])}
        checked = prev_doc.get("purpleair_checked") or 0
    except Exception:
        prev, checked = {}, 0

    stations, sources = [], {}
    # Backfill a day of AirNow history the first time, then 6 h each run so
    # skipped or late runs do not leave gaps (AirNow refreshes files for 72 h).
    hours_back = 6 if prev else 24
    for name, fn, args in (
            ("purpleair", fetch_purpleair, ([c for c in cfg if c["source"] == "purpleair"], prev, now, checked)),
            ("airnow", fetch_airnow, ([c for c in cfg if c["source"] == "airnow"], prev, now, hours_back))):
        try:
            got, msg = fn(*args)
        except Exception as e:
            # keep the last good values for this source instead of blanking the map
            got = [s for s in prev.values() if (s["id"].startswith("pa") if name == "purpleair" else s["id"].startswith("aqs"))]
            for s in got:
                s["qc"] = "stale"
            msg = f"error: {e}"
        stations += got
        sources[name] = msg
        log(f"{name}: {msg}")

    with open(out_path, "w") as f:
        json.dump({"updated": now, "sources": sources, "stations": stations,
                   "purpleair_checked": getattr(fetch_purpleair, "checked", checked),
                   "airnow_nearby": getattr(fetch_airnow, "diagnostics", {})},
                  f, separators=(",", ":"), ensure_ascii=False)
    print(f"Wrote {len(stations)} stations")


if __name__ == "__main__":
    main()
