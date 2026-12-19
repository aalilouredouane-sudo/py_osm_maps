"""Weighted maps: allocation of the weights of OSM features to the grid (equivalent of allocate_weights).

For each feature code (ABO, AIR, EDU, PCP...):
1. Overpass query on the key=value pairs of the code;
2. features whose nearest grid point is further than sqrt(2) x grid step are dropped;
3. split into polygons / points; points already inside a polygon are dropped;
4. (PCP only) commercial centres are detected with a sliding 3x3 window;
5. each object gives its nearest grid point the weight object_area / total_area x Weight
   (an isolated point counts for the average polygon area).

Deliberate differences with the R code:
- the nearest-neighbour search is done in metres (local projection), not in raw degrees;
- multipolygons (relations) are also filtered by distance (R only filtered points and simple
  polygons, so a distant relation could give its weight to a grid point on the edge);
- only tagged nodes are points. In R, osmdata's osm_points also holds every vertex of the
  returned ways; vertices of polygons were removed (within 1 m of a polygon) but vertices of
  lines (bridges, platforms...) were kept and each counted as one object. Lines themselves are
  ignored in both versions. Checked on Geneva: R hit 211 grid points for TRA, Python 115.
"""

from __future__ import annotations

import logging
import math
import time
from dataclasses import dataclass, field
from pathlib import Path

import geopandas as gpd
import numpy as np
import pandas as pd
from scipy.spatial import cKDTree
from shapely.ops import unary_union

from . import overpass
from .base_map import write_grid_csv
from .config import DEFAULT_PROFILE, FEATURE_COLS, FEATURE_SEP, TOTAL_COL, WEIGHT_PREFIX, WGS84
from .geometry import areas_m2, buffer_m, earth_dist, polygons_gdf, project_lonlat, regular_grid

log = logging.getLogger(__name__)


@dataclass
class FeatureResult:
    """Detailed result of one feature code (used by the diagnostics)."""

    code: str
    info: str
    weight: float
    n_raw: int = 0
    removed: gpd.GeoDataFrame = field(default_factory=lambda: polygons_gdf([]))  # too far from the grid
    polygons: gpd.GeoDataFrame = field(default_factory=lambda: polygons_gdf([]))
    points: gpd.GeoDataFrame = field(default_factory=lambda: polygons_gdf([]))
    pcp_other_polygons: gpd.GeoDataFrame | None = None  # PCP: retail that is not a commercial centre
    pcp_other_points: gpd.GeoDataFrame | None = None
    seconds: float = 0.0


@dataclass
class WeightedMap:
    city_name: str
    grid: pd.DataFrame  # lon, lat, PROFILE, W_<code>..., WEIGHT (R string format), W_TOTAL
    features: dict[str, FeatureResult]

    def summary(self) -> pd.DataFrame:
        """One row per feature code: OSM objects found, dropped, kept, grid points hit."""
        rows = []
        for code, r in self.features.items():
            col = WEIGHT_PREFIX + code
            rows.append({
                "code": code, "info": r.info, "weight": r.weight, "osm_objects": r.n_raw,
                "dropped_too_far": len(r.removed), "polygons_kept": len(r.polygons), "points_kept": len(r.points),
                "grid_points_hit": int((self.grid[col] > 0).sum()) if col in self.grid else 0,
                "seconds": round(r.seconds, 1),
            })
        return pd.DataFrame(rows)


def load_feature_table(path: Path) -> pd.DataFrame:
    """Read the feature table (Key;Value;Info;Code;Weight, same file as FeatureTerror.csv in R)."""
    df = pd.read_csv(path, sep=FEATURE_SEP)
    missing = set(FEATURE_COLS) - set(df.columns)
    if missing:
        raise ValueError(f"{path}: missing columns {sorted(missing)}")
    df["Key"] = df["Key"].str.strip()
    df["Value"] = df["Value"].str.strip()
    return df


class GridIndex:
    """Nearest grid point search (replaces createTree / knnLookup in R)."""

    def __init__(self, grid: pd.DataFrame):
        self.lon = grid["lon"].to_numpy()
        self.lat = grid["lat"].to_numpy()
        self.lat0 = float(np.mean(self.lat))
        self.tree = cKDTree(project_lonlat(self.lon, self.lat, self.lat0))

    def nearest(self, lon, lat) -> tuple[np.ndarray, np.ndarray]:
        """Index of the nearest grid point and haversine distance to it (m)."""
        lon, lat = np.asarray(lon), np.asarray(lat)
        if lon.size == 0:
            return np.array([], dtype=int), np.array([], dtype=float)
        _, idx = self.tree.query(project_lonlat(lon, lat, self.lat0), k=1)
        return idx, earth_dist(lon, lat, self.lon[idx], self.lat[idx])


