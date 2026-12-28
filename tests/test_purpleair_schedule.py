"""PurpleAir point-saving schedule. Run: python3 tests/test_purpleair_schedule.py"""
import json, os, sys, tempfile, time
ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, os.path.join(ROOT, "scripts"))
import fetch_stations as f

os.environ["PURPLEAIR_API_KEY"] = "test"
CFG = os.path.join(ROOT, "stations_config.json")
ids = [c["sensor_index"] for c in json.load(open(CFG))["stations"] if c["source"] == "purpleair"]
state = {"t": 1_800_000_000, "pm": 5.0, "calls": 0, "fail": False}


def fake_http(url, headers=None):
    if "/history" in url:
        return {"fields": ["time_stamp", "humidity", "pm2.5_atm_a", "pm2.5_atm_b"], "data": []}
    state["calls"] += 1
    if state["fail"]:
        raise RuntimeError("HTTP Error 402: Payment Required")
    return {"fields": ["sensor_index", "last_seen", "humidity", "pm2.5_atm_a", "pm2.5_atm_b"],
            "data": [[i, state["t"] - 60, 50, state["pm"], state["pm"]] for i in ids]}


f.http_json = fake_http
f.fetch_airnow = lambda cfgs, prev, now, hours: ([], "ok")
f.time = type("T", (), {"time": staticmethod(lambda: state["t"])})
tmp = tempfile.mkdtemp()
path = os.path.join(tmp, "s.json")


def runs(n, step=900):
    before = state["calls"]
    for _ in range(n):
        if hasattr(f.fetch_purpleair, "checked"):
            del f.fetch_purpleair.checked  # each real run is a new process
        sys.argv = ["x", CFG, path, path]
        f.main()
        state["t"] += step
    return state["calls"] - before


assert runs(96) == 24                      # clean day: hourly
doc = json.load(open(path))
assert len(doc["stations"]) == len(ids) and all(s["qc"] == "ok" for s in doc["stations"])
state["pm"] = 60.0
runs(4)                                    # picked up within the hour
assert runs(8) == 8                        # elevated: every run
state["pm"] = 5.0
runs(1)
assert runs(8) == 2                        # clean again: back to hourly
state["fail"] = True
runs(4)
assert runs(4) == 4                        # errors: keep retrying each run
state["fail"] = False
assert runs(1) == 1                        # and recover at once

# Gap fill: only the hole is requested, and only its hours are added
urls = []


def fake_hist(url, headers=None):
    urls.append(url)
    return {"fields": ["time_stamp", "humidity", "pm2.5_atm_a", "pm2.5_atm_b"],
            "data": [[t, 50, 5.0, 5.0] for t in range(0, 40000, 3600)]}


f.http_json = fake_hist
got = f.fill_gaps(1, "k", [[1000, 5], [1900, 5], [20000, 5], [20900, 5]], 21000)
assert len(urls) == 1 and "start_timestamp=1900" in urls[0] and "end_timestamp=20000" in urls[0]
assert [p[0] for p in got] == [3600, 7200, 10800, 14400, 18000]
print("all tests passed")
