"""Presumed-cause rules (pipeline/cause.py): every branch, missing FIRMS, missing roads."""

import math

import pytest
from shapely.geometry import box

from pipeline import cause, config


def test_fire_by_dnbr_only_is_low_without_hotspot():
    # stage 4: medium/high fire needs a FIRMS hotspot
    c = cause.classify(-0.5, 0.30, 0.2, firms_count=0, road_distance_m=5000)
    assert c.presumed_cause == "fire" and c.cause_confidence == "low"
    assert "dNBR 0.30>=0.27" in c.cause_evidence
    c = cause.classify(-0.5, 0.80, 0.2, firms_count=None, road_distance_m=5000)  # FIRMS unavailable
    assert c.presumed_cause == "fire" and c.cause_confidence == "low"


def test_fire_by_hotspot_only_without_burn_signal_is_low():
    c = cause.classify(-0.25, 0.05, 0.2, firms_count=2, road_distance_m=5000)
    assert c.presumed_cause == "fire" and c.cause_confidence == "low"
    assert "FIRMS 2" in c.cause_evidence


def test_fire_confidence_needs_hotspot():
    assert cause.classify(-0.4, 0.3, 0.5, firms_count=1, road_distance_m=10).cause_confidence == "high"
    assert cause.classify(-0.4, 0.7, 0.5, firms_count=0, road_distance_m=10).cause_confidence == "low"
    assert cause.classify(-0.4, 0.15, 0.5, firms_count=2, road_distance_m=10).cause_confidence == "medium"


def test_fire_wins_over_logging():
    c = cause.classify(-0.6, 0.4, 0.7, firms_count=0, road_distance_m=50)
    assert c.presumed_cause == "fire"


def test_logging_compact_shape():
    c = cause.classify(-0.35, 0.1, 0.5, firms_count=0, road_distance_m=5000)
    assert c.presumed_cause == "logging" and c.cause_confidence == "medium"


def test_logging_near_road_irregular_shape():
    c = cause.classify(-0.35, 0.1, 0.2, firms_count=0, road_distance_m=150)
    assert c.presumed_cause == "logging" and c.cause_confidence == "medium"
    assert "road 150 m<=200 m" in c.cause_evidence


def test_logging_high_when_compact_and_near_road():
    assert cause.classify(-0.35, 0.1, 0.5, firms_count=0, road_distance_m=150).cause_confidence == "high"


def test_logging_needs_strong_drop():
    c = cause.classify(-0.25, 0.1, 0.9, firms_count=0, road_distance_m=10)
    assert c.presumed_cause == "degradation" and c.cause_confidence == "medium"


def test_strong_irregular_far_from_road_is_low_confidence_degradation():
    c = cause.classify(-0.45, 0.1, 0.2, firms_count=0, road_distance_m=900)
    assert c.presumed_cause == "degradation" and c.cause_confidence == "low"


def test_missing_firms_does_not_fail_and_is_stated():
    c = cause.classify(-0.25, 0.1, 0.2, firms_count=None, road_distance_m=900)
    assert c.presumed_cause == "degradation" and c.cause_confidence == "low"
    assert "FIRMS not checked" in c.cause_evidence
    # dNBR alone still finds a fire without FIRMS
    assert cause.classify(-0.4, 0.3, 0.2, firms_count=None, road_distance_m=None).presumed_cause == "fire"


def test_missing_roads_does_not_fail_and_is_stated():
    c = cause.classify(-0.4, 0.1, 0.2, firms_count=0, road_distance_m=None)
    assert c.presumed_cause == "degradation" and "roads not checked" in c.cause_evidence
    c = cause.classify(-0.4, 0.1, 0.5, firms_count=0, road_distance_m=None)
    assert c.presumed_cause == "logging" and c.cause_confidence == "medium"


def test_no_road_found_is_infinite_distance():
    c = cause.classify(-0.4, 0.1, 0.2, firms_count=0, road_distance_m=math.inf)
    assert c.presumed_cause == "degradation" and "no road found" in c.cause_evidence


