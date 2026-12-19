"""Lat/lon grid of a city (equivalent of get_OSM_map in R).

Steps:
1. city boundary (OSM relation) + city-specific fixes (city_fixes);
2. zones to exclude: parks / green areas and water (lakes, rivers buffered by 50 m, canals by
   20 m), merged and filtered by a minimum area;
3. regular grid with a `step_m` step over the bbox, kept inside the city, outside water and parks.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from pathlib import Path

import geopandas as gpd
import numpy as np
import pandas as pd
import pyogrio
import shapely
from shapely.geometry.base import BaseGeometry

from . import overpass
from .city_fixes import apply_city_fix
from .config import (
    BBOX_DIGITS,
    CANAL_BUFFER_M,
    DEFAULT_PROFILE,
    GRID_COLS,
    LAKE_TAGS,
    PARK_TAGS,
    RIVER_AREA_TAGS,
    RIVER_BUFFER_M,
    RIVER_FALLBACK_SHARE,
    WATERWAY_TAGS,
    WGS84,
)
from .geometry import areas_m2, buffer_m, clean_polygonal, dissolve_zones, polygons_gdf, regular_grid, rounded_bbox

log = logging.getLogger(__name__)


@dataclass
class BaseMap:
    city_name: str
    city: BaseGeometry
    parks: BaseGeometry | None
    water: BaseGeometry | None
    grid: pd.DataFrame  # columns lon, lat, WEIGHT, PROFILE
    bbox: tuple[float, float, float, float]
    step_m: float


def _polygons_within(gdf: gpd.GeoDataFrame, city: BaseGeometry) -> gpd.GeoDataFrame:
    """Polygons of an Overpass result, intersected with the city."""
    if gdf.empty:
        return polygons_gdf([])
    polys = gdf[gdf.geometry.geom_type.isin(["Polygon", "MultiPolygon"])]
    return polygons_gdf([g.intersection(city) for g in polygons_gdf(polys.geometry).geometry])


def _waterway_buffers(lines: gpd.GeoDataFrame, kind: str, dist: float, city: BaseGeometry) -> gpd.GeoDataFrame:
    """Waterway lines of one kind (river, canal), buffered by `dist` metres and clipped to the city."""
    if lines.empty or "waterway" not in lines:
        return polygons_gdf([])
    sel = lines[(lines["waterway"] == kind) & lines.geometry.geom_type.isin(["LineString", "MultiLineString"])]
    if sel.empty:
        return polygons_gdf([])
    buffered = buffer_m(gpd.GeoDataFrame(geometry=sel.geometry.values, crs=WGS84), dist)
    return polygons_gdf([g.intersection(city) for g in buffered.geometry])


def _total_area(gdf: gpd.GeoDataFrame) -> float:
    return float(areas_m2(gdf).sum()) if not gdf.empty else 0.0


def _intersects(geom: BaseGeometry, x: np.ndarray, y: np.ndarray) -> np.ndarray:
    shapely.prepare(geom)
    return shapely.intersects_xy(geom, x, y)


def build_base_map(city_name: str, relation_id: int, step_m: float, min_zone_area_m2: float,
                   area_mode: str) -> BaseMap:
    """Build the grid of a city. `area_mode`: see geometry.dissolve_zones."""
    log.info("[%s] boundary (OSM relation %s)", city_name, relation_id)
    raw_city = overpass.relation_geometry(relation_id)
    bbox = rounded_bbox(raw_city, BBOX_DIGITS)  # computed on the raw boundary, as in R (before clearsea)
    city = clean_polygonal(apply_city_fix(city_name, raw_city))
    city_area = _total_area(polygons_gdf([city]))

    log.info("[%s] parks / green areas", city_name)
    parks_raw = _polygons_within(overpass.features_in_bbox(bbox, PARK_TAGS), city)

    log.info("[%s] water", city_name)
    lakes = _polygons_within(overpass.features_in_bbox(bbox, LAKE_TAGS), city)
    waterways = overpass.features_in_bbox(bbox, WATERWAY_TAGS)
    rivers = _waterway_buffers(waterways, "river", RIVER_BUFFER_M, city)
    canals = _waterway_buffers(waterways, "canal", CANAL_BUFFER_M, city)
    # As in R: if the buffers cover more than 10 % of the city (large rivers, deltas...),
    # the mapped water=river areas are used instead.
    if max(_total_area(rivers), _total_area(canals)) > city_area * RIVER_FALLBACK_SHARE:
        log.info("[%s] river buffers > %.0f%% of the city: using water=river areas", city_name,
                 RIVER_FALLBACK_SHARE * 100)
        rivers = _polygons_within(overpass.features_in_bbox(bbox, RIVER_AREA_TAGS), city)
        canals = polygons_gdf([])

    parks = dissolve_zones(parks_raw, min_zone_area_m2, area_mode)
    water = dissolve_zones(pd.concat([lakes, rivers, canals], ignore_index=True), min_zone_area_m2, area_mode)

    log.info("[%s] grid (step %g m)", city_name, step_m)
    grid = regular_grid(bbox, step_m)
    x, y = grid["lon"].to_numpy(), grid["lat"].to_numpy()
    keep = _intersects(city, x, y)
    for zone in (water, parks):
        if zone is not None:
            keep &= ~_intersects(zone, x, y)
    grid = grid[keep].sort_values(["lon", "lat"]).reset_index(drop=True)
    grid["WEIGHT"] = 1
    grid["PROFILE"] = DEFAULT_PROFILE
    log.info("[%s] %d grid points", city_name, len(grid))
    return BaseMap(city_name, city, parks, water, grid, bbox, step_m)


# --------------------------------------------------------------------------- I/O


def write_grid_csv(grid: pd.DataFrame, path: Path) -> None:
    """CSV in the same format as write.csv(row.names=TRUE) in R: strings quoted, numbers not
    quoted, row number in the first column."""

    def fmt(v):
        if isinstance(v, str):
            return '"' + v.replace('"', '""') + '"'
        if isinstance(v, (float, np.floating)):
            return f"{v:.15g}"
        return str(v)

    with open(path, "w", encoding="utf-8", newline="") as f:
        f.write(",".join(f'"{c}"' for c in ["", *GRID_COLS]) + "\n")
        for i, row in enumerate(grid[GRID_COLS].itertuples(index=False), start=1):
            f.write(",".join([f'"{i}"', *(fmt(v) for v in row)]) + "\n")


def read_grid_csv(path: Path) -> pd.DataFrame:
    """Read a grid CSV written by this tool or by the R code (row-number column dropped)."""
    df = pd.read_csv(path)
    return df.drop(columns=[c for c in df.columns if c.startswith("Unnamed") or c == ""])


def save_base_map(bm: BaseMap, out_dir: Path) -> None:
    """Write the CSV (R format) and a GeoPackage with all layers (replaces the R .rds)."""
    out_dir.mkdir(parents=True, exist_ok=True)
    write_grid_csv(bm.grid, out_dir / f"{bm.city_name}.csv")
    gpkg = out_dir / f"{bm.city_name}_base.gpkg"
    gpkg.unlink(missing_ok=True)
    for name, geom in (("city", bm.city), ("parks", bm.parks), ("water", bm.water)):
        if geom is not None:
            gpd.GeoDataFrame({"name": [name]}, geometry=[geom], crs=WGS84).to_file(gpkg, layer=name)
    gpd.GeoDataFrame(bm.grid, geometry=gpd.points_from_xy(bm.grid["lon"], bm.grid["lat"]), crs=WGS84) \
        .to_file(gpkg, layer="grid")
    gpd.GeoDataFrame({"step_m": [bm.step_m], "bbox": [",".join(map(str, bm.bbox))]},
                     geometry=[shapely.box(*bm.bbox)], crs=WGS84).to_file(gpkg, layer="meta")


def load_base_map(city_name: str, out_dir: Path) -> BaseMap:
    """Read back a base map written by save_base_map."""
    gpkg = out_dir / f"{city_name}_base.gpkg"
    if not gpkg.exists():
        raise FileNotFoundError(f"{gpkg} not found: build the base map of {city_name} first")
    layers = {name for name, _ in pyogrio.list_layers(gpkg)}

    def layer(name):
        return gpd.read_file(gpkg, layer=name).geometry.iloc[0] if name in layers else None

    meta = gpd.read_file(gpkg, layer="meta")
    bbox = tuple(float(v) for v in meta["bbox"].iloc[0].split(","))
    return BaseMap(city_name, layer("city"), layer("parks"), layer("water"),
                   read_grid_csv(out_dir / f"{city_name}.csv"), bbox, float(meta["step_m"].iloc[0]))
