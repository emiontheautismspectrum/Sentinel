from datetime import date

import numpy as np
import pytest
from affine import Affine

from pipeline.aoi import Grid
from pipeline.period import Period


@pytest.fixture
def utm_grid() -> Grid:
    """100 x 100 px, 10 m, UTM 42N (Tashkent region)."""
    return Grid(epsg=32642, transform=Affine(10.0, 0.0, 500000.0, 0.0, -10.0, 4600000.0), width=100, height=100)


@pytest.fixture
def summer_2023() -> Period:
    return Period(date(2023, 6, 1), date(2023, 8, 31))


@pytest.fixture
def rng() -> np.random.Generator:
    return np.random.default_rng(42)


@pytest.fixture
def scenario(tmp_path, monkeypatch):
    """Factory for a synthetic AOI + clear-cut CLI scenario (see helpers.make_scenario)."""
    from helpers import make_scenario

    return make_scenario(tmp_path, monkeypatch)
