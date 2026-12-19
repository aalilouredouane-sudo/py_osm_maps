"""Unit and end-to-end tests, offline (Overpass / Nominatim are replaced by synthetic data).

Run from py_osm_maps/:  python -m unittest discover tests -v
"""

import tempfile
import unittest
from pathlib import Path
from unittest import mock

import geopandas as gpd
import numpy as np
import pandas as pd
from shapely.geometry import LineString, Point, box

from osm_maps import base_map, overpass, viz, weighted_map
from osm_maps.base_map import build_base_map, load_base_map, read_grid_csv, save_base_map, write_grid_csv
from osm_maps.geometry import (
    dissolve_zones,
    earth_dist,
    regular_grid,
    rounded_bbox,
    signif_ceiling,
    signif_floor,
)
from osm_maps.weighted_map import (
    GridIndex,
    allocate_feature_weights,
    build_weighted_map,
    commercial_centers,
    format_weights,
    merge_polygons,
    points_outside_polygons,
    save_weighted_map,
)

ROOT = Path(__file__).resolve().parents[1]
R_GRIDS = ROOT / "inputs" / "r_true_maps"
WGS84 = "EPSG:4326"


def _osm_gdf(rows):
    """Fake osmnx result: rows of (element, id, tags dict, geometry), indexed by (element, id)."""
    if not rows:
        return gpd.GeoDataFrame(geometry=[], crs=WGS84)
    idx = pd.MultiIndex.from_tuples([(e, i) for e, i, _, _ in rows], names=["element", "id"])
    data = pd.DataFrame([t for _, _, t, _ in rows], index=idx)
    return gpd.GeoDataFrame(data, geometry=[g for *_, g in rows], crs=WGS84)


# synthetic city of ~2.2 x 2.2 km, with a park, a lake and a river
CITY = box(2.30, 48.84, 2.33, 48.86)
PARK = box(2.305, 48.845, 2.312, 48.852)        # ~0.6 km²: excluded
SMALL_GARDEN = box(2.320, 48.855, 2.3203, 48.8552)  # ~500 m²: too small, stays in the grid
LAKE = box(2.322, 48.842, 2.327, 48.846)
RIVER = LineString([(2.29, 48.857), (2.34, 48.857)])
SCHOOLS = [box(2.315, 48.850, 2.316, 48.851), box(2.325, 48.855, 2.3252, 48.8551)]
SCHOOL_POINTS = [Point(2.3155, 48.8505), Point(2.302, 48.858)]  # the first one is inside a school polygon
FAR_SCHOOL = box(2.50, 48.95, 2.501, 48.951)                  # far from the grid: dropped


def fake_features_in_bbox(bbox, tags):
    if "leisure" in tags:
        return _osm_gdf([("way", 1, {"leisure": "park"}, PARK), ("way", 2, {"leisure": "garden"}, SMALL_GARDEN)])
    if tags == {"water": ["lake", "lagoon", "basin"]}:
        return _osm_gdf([("way", 3, {"water": "lake"}, LAKE)])
    if "waterway" in tags:
        return _osm_gdf([("way", 4, {"waterway": "river"}, RIVER)])
    if "amenity" in tags:
        rows = [("way", 10 + i, {"amenity": "school"}, g) for i, g in enumerate(SCHOOLS)]
        rows += [("node", 20 + i, {"amenity": "school"}, g) for i, g in enumerate(SCHOOL_POINTS)]
        rows += [("way", 30, {"amenity": "school"}, FAR_SCHOOL)]
        return _osm_gdf(rows)
    return _osm_gdf([])


