"""Shared air-quality helpers: US EPA PurpleAir correction and PM2.5 -> AQI.

Standard library only, so the GitHub Action needs no pip install.
"""
import json
import urllib.request

UA = "cully-air-live (github.com/coreyawill-pcc/cully-air-live)"

# US EPA PM2.5 -> AQI breakpoints (May 2024 revision: 0-9.0 ug/m3 = Good)
PM25_BREAKS = [(0.0, 9.0, 0, 50), (9.1, 35.4, 51, 100), (35.5, 55.4, 101, 150),
               (55.5, 125.4, 151, 200), (125.5, 225.4, 201, 300), (225.5, 325.4, 301, 500)]


def pm25_to_aqi(c):
    """PM2.5 concentration (ug/m3) -> US AQI. Truncates to 0.1 like EPA does."""
    if c is None:
        return None
    c = max(0.0, int(c * 10) / 10)
    for lo, hi, a_lo, a_hi in PM25_BREAKS:
        if c <= hi:
            return round((a_hi - a_lo) / (hi - lo) * (c - lo) + a_lo)
    return 500


def epa_correct_atm(x, rh):
    """US EPA correction for outdoor PurpleAir PM2.5, as PurpleAir applies it
    on its map ("Apply conversion: US EPA"). Barkjohn et al. 2021, extended for
    smoke. x = PM2.5 cf_atm (ug/m3), rh = PurpleAir humidity (%).

    Source: https://community.purpleair.com/t/the-apply-conversion-field/103
    """
    if x is None:
        return None
    if rh is None:
        rh = 50.0  # EPA's suggested stand-in when the RH sensor has no value
    if x < 30:
        y = 0.524 * x - 0.0862 * rh + 5.75
    elif x < 50:
        w = x / 20 - 3 / 2
        y = (0.786 * w + 0.524 * (1 - w)) * x - 0.0862 * rh + 5.75
    elif x < 210:
        y = 0.786 * x - 0.0862 * rh + 5.75
    elif x < 260:
        w = x / 50 - 21 / 5
        y = ((0.69 * w + 0.786 * (1 - w)) * x - 0.0862 * rh * (1 - w)
             + 2.966 * w + 5.75 * (1 - w) + 8.84e-4 * x * x * w)
    else:
        y = 2.966 + 0.69 * x + 8.84e-4 * x * x
    return max(0.0, y)


def combine_channels(a, b):
    """Merge PurpleAir A/B channel values with EPA's agreement check.

    Returns (value, qc). The channels agree if they are within 5 ug/m3 or
    within 70% relative difference (EPA's hourly rule). If they disagree,
    the lower channel is used and qc says so, so the page can flag it.
    """
    vals = [v for v in (a, b) if v is not None]
    if not vals:
        return None, "no_data"
    if len(vals) == 1:
        return vals[0], "one_channel"
    diff = abs(a - b)
    mean = (a + b) / 2
    if diff <= 5 or (mean > 0 and diff / mean < 0.7):
        return mean, "ok"
    return min(a, b), "channels_disagree"


def http_get(url, headers=None, timeout=60):
    h = {"User-Agent": UA}
    h.update(headers or {})
    req = urllib.request.Request(url, headers=h)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def http_json(url, headers=None, timeout=60):
    return json.loads(http_get(url, headers, timeout))
