"""Before/after pairs with different offsets (across processing baseline 04.00).

Allowed only when each period's offset is confirmed independently (metadata AND
agreeing values or clear water) or given explicitly per period; otherwise refused.
"""

import json

import numpy as np
import pytest
import rasterio

from pipeline import config, run
from pipeline.sources import local_files
from pipeline.sources.local_files import FileEvidence, is_confirmed

from helpers import SUMMER_23, SUMMER_24


def _tag(paths, **tags):
    for path in paths:
        with rasterio.open(path, "r+") as dst:
            dst.update_tags(**tags)


def _raw_offset(paths):
    """Turn harmonized files into raw processing-baseline >= 04.00 DN (+1000)."""
    for path in paths:
        with rasterio.open(path, "r+") as dst:
            for i in range(1, 7):
                dst.write(dst.read(i) + 1000, i)


def _before(sc):
    return sorted(sc.inputs.glob("S2_2023*.tif"))


def _after(sc):
    return sorted(sc.inputs.glob("S2_2024*.tif"))


def _ev(metadata, share=None, dark=None):
    return FileEvidence(path=None, kind="int", metadata=metadata, clear_values=5000,
                        share_below=share, dark_target=dark, float_verified=True)


@pytest.mark.parametrize("ev,offset,expected", [
    (_ev(-1000, share=0.0), -1000, True),     # tag + no visible values below 1000
    (_ev(-1000, dark=-1000), -1000, True),    # tag + bright water
    (_ev(-1000, share=None), -1000, False),   # tag, too few values, no water
    (_ev(0, share=0.4), 0, True),             # tag + many visible values below 1000
    (_ev(0, dark=0), 0, True),                # tag + dark water
    (_ev(0, share=0.0), 0, False),            # tag 0 on a bright scene: accepted, not confirmed
    (_ev(None, share=0.4, dark=0), 0, False),  # no metadata: clear water alone decides, never confirms
    (_ev(0, share=0.4), -1000, False),        # tag disagrees with the offset
])
def test_confirmation_rule(ev, offset, expected):
    assert is_confirmed(ev, offset) is expected


def _composite_value(out, name, band, row, col):
    with rasterio.open(out / f"{name}.tif") as src:
        return src.read(list(src.descriptions).index(band) + 1)[row, col]


def test_confirmed_pair_is_accepted_with_correct_reflectance(scenario):
    sc = scenario()
    _tag(_before(sc), PROCESSING_BASELINE="03.01")
    _raw_offset(_after(sc))
    _tag(_after(sc), PROCESSING_BASELINE="05.10")
    assert sc.cli(SUMMER_23, SUMMER_24, "--run-id", "pair", "--evaluate") == 0
    out = sc.results / "pair"
    # forest pixel outside the clear-cut: the same surface reflectance in both periods
    for name in ("composite_before", "composite_after"):
        assert _composite_value(out, name, "B08", 10, 10) == pytest.approx(0.35)
        assert _composite_value(out, name, "B04", 10, 10) == pytest.approx(0.04)
    # inside the clear-cut after: harmonized B04 1500, B08 2000
    assert _composite_value(out, "composite_after", "B04", 50, 50) == pytest.approx(0.15)
    result = json.loads((out / "result.json").read_text())
    assert result["stats"]["loss_area_ha"] == pytest.approx(16.0)  # same as a single-baseline run
    inputs = json.loads((out / "metrics.json").read_text())["inputs"]
    assert (inputs["before"]["input_boa_offset"], inputs["after"]["input_boa_offset"]) == (0, -1000)
    assert inputs["before"]["input_offset_confirmed"] and inputs["after"]["input_offset_confirmed"]


@pytest.mark.parametrize("weak", ["before", "after"])
def test_unconfirmed_pair_is_refused(scenario, caplog, weak):
    sc = scenario()
    _raw_offset(_after(sc))
    # the other period is tagged and confirmed; the weak one has no metadata and is
    # decided by its clear water alone, which does not confirm it
    if weak == "before":
        _tag(_after(sc), PROCESSING_BASELINE="05.10")
    else:
        _tag(_before(sc), PROCESSING_BASELINE="03.01")
    assert sc.cli(SUMMER_23, SUMMER_24, "--run-id", "weak") == 2
    errors = [r.getMessage() for r in caplog.records if r.levelname == "ERROR"]
    assert len(errors) == 1 and "different reflectance scaling (BOA_ADD_OFFSET 0 vs -1000)" in errors[0]
    assert f"offset of the {weak} period is not confirmed" in errors[0]
    assert not (sc.results / "weak").exists()


def test_explicit_per_period_offsets(scenario, caplog):
    sc = scenario()
    _raw_offset(_after(sc))  # no tags at all
    assert sc.cli(SUMMER_23, SUMMER_24, "--run-id", "auto") == 2  # auto: neither period confirmed
    assert sc.cli(SUMMER_23, SUMMER_24, "--run-id", "flags",
                  "--local-offset-before", "0", "--local-offset-after", "-1000", "--evaluate") == 0
    out = sc.results / "flags"
    assert json.loads((out / "result.json").read_text())["stats"]["loss_area_ha"] == pytest.approx(16.0)
    assert _composite_value(out, "composite_after", "B08", 10, 10) == pytest.approx(0.35)
    inputs = json.loads((out / "metrics.json").read_text())["inputs"]
    assert inputs["after"]["input_offset_basis"] == "explicit --local-offset-after"
    # a per-period flag overrides --local-offset for its period only
    assert sc.cli(SUMMER_23, SUMMER_24, "--run-id", "mixed_flags",
                  "--local-offset", "0", "--local-offset-after", "-1000", "--evaluate") == 0
    inputs = json.loads((sc.results / "mixed_flags" / "metrics.json").read_text())["inputs"]
    assert inputs["before"]["input_offset_basis"] == "explicit --local-offset"
    assert inputs["after"]["input_offset_basis"] == "explicit --local-offset-after"


def test_wrong_explicit_offset_only_warns(scenario):
    """An explicit offset is the user's statement: applied even when the evidence
    disagrees, with a warning that reaches result.json."""
    sc = scenario()
    _raw_offset(_after(sc))
    assert sc.cli(SUMMER_23, SUMMER_24, "--run-id", "wrong", "--local-offset", "0") == 0
    warnings = json.loads((sc.results / "wrong" / "result.json").read_text())["warnings"]
    assert any("Period 2024-06-01/2024-08-31: --local-offset 0 disagrees" in w and "says -1000" in w for w in warnings)
    assert not any("2023-06-01/2023-08-31: --local-offset" in w for w in warnings)