def test_nan_dnbr_is_not_fire():
    c = cause.classify(-0.4, float("nan"), 0.5, firms_count=0, road_distance_m=None)
    assert c.presumed_cause == "logging" and "dNBR n/a" in c.cause_evidence


@pytest.mark.parametrize("w,h,expected", [(10, 10, math.pi / 4), (10, 100, 4 * math.pi * 1000 / 220**2)])
def test_polsby_popper(w, h, expected):
    assert cause.polsby_popper(box(0, 0, w, h)) == pytest.approx(expected)


def test_baseline_mask_year_rule():
    assert config.baseline_mask_year(2018) == 2020
    assert config.baseline_mask_year(2020) == 2020
    assert config.baseline_mask_year(2021) == 2021
    assert config.baseline_mask_year(2024) == 2021
    assert set(config.WORLDCOVER_URLS) == {2020, 2021}


# ---- stage 4: construction signal -------------------------------------------------------
def test_construction_signal_rule():
    assert cause.construction_signal(0.12, 150.0) is True
    assert cause.construction_signal(0.10, 200.0) is True  # both bounds inclusive
    assert cause.construction_signal(0.09, 150.0) is False
    assert cause.construction_signal(0.20, 250.0) is False
    assert cause.construction_signal(0.20, float("inf")) is False  # no road found
    assert cause.construction_signal(0.20, None) is None  # roads not checked
    assert cause.construction_signal(0.05, None) is False  # NDBI rule already fails
    assert cause.construction_signal(None, 50.0) is None
    assert cause.construction_signal(float("nan"), 50.0) is None


def test_construction_overrides_fire_without_hotspot():
    c = cause.classify(-0.5, 0.45, 0.2, firms_count=0, road_distance_m=80, mean_dndbi=0.15)
    assert c.presumed_cause == "logging" and c.cause_confidence == "medium" and c.construction_signal is True
    assert c.cause_evidence.startswith("clearing/construction")
    c = cause.classify(-0.5, 0.45, 0.2, firms_count=None, road_distance_m=80, mean_dndbi=0.15)  # FIRMS unchecked
    assert c.presumed_cause == "logging" and "FIRMS not checked" in c.cause_evidence
    assert c.cause_confidence == "low"


def test_construction_with_hotspot_stays_fire():
    c = cause.classify(-0.5, 0.45, 0.2, firms_count=1, road_distance_m=80, mean_dndbi=0.15)
    assert c.presumed_cause == "fire" and c.cause_confidence == "high" and c.construction_signal is True


def test_construction_turns_weak_drop_into_clearing():
    # would be degradation (dNDVI > -0.30), but NDBI rose next to a road
    c = cause.classify(-0.22, 0.05, 0.1, firms_count=0, road_distance_m=30, mean_dndbi=0.11)
    assert c.presumed_cause == "logging" and "clearing/construction" in c.cause_evidence


def test_no_construction_signal_keeps_old_rules():
    c = cause.classify(-0.22, 0.05, 0.1, firms_count=0, road_distance_m=30, mean_dndbi=0.05)
    assert c.presumed_cause == "degradation" and c.construction_signal is False
    c = cause.classify(-0.5, 0.45, 0.2, firms_count=0, road_distance_m=None, mean_dndbi=0.3)  # roads unchecked
    assert c.presumed_cause == "fire" and c.construction_signal is None and c.cause_confidence == "low"
    c = cause.classify(-0.5, None, 0.2, firms_count=1, road_distance_m=80, mean_dndbi=0.3)  # hotspot, dNBR missing
    assert c.presumed_cause == "fire" and c.cause_confidence == "low"
    c = cause.classify(-0.5, 0.1, 0.5, firms_count=0, road_distance_m=1000, mean_dndbi=None)
    assert c.presumed_cause == "logging" and c.construction_signal is None
