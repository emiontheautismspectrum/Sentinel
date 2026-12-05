import numpy as np
import pytest
from pyproj import Geod
from shapely.geometry import shape

from pipeline.postprocess.area import area_ha, mask_area_ha
from pipeline.postprocess.vectorize import polygonize, to_feature_collection


def test_square_of_known_size(utm_grid):
    mask = np.zeros(utm_grid.shape, bool)
    mask[10:40, 20:50] = True  # 30 x 30 px of 10 m = 300 m x 300 m = 9 ha
    mask[80:82, 80:81] = True  # 2 px = 0.02 ha, below the 0.5 ha minimum
    patches = polygonize(mask, utm_grid, min_area_ha=0.5)

    assert len(patches.polygons) == 1 and patches.dropped == 1
    assert patches.areas_ha[0] == pytest.approx(9.0, rel=0.01)
    assert mask_area_ha(patches.mask, utm_grid) == pytest.approx(9.0, rel=0.01)
    assert patches.mask.sum() == 900 and not patches.mask[80:82, 80:81].any()

    fc = to_feature_collection(patches, utm_grid)
    feat = fc["features"][0]
    assert feat["properties"] == {"area_ha": pytest.approx(9.0, rel=0.01), "cause": None, "became": None, "confidence": None}
    # Geometry is in lon/lat; its geodesic area must still be ~9 ha (UTM scale error < 0.2 %).
    lon, lat = shape(feat["geometry"]).exterior.coords.xy
    assert 60 < min(lon) < 72 and 35 < min(lat) < 45
    geod_area_ha = abs(Geod(ellps="WGS84").geometry_area_perimeter(shape(feat["geometry"]))[0]) / 1e4
    assert geod_area_ha == pytest.approx(9.0, rel=0.01)
    # RFC 7946: exterior ring counter-clockwise
    assert shape(feat["geometry"]).exterior.is_ccw


def test_area_refuses_degrees():
    from shapely.geometry import box

    with pytest.raises(ValueError):
        area_ha(box(69, 41, 69.01, 41.01), 4326)


def test_empty_mask(utm_grid):
    patches = polygonize(np.zeros(utm_grid.shape, bool), utm_grid)
    assert patches.polygons == [] and patches.total_area_ha == 0 and not patches.mask.any()
    assert to_feature_collection(patches, utm_grid) == {"type": "FeatureCollection", "features": []}


def test_patch_with_hole_keeps_hole(utm_grid):
    mask = np.zeros(utm_grid.shape, bool)
    mask[10:30, 10:30] = True
    mask[15:20, 15:20] = False  # 25 px hole
    patches = polygonize(mask, utm_grid, min_area_ha=0.5)
    assert patches.areas_ha[0] == pytest.approx((400 - 25) * 100 / 1e4)
    np.testing.assert_array_equal(patches.mask, mask)