class TestGeometry(unittest.TestCase):
    def test_signif(self):
        self.assertAlmostEqual(signif_floor(2.57452, 4), 2.574)
        self.assertAlmostEqual(signif_ceiling(2.57452, 4), 2.575)
        self.assertAlmostEqual(signif_floor(-3.88895, 4), -3.889)
        self.assertAlmostEqual(signif_ceiling(40.64373, 4), 40.65)

    def test_earth_dist_one_degree_of_latitude(self):
        self.assertAlmostEqual(float(earth_dist(0, 0, 0, 1)), 111_321, delta=150)

    def test_rounded_bbox_outwards(self):
        b = rounded_bbox(box(2.22412, 48.81557, 2.46976, 48.90215), 4)
        np.testing.assert_allclose(b, (2.224, 48.81, 2.47, 48.91))

    def test_grid_is_cell_centred(self):
        g = regular_grid((0.0, 0.0, 0.01, 0.01), 200)
        self.assertEqual(len(g), 36)  # ~1113 m / 200 m -> 6 x 6
        self.assertTrue(g["lon"].min() > 0 and g["lon"].max() < 0.01)

    def test_grid_step_matches_r_palma(self):
        r = read_grid_csv(R_GRIDS / "Palma.csv")
        r_step = np.min(np.diff(np.unique(r["lon"].round(10))))
        py = regular_grid((2.574, 39.40, 2.89, 39.67), 200)
        self.assertAlmostEqual(np.min(np.diff(np.unique(py["lon"].round(10)))), r_step, delta=r_step * 0.02)

    def test_dissolve_zones_drops_small_zones(self):
        big, small = box(0, 0, 0.01, 0.01), box(0.02, 0.02, 0.0201, 0.0201)
        out = dissolve_zones(gpd.GeoDataFrame(geometry=[big, small], crs=WGS84), 40000, "true")
        self.assertTrue(out.equals(big))

    def test_mercator_area_is_inflated(self):
        """At 60° N, a 30 000 m² zone is ~120 000 m² in EPSG:3857 (factor 1/cos²(lat) = 4)."""
        side = np.sqrt(30000) / 111_320  # degrees of latitude
        z = box(10, 60, 10 + side * 2, 60 + side)  # ~30 000 m² (cos 60° = 0.5)
        gdf = gpd.GeoDataFrame(geometry=[z], crs=WGS84)
        self.assertIsNone(dissolve_zones(gdf, 40000, "true"))
        self.assertIsNotNone(dissolve_zones(gdf, 40000, "mercator"))


class TestCsv(unittest.TestCase):
    def test_r_format_roundtrip(self):
        df = pd.DataFrame({"lon": [1.5, 2.25], "lat": [3.0, 4.125], "WEIGHT": [1, 1], "PROFILE": ["Neutral"] * 2})
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "x.csv"
            write_grid_csv(df, p)
            lines = p.read_text().splitlines()
            self.assertEqual(lines[0], '"","lon","lat","WEIGHT","PROFILE"')
            self.assertEqual(lines[1], '"1",1.5,3,1,"Neutral"')
            pd.testing.assert_frame_equal(read_grid_csv(p), df)

    def test_reads_r_grid(self):
        r = read_grid_csv(R_GRIDS / "Palma.csv")
        self.assertEqual(list(r.columns), ["lon", "lat", "WEIGHT", "PROFILE"])


def _grid(n=5, step=0.002):
    xs, ys = np.meshgrid(np.arange(n) * step, np.arange(n) * step)
    return pd.DataFrame({"lon": xs.ravel(), "lat": ys.ravel()})


