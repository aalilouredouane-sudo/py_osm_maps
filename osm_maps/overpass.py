"""Robust OSM access (Overpass / Nominatim): several endpoints, retries with backoff, disk cache.

Equivalent of safe_osmdata_sf / robust_overpass_query in R. osmnx builds the geometries
(ways -> polygons, relations -> multipolygons), but its HTTP request function is replaced:
on HTTP 429/502/504, osmnx waits 55 s and retries the same server forever, which blocks
everything when an endpoint is saturated.
"""

from __future__ import annotations

import logging
import time
from pathlib import Path

import geopandas as gpd
import osmnx as ox
import requests
from osmnx import _http
from osmnx import _overpass as ox_overpass
from osmnx._errors import InsufficientResponseError
from shapely.geometry.base import BaseGeometry

from .config import (
    OVERPASS_BACKOFF_S,
    OVERPASS_ENDPOINTS,
    OVERPASS_MAX_BACKOFF_S,
    OVERPASS_ROUNDS,
    OVERPASS_TIMEOUT_S,
    WGS84,
)
from .geometry import clean_polygonal

log = logging.getLogger(__name__)


def configure(cache_dir: Path) -> None:
    """Set up osmnx (disk cache of the responses, timeout) and install the robust request."""
    ox.settings.use_cache = True
    ox.settings.cache_folder = str(cache_dir)
    ox.settings.requests_timeout = OVERPASS_TIMEOUT_S
    ox.settings.log_console = False
    ox_overpass._overpass_request = _robust_overpass_request


def _robust_overpass_request(data) -> dict:
    """Replacement of osmnx._overpass._overpass_request: loops over the endpoints, in several
    rounds with a bounded exponential backoff; an endpoint answering 400/403/406 is dropped."""
    # cache key independent of the endpoint that answered
    cache_key = str(requests.Request("GET", "https://overpass.cache/interpreter", params=data).prepare().url)
    cached = _http._retrieve_from_cache(cache_key)
    if isinstance(cached, dict):
        return cached
    failures: list[str] = []
    dropped: set[str] = set()
    for rnd in range(OVERPASS_ROUNDS):
        for endpoint in OVERPASS_ENDPOINTS:
            if endpoint in dropped:
                continue
            t0 = time.time()
            try:
                resp = requests.post(endpoint + "/interpreter", data=data, timeout=ox.settings.requests_timeout,
                                     headers=_http._get_http_headers())
            except requests.RequestException as exc:
                failures.append(f"round {rnd + 1} {endpoint}: {type(exc).__name__}")
                continue
            if resp.status_code in (400, 403, 406):
                dropped.add(endpoint)
                failures.append(f"round {rnd + 1} {endpoint}: HTTP {resp.status_code} (endpoint dropped)")
                continue
            if resp.status_code != 200:
                failures.append(f"round {rnd + 1} {endpoint}: HTTP {resp.status_code}")
                continue
            try:
                js = resp.json()
            except ValueError:
                failures.append(f"round {rnd + 1} {endpoint}: non-JSON answer (server error)")
                continue
            remark = str(js.get("remark", ""))
            if "runtime error" in remark or "timed out" in remark:
                failures.append(f"round {rnd + 1} {endpoint}: {remark[:120]}")
                continue
            log.debug("Overpass OK via %s in %.1fs", endpoint, time.time() - t0)
            _http._save_to_cache(cache_key, js, True)
            return js
        wait = min(OVERPASS_MAX_BACKOFF_S, OVERPASS_BACKOFF_S * 2**rnd)
        log.warning("Overpass: all endpoints failed (round %d/%d), retrying in %.0fs. Last error: %s",
                    rnd + 1, OVERPASS_ROUNDS, wait, failures[-1] if failures else "-")
        time.sleep(wait)
    raise RuntimeError("All Overpass endpoints failed:\n" + "\n".join(failures))


def features_in_bbox(bbox: tuple[float, float, float, float], tags: dict) -> gpd.GeoDataFrame:
    """OSM features matching `tags` (logical OR) in the bbox (xmin, ymin, xmax, ymax).

    Returns a (possibly empty) GeoDataFrame indexed by (element, id).
    """
    try:
        gdf = ox.features_from_bbox(bbox, tags)
    except InsufficientResponseError:
        return gpd.GeoDataFrame(geometry=[], crs=WGS84)
    return gdf.to_crs(WGS84) if gdf.crs else gdf.set_crs(WGS84)


def relation_geometry(osm_id: int, attempts: int = 3) -> BaseGeometry:
    """(Multi)Polygon of an OSM relation (city boundary, park...) through Nominatim."""
    for attempt in range(1, attempts + 1):
        try:
            gdf = ox.geocode_to_gdf(f"R{int(osm_id)}", by_osmid=True)
            break
        except InsufficientResponseError:
            raise
        except Exception as exc:  # noqa: BLE001 - heterogeneous network errors
            if attempt == attempts:
                raise
            log.warning("Nominatim R%s attempt %d failed: %s", osm_id, attempt, exc)
            time.sleep(OVERPASS_BACKOFF_S * 2 ** (attempt - 1))
    geom = clean_polygonal(gdf.to_crs(WGS84).geometry.iloc[0])
    if geom is None:
        raise ValueError(f"OSM relation {osm_id} has no polygonal geometry")
    return geom


def split_by_type(gdf: gpd.GeoDataFrame) -> dict[str, gpd.GeoDataFrame]:
    """Split as osmdata does: points (nodes), polygons (closed ways), multipolygons (relations).

    Lines are ignored (as in the R code for the weighted features).
    """
    empty = gpd.GeoDataFrame(geometry=[], crs=WGS84)
    if gdf.empty:
        return {"points": empty, "polygons": empty, "multipolygons": empty}
    gtype = gdf.geometry.geom_type
    element = gdf.index.get_level_values(0) if gdf.index.nlevels > 1 else gdf.get("element")
    is_rel = element == "relation"
    is_area = gtype.isin(["Polygon", "MultiPolygon"])
    return {"points": gdf[gtype == "Point"], "polygons": gdf[is_area & ~is_rel], "multipolygons": gdf[is_area & is_rel]}
