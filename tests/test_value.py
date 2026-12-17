"""Value scenarios are pure arithmetic on config + simulator outputs; check the formulas and monotonicity."""
from turnsight.value import bank_value, biz_values, loader_breakeven, tornado, turn_time_value


def test_turn_time_value_formula():
    b = biz_values({"biz_turns_per_day": 6, "biz_fleet_size": 100, "biz_operating_days": 365, "biz_realisable_share": 0.25,
                    "biz_sector_block_min": 100, "biz_contribution_per_sector_inr": 150000})
    v = turn_time_value(2.0, 50.0, b)
    assert v["freed_aircraft_min_per_year"] == 2.0 * 6 * 100 * 365
    assert abs(v["extra_sectors_per_year"] - 0.25 * 438000 / 150) < 1e-9
    assert abs(v["value_inr_per_year"] - v["extra_sectors_per_year"] * 150000) < 1e-6


def test_bank_and_breakeven():
    b = biz_values({"biz_banks_per_station_day": 6, "biz_operating_days": 365, "biz_cost_per_delay_min_inr": 5000,
                    "biz_belt_loader_annual_cost_inr": 2_500_000})
    assert bank_value(10.0, b)["delay_min_avoided_per_station_year"] == 10 * 6 * 365
    be = loader_breakeven(10.0, b)
    assert abs(be["breakeven_cost_per_delay_min_inr"] - 2_500_000 / 21900) < 1e-9
    assert loader_breakeven(0.0, b)["breakeven_cost_per_delay_min_inr"] is None


def test_tornado_sorted_and_monotone():
    rows = tornado(lambda bb: turn_time_value(2.0, 47.0, bb), ["biz_fleet_size", "biz_realisable_share"], "value_inr_per_year")
    assert rows[0]["swing"] >= rows[1]["swing"]
    for r in rows:
        assert r["out_high"] > r["out_low"]  # value increases with fleet and realisable share