class TestWeights(unittest.TestCase):
    def test_allocation_is_area_proportional_and_sums_to_weight(self):
        grid = _grid()
        polys = gpd.GeoDataFrame(geometry=[box(-0.0001, -0.0001, 0.0001, 0.0001),
                                           box(0.0079, 0.0079, 0.0083, 0.0083)], crs=WGS84)  # 4x larger
        pts = gpd.GeoDataFrame(geometry=[Point(0.004, 0.004)], crs=WGS84)
        w = allocate_feature_weights(np.zeros(len(grid)), GridIndex(grid), polys, pts, weight=2.0, average_area=0.0)
        self.assertAlmostEqual(w.sum(), 2.0)
        self.assertAlmostEqual(w.max(), 2.0 * 4 / 5, delta=0.02)

    def test_points_inside_polygons_are_dropped(self):
        polys = gpd.GeoDataFrame(geometry=[box(0, 0, 0.001, 0.001)], crs=WGS84)
        pts = gpd.GeoDataFrame(geometry=[Point(0.0005, 0.0005), Point(0.01, 0.01)], crs=WGS84)
        out = points_outside_polygons(pts, polys)
        self.assertEqual(len(out), 1)
        self.assertAlmostEqual(out.geometry.iloc[0].x, 0.01)

    def test_overlapping_polygons_and_relations_are_merged(self):
        a = gpd.GeoDataFrame(geometry=[box(0, 0, 0.001, 0.001)], crs=WGS84)
        b = gpd.GeoDataFrame(geometry=[box(0.0005, 0, 0.0015, 0.001)], crs=WGS84)
        self.assertEqual(len(merge_polygons(a, b)), 1)

    def test_commercial_centres_window(self):
        full = _grid(n=6, step=0.002)
        polys = gpd.GeoDataFrame(geometry=[box(0.0025, 0.0025, 0.0035, 0.0035),   # ~12 000 m²
                                           box(0.0091, 0.0091, 0.0092, 0.0092)],  # ~120 m², isolated
                                 crs=WGS84)
        pts = gpd.GeoDataFrame(geometry=[Point(0.0031, 0.0021)], crs=WGS84)  # in a window with the large store
        m_poly, m_pts = commercial_centers(polys, pts, full, average_area=100, area_min=3500)
        self.assertEqual(m_poly.tolist(), [True, False])
        self.assertEqual(m_pts.tolist(), [True])

    def test_format_weights_as_r_format_digits_2(self):
        self.assertEqual(format_weights(np.array([0.5, 0.0123])), ["0.5", "0.012"])
        self.assertEqual(format_weights(np.array([1.0])), ["1"])


@mock.patch.object(overpass, "features_in_bbox", side_effect=fake_features_in_bbox)
@mock.patch.object(base_map.overpass, "relation_geometry", return_value=CITY)
class TestEndToEnd(unittest.TestCase):
    def test_base_and_weighted_maps(self, *_):
        bm = build_base_map("Testville", 1, step_m=200, min_zone_area_m2=40000, area_mode="true")
        x, y = bm.grid["lon"], bm.grid["lat"]
        self.assertGreater(len(bm.grid), 50)
        self.assertFalse(((x > 2.305) & (x < 2.312) & (y > 48.845) & (y < 48.852)).any(), "point in the park")
        self.assertFalse(((y > 48.8566) & (y < 48.8574)).any(), "point in the river buffer")
        self.assertTrue(CITY.buffer(1e-9).contains(gpd.points_from_xy(x, y)).all())
        self.assertEqual(list(bm.grid.columns), ["lon", "lat", "WEIGHT", "PROFILE"])

        features = pd.DataFrame({"Key": ["amenity"], "Value": ["school"], "Info": ["Education"], "Code": ["EDU"],
                                 "Weight": [3.0]})
        wm = build_weighted_map("Testville", bm.grid, bm.bbox, features, 200, 3500)
        self.assertAlmostEqual(wm.grid["W_EDU"].sum(), 3.0)
        res = wm.features["EDU"]
        self.assertEqual((len(res.polygons), len(res.points), len(res.removed)), (2, 1, 1))
        self.assertTrue(wm.grid["WEIGHT"].str.startswith("1").all())
        self.assertTrue(wm.grid.loc[wm.grid["W_EDU"] > 0, "WEIGHT"].str.contains("_EDU_").all())

        with tempfile.TemporaryDirectory() as d:
            out = Path(d)
            save_base_map(bm, out)
            save_weighted_map(wm, out)
            back = load_base_map("Testville", out)
            self.assertEqual(len(back.grid), len(bm.grid))
            viz.plot_base_map_png(back, out / "b.png", dpi=50)
            viz.base_map_html(back, out / "b.html")
            viz.weighted_map_html(wm, back, out / "w.html")
            viz.diagnostics_html(wm, back, out / "d.html")
            stats = viz.parity_html(back, bm.grid, out / "p.html")
            self.assertEqual(stats["jaccard"], 1.0)
            html = (out / "w.html").read_text()
            self.assertIn("tile.openstreetmap.org", html)
            self.assertNotIn("cartocdn", html)
            for f in ("Testville.csv", "Testville_weighted.csv", "Testville_weighted_wide.csv",
                      "Testville_feature_summary.csv", "b.png", "d.html", "p.html"):
                self.assertTrue((out / f).exists(), f)


if __name__ == "__main__":
    unittest.main()