def _xy(gdf: gpd.GeoDataFrame, use_centroid: bool) -> tuple[np.ndarray, np.ndarray]:
    if gdf.empty:
        return np.array([]), np.array([])
    geoms = gdf.to_crs(gdf.estimate_utm_crs()).centroid.to_crs(WGS84) if use_centroid else gdf.geometry
    return geoms.x.to_numpy(), geoms.y.to_numpy()


def _plain(gdf: gpd.GeoDataFrame) -> gpd.GeoDataFrame:
    """Keep only the geometry and the name (lighter outputs)."""
    cols = [c for c in ("name",) if c in gdf.columns]
    return gpd.GeoDataFrame(gdf[cols].reset_index(drop=True), geometry=gdf.geometry.values, crs=WGS84)


def remove_distant_features(parts: dict, index: GridIndex, max_dist: float):
    """Drop the objects whose nearest grid point is further than `max_dist` metres."""
    kept, removed = {}, []
    for kind, gdf in parts.items():
        if gdf.empty:
            kept[kind] = gdf
            continue
        _, dist = index.nearest(*_xy(gdf, use_centroid=kind != "points"))
        ok = dist <= max_dist
        kept[kind] = gdf[ok]
        removed.append(_plain(gdf[~ok]))
    removed = pd.concat(removed, ignore_index=True) if removed else polygons_gdf([])
    return kept, gpd.GeoDataFrame(removed, geometry="geometry", crs=WGS84)


def merge_polygons(polygons: gpd.GeoDataFrame, multipolygons: gpd.GeoDataFrame) -> gpd.GeoDataFrame:
    """Equivalent of get_polygon_multipolygon: explode relations, merge overlaps if both exist."""
    if not polygons.empty and not multipolygons.empty:
        out = polygons_gdf([unary_union(list(polygons_gdf(polygons.geometry).geometry)
                                        + list(polygons_gdf(multipolygons.geometry).geometry))])
    elif not multipolygons.empty:
        out = polygons_gdf(multipolygons.geometry)
    elif not polygons.empty:
        out = polygons_gdf(polygons.geometry)
    else:
        return polygons_gdf([])
    out = out[~out.geometry.is_empty]
    return out[areas_m2(out) > 0].reset_index(drop=True) if not out.empty else out


def points_outside_polygons(points: gpd.GeoDataFrame, polygons: gpd.GeoDataFrame) -> gpd.GeoDataFrame:
    """Drop the points lying in (or within 1 m of) a polygon: they describe the same object."""
    if points.empty:
        return polygons_gdf([])
    if polygons.empty:
        return _plain(points)
    buf = unary_union(list(buffer_m(polygons, 1).geometry))
    return _plain(points[~points.intersects(buf)])


def commercial_centers(polygons: gpd.GeoDataFrame, points: gpd.GeoDataFrame, full_grid: pd.DataFrame,
                       average_area: float, area_min: float) -> tuple[np.ndarray, np.ndarray]:
    """Commercial centre detection (PCP), vectorised version of get_commercial_centers.

    The retail area (buildings + points x average area) is summed in every window of 3x3 points
    of the full grid (2x2 cells). Any object in a window whose area exceeds `area_min` is a
    commercial centre. Returns two boolean masks (polygons, points).
    """
    lons = np.sort(full_grid["lon"].unique())
    lats = np.sort(full_grid["lat"].unique())
    if len(lons) < 3 or len(lats) < 3:
        return np.zeros(len(polygons), bool), np.zeros(len(points), bool)

    px, py = _xy(polygons, use_centroid=True)
    qx, qy = _xy(points, use_centroid=False)
    x, y = np.concatenate([px, qx]), np.concatenate([py, qy])
    area = np.concatenate([areas_m2(polygons) if len(polygons) else np.array([]), np.full(len(qx), average_area)])

    # cell (r, c) of each object, between two consecutive grid lines
    c = np.searchsorted(lons, x, side="left") - 1
    r = np.searchsorted(lats, y, side="left") - 1
    inside = (c >= 0) & (c <= len(lons) - 2) & (r >= 0) & (r <= len(lats) - 2)

    cells = np.zeros((len(lats) - 1, len(lons) - 1))
    np.add.at(cells, (r[inside], c[inside]), area[inside])
    window = cells[:-1, :-1] + cells[1:, :-1] + cells[:-1, 1:] + cells[1:, 1:]  # 2x2 cells = 3x3 points
    flag = np.pad(window > area_min, 1)
    covered = flag[:-1, :-1] | flag[1:, :-1] | flag[:-1, 1:] | flag[1:, 1:]  # cell covered by a flagged window

    is_center = np.zeros(len(x), bool)
    is_center[inside] = covered[r[inside], c[inside]]
    return is_center[: len(px)], is_center[len(px):]


def format_weights(values: np.ndarray) -> list[str]:
    """Rounding as format(x, digits=2) in R: the smallest value keeps 2 significant digits."""
    vmin = float(np.min(values))
    decimals = max(0, 1 - math.floor(math.log10(vmin))) if vmin > 0 else 2
    return [f"{round(v, decimals):.15g}" for v in values]


