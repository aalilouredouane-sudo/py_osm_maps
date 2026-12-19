"""Geometry helpers (equivalents of signif.floor, earth.dist, raster(...), st_erase... in R)."""

from __future__ import annotations

import math

import geopandas as gpd
import numpy as np
import pandas as pd
from shapely import make_valid
from shapely.geometry import MultiPolygon, Polygon
from shapely.geometry.base import BaseGeometry
from shapely.ops import unary_union

from .config import EARTH_RADIUS_M, WEB_MERCATOR, WGS84


def signif_floor(x: float, n: int) -> float:
    """Round down to n significant digits (signif.floor in R)."""
    if x == 0:
        return 0.0
    pow_ = math.floor(math.log10(abs(x))) + 1 - n
    return math.floor(x / 10**pow_) * 10**pow_


def signif_ceiling(x: float, n: int) -> float:
    """Round up to n significant digits (signif.ceiling in R)."""
    if x == 0:
        return 0.0
    pow_ = math.floor(math.log10(abs(x))) + 1 - n
    return math.ceil(x / 10**pow_) * 10**pow_


def earth_dist(lon1, lat1, lon2, lat2):
    """Haversine distance in metres (vectorised), same as earth.dist() in R."""
    lon1, lat1, lon2, lat2 = (np.radians(np.asarray(v, dtype=float)) for v in (lon1, lat1, lon2, lat2))
    dlon = lon2 - lon1
    dlat = lat2 - lat1
    a = np.sin(dlat / 2) ** 2 + np.cos(lat1) * np.cos(lat2) * np.sin(dlon / 2) ** 2
    return EARTH_RADIUS_M * 2 * np.arctan2(np.sqrt(a), np.sqrt(1 - a))


def rounded_bbox(geom: BaseGeometry, digits: int) -> tuple[float, float, float, float]:
    """Bbox (xmin, ymin, xmax, ymax) rounded outwards to `digits` significant digits."""
    xmin, ymin, xmax, ymax = geom.bounds
    return (signif_floor(xmin, digits), signif_floor(ymin, digits),
            signif_ceiling(xmax, digits), signif_ceiling(ymax, digits))


def regular_grid(bbox: tuple[float, float, float, float], step_m: float) -> pd.DataFrame:
    """Regular grid of cell centres, as `coordinates(raster(extent, ncols, nrows))` in R.

    The number of columns (rows) is ceil(distance / step), the distance being measured along
    the southern (eastern) edge of the bbox, as in the R code.
    """
    xmin, ymin, xmax, ymax = bbox
    dist_x = float(earth_dist(xmin, ymin, xmax, ymin))
    dist_y = float(earth_dist(xmax, ymin, xmax, ymax))
    ncols = max(1, math.ceil(dist_x / step_m))
    nrows = max(1, math.ceil(dist_y / step_m))
    dx = (xmax - xmin) / ncols
    dy = (ymax - ymin) / nrows
    lons = xmin + (np.arange(ncols) + 0.5) * dx
    lats = ymax - (np.arange(nrows) + 0.5) * dy  # raster: first row at the top
    lon_g, lat_g = np.meshgrid(lons, lats)
    return pd.DataFrame({"lon": lon_g.ravel(), "lat": lat_g.ravel()})


def local_metric_crs(gdf: gpd.GeoDataFrame | gpd.GeoSeries) -> str:
    """Local UTM CRS, for real distances / areas in metres."""
    return gdf.to_crs(WGS84).estimate_utm_crs().to_string()


def iter_polygons(geom: BaseGeometry | None):
    """Iterate over the Polygons contained in any geometry."""
    if geom is None or geom.is_empty:
        return
    if isinstance(geom, Polygon):
        yield geom
    elif hasattr(geom, "geoms"):
        for g in geom.geoms:
            yield from iter_polygons(g)


def clean_polygonal(geom: BaseGeometry | None) -> BaseGeometry | None:
    """Make a geometry valid and keep only its polygonal part."""
    if geom is None or geom.is_empty:
        return None
    if not geom.is_valid:
        geom = make_valid(geom)
    polys = list(iter_polygons(geom))
    if not polys:
        return None
    return polys[0] if len(polys) == 1 else MultiPolygon(polys)


def polygons_gdf(geoms, crs: str = WGS84) -> gpd.GeoDataFrame:
    """GeoDataFrame of valid Polygons from a list of geometries (multi-parts are exploded)."""
    out = []
    for g in geoms:
        out.extend(iter_polygons(clean_polygonal(g)))
    return gpd.GeoDataFrame(geometry=out, crs=crs)


def dissolve_zones(gdf: gpd.GeoDataFrame, min_area_m2: float, area_mode: str) -> BaseGeometry | None:
    """Equivalent of createZoneGlobal: union, explode into polygons, area filter.

    area_mode="mercator" reproduces the R code (area measured in EPSG:3857, i.e. inflated by
    ~1/cos²(lat)); area_mode="true" measures the real area (UTM).
    """
    if gdf is None or gdf.empty:
        return None
    merged = unary_union([g if g.is_valid else make_valid(g) for g in gdf.geometry])
    parts = gpd.GeoDataFrame(geometry=list(iter_polygons(merged)), crs=gdf.crs)
    if parts.empty:
        return None
    area_crs = WEB_MERCATOR if area_mode == "mercator" else local_metric_crs(parts)
    kept = parts[parts.to_crs(area_crs).area.values >= min_area_m2]
    return unary_union(list(kept.geometry)) if not kept.empty else None


def areas_m2(gdf: gpd.GeoDataFrame) -> np.ndarray:
    """Real areas in m² (local UTM projection)."""
    if gdf.empty:
        return np.array([], dtype=float)
    return gdf.to_crs(local_metric_crs(gdf)).area.to_numpy()


def buffer_m(gdf: gpd.GeoDataFrame, distance_m: float) -> gpd.GeoDataFrame:
    """Buffer in metres of a WGS84 GeoDataFrame."""
    if gdf.empty:
        return gdf
    metric = local_metric_crs(gdf)
    return gpd.GeoDataFrame(geometry=gdf.to_crs(metric).buffer(distance_m), crs=metric).to_crs(gdf.crs)


def project_lonlat(lon, lat, lat0: float) -> np.ndarray:
    """Local equirectangular projection (metres), for fast nearest-neighbour searches."""
    k = math.pi / 180 * EARTH_RADIUS_M
    return np.column_stack([np.asarray(lon, float) * k * math.cos(math.radians(lat0)), np.asarray(lat, float) * k])
