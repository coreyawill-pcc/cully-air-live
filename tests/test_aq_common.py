"""Run: python3 tests/test_aq_common.py"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))
from aq_common import combine_channels, epa_correct_atm, pm25_to_aqi  # noqa: E402

# Low range matches the published equation exactly
assert abs(epa_correct_atm(10, 60) - (0.524 * 10 - 0.0862 * 60 + 5.75)) < 1e-9
# The piecewise correction is continuous at every breakpoint
for x in (30, 50, 210, 260):
    assert abs(epa_correct_atm(x - 1e-9, 55) - epa_correct_atm(x, 55)) < 1e-3, x
# Missing humidity falls back to 50%
assert epa_correct_atm(20, None) == epa_correct_atm(20, 50)
# A/B channels: average when they agree, lower one when they don't
assert combine_channels(10, 12) == (11.0, "ok")
assert combine_channels(10, 40) == (10, "channels_disagree")
assert combine_channels(None, 8) == (8, "one_channel")
# 2024 AQI breakpoints
assert (pm25_to_aqi(9.0), pm25_to_aqi(9.1), pm25_to_aqi(35.4), pm25_to_aqi(55.5)) == (50, 51, 100, 151)
print("all tests passed")