def allocate_feature_weights(weights: np.ndarray, index: GridIndex, polygons: gpd.GeoDataFrame,
                             points: gpd.GeoDataFrame, weight: float, average_area: float) -> np.ndarray:
    """Add the weight of one feature to `weights` (one value per grid point)."""
    poly_area = areas_m2(polygons) if len(polygons) else np.array([])
    total = poly_area.sum() + len(points) * average_area
    if total <= 0:
        return weights
    if len(polygons):
        idx, _ = index.nearest(*_xy(polygons, use_centroid=True))
        np.add.at(weights, idx, poly_area / total * weight)
    if len(points):
        idx, _ = index.nearest(*_xy(points, use_centroid=False))
        np.add.at(weights, idx, np.full(len(idx), average_area / total * weight))
    return weights


def build_weighted_map(city_name: str, grid: pd.DataFrame, bbox: tuple[float, float, float, float],
                       features: pd.DataFrame, step_m: float, area_min: float,
                       codes: list[str] | None = None) -> WeightedMap:
    """Allocate the weights of every feature code (or of `codes` only) to the grid."""
    out = grid[["lon", "lat"]].copy()
    weight_str = grid["WEIGHT"].fillna("").astype(str).str.strip() if "WEIGHT" in grid else pd.Series("", index=grid.index)
    weight_str = weight_str.where(weight_str != "", "1").to_numpy(dtype=object)
    out["PROFILE"] = grid["PROFILE"] if "PROFILE" in grid else DEFAULT_PROFILE

    index = GridIndex(out)
    full_grid = regular_grid(bbox, step_m)
    max_dist = math.sqrt(2) * step_m
    results: dict[str, FeatureResult] = {}

    all_codes = list(dict.fromkeys(features["Code"]))
    unknown = set(codes or []) - set(all_codes)
    if unknown:
        raise ValueError(f"Unknown feature codes {sorted(unknown)}; available: {all_codes}")

    for code in codes or all_codes:
        t0 = time.time()
        rows = features[features["Code"] == code]
        res = FeatureResult(code, str(rows["Info"].iloc[0]), float(rows["Weight"].iloc[0]))
        tags: dict[str, list[str]] = {}
        for k, v in zip(rows["Key"], rows["Value"]):
            tags.setdefault(k, []).append(v)

        log.info("[%s] %s (%s): %s", city_name, code, res.info, tags)
        raw = overpass.features_in_bbox(bbox, tags)
        res.n_raw = len(raw)
        parts, res.removed = remove_distant_features(overpass.split_by_type(raw), index, max_dist)

        polygons = merge_polygons(parts["polygons"], parts["multipolygons"])
        points = points_outside_polygons(parts["points"], polygons)
        average_area = float(np.mean(areas_m2(polygons))) if len(polygons) else 1.0

        if code == "PCP" and (len(polygons) or len(points)):
            m_poly, m_pts = commercial_centers(polygons, points, full_grid, average_area, area_min)
            res.pcp_other_polygons, res.pcp_other_points = polygons[~m_poly], points[~m_pts]
            polygons, points = polygons[m_poly], points[m_pts]

        res.polygons, res.points = polygons, points
        w = allocate_feature_weights(np.zeros(len(out)), index, polygons, points, res.weight, average_area)
        out[WEIGHT_PREFIX + code] = w
        hit = w > 0
        if hit.any():
            weight_str[hit] = weight_str[hit] + np.array([f"_{code}_{s}" for s in format_weights(w[hit])], dtype=object)

        res.seconds = time.time() - t0
        results[code] = res
        log.info("[%s] %s: %d OSM objects, %d dropped (too far), %d polygons, %d points, %d grid points hit (%.1fs)",
                 city_name, code, res.n_raw, len(res.removed), len(polygons), len(points), int(hit.sum()), res.seconds)

    out["WEIGHT"] = weight_str
    w_cols = [c for c in out.columns if c.startswith(WEIGHT_PREFIX)]
    out[TOTAL_COL] = out[w_cols].sum(axis=1) if w_cols else 0.0
    return WeightedMap(city_name, out, results)


def save_weighted_map(wm: WeightedMap, out_dir: Path) -> None:
    """R-format CSV (lon, lat, WEIGHT, PROFILE), wide CSV (one numeric column per feature) and
    the per-feature summary."""
    out_dir.mkdir(parents=True, exist_ok=True)
    write_grid_csv(wm.grid, out_dir / f"{wm.city_name}_weighted.csv")
    wm.grid.drop(columns=["WEIGHT"]).to_csv(out_dir / f"{wm.city_name}_weighted_wide.csv", index=False,
                                            float_format="%.6g")
    wm.summary().to_csv(out_dir / f"{wm.city_name}_feature_summary.csv", index=False)
