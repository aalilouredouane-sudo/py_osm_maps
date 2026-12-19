"""Default visualisations.

(1) static PNG of the base map (city / parks / water / grid);
(2) interactive folium maps (base map, weighted map with one layer per feature, heatmap, tooltips);
(4) diagnostics (dropped features, PCP commercial centres) and R vs Python parity.

Optional visualisations: viz3d.py (3D map), report.py (multi-city report), app.py (Streamlit).
"""

from __future__ import annotations

import html
import math
from pathlib import Path

import branca.colormap as cm
import folium
import geopandas as gpd
import matplotlib
import numpy as np
import pandas as pd
import shapely
from folium.plugins import HeatMap
from scipy.spatial import cKDTree
from shapely.geometry import mapping
from shapely.geometry.base import BaseGeometry

from .config import (
    BASEMAPS,
    CITY_EDGE,
    CITY_FILL,
    GRID,
    PARK,
    SEQ_BLUE,
    SERIES_1,
    SERIES_2,
    TOTAL_COL,
    WATER,
    WEIGHT_PREFIX,
    WGS84,
)
from .geometry import earth_dist, iter_polygons, project_lonlat

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402  (backend must be set first)

MAX_OBJECTS = 3000  # max OSM objects drawn per layer (keeps the HTML files light)


# --------------------------------------------------------------------------- folium helpers


def new_map(geom: BaseGeometry) -> folium.Map:
    """Folium map fitted on `geom`, with an OpenStreetMap basemap (as leaflet::addTiles in R)
    and a light grey alternative in the layer control."""
    m = folium.Map(tiles=None, prefer_canvas=True, control_scale=True)
    for i, (name, url, attr) in enumerate(BASEMAPS):  # first basemap shown, the others selectable
        folium.TileLayer(tiles=url, attr=attr, name=name, overlay=False, control=True, max_zoom=19,
                         show=i == 0).add_to(m)
    xmin, ymin, xmax, ymax = geom.bounds
    m.fit_bounds([[ymin, xmin], [ymax, xmax]])
    return m


def add_geometry(m, geom: BaseGeometry | None, name: str, color: str, fill_opacity: float = 0.5,
                 weight: float = 0.5, show: bool = True) -> None:
    if geom is None or geom.is_empty:
        return
    folium.GeoJson(
        mapping(geom), name=name, show=show,
        style_function=lambda _f, c=color, o=fill_opacity, w=weight: {
            "color": c, "fillColor": c, "weight": w, "fillOpacity": o},
    ).add_to(m)


def add_points(m, df: pd.DataFrame, name: str, color: str, radius: float = 2, show: bool = True) -> None:
    """lon/lat points as a single GeoJSON layer (much lighter than one marker per point)."""
    gj = {"type": "FeatureCollection", "features": [
        {"type": "Feature", "geometry": {"type": "Point", "coordinates": [round(x, 7), round(y, 7)]}, "properties": {}}
        for x, y in zip(df["lon"], df["lat"])]}
    folium.GeoJson(gj, name=name, show=show,
                   marker=folium.CircleMarker(radius=radius, weight=0, fill=True, fill_color=color,
                                              fill_opacity=0.85)).add_to(m)


def grid_steps(grid: pd.DataFrame) -> tuple[float, float]:
    """Grid step in degrees (smallest gap between distinct coordinates)."""
    def step(v):
        d = np.diff(np.unique(np.round(v, 10)))
        return float(np.min(d[d > 1e-9])) if d.size else 0.002
    return step(grid["lon"].to_numpy()), step(grid["lat"].to_numpy())


def cells_geojson(grid: pd.DataFrame, props: list[str], dlon: float, dlat: float) -> dict:
    """One square cell per grid point, carrying the columns `props`."""
    feats = []
    for row in grid[["lon", "lat", *props]].itertuples(index=False):
        x0, x1, y0, y1 = row[0] - dlon / 2, row[0] + dlon / 2, row[1] - dlat / 2, row[1] + dlat / 2
        feats.append({
            "type": "Feature",
            "geometry": {"type": "Polygon", "coordinates": [[[x0, y0], [x1, y0], [x1, y1], [x0, y1], [x0, y0]]]},
            "properties": {k: (round(v, 6) if isinstance(v, float) else v) for k, v in zip(props, row[2:])},
        })
    return {"type": "FeatureCollection", "features": feats}


def quantile_colormap(values: np.ndarray, caption: str) -> cm.StepColormap:
    """Sequential blue scale with quantile breaks of the positive values (weights are very skewed)."""
    pos = values[values > 0]
    if pos.size == 0:
        pos = np.array([0.0, 1.0])
    qs = np.unique(np.quantile(pos, np.linspace(0, 1, len(SEQ_BLUE) + 1)))
    if qs.size < 2:
        qs = np.array([pos.min() * 0.999, pos.max() * 1.001 + 1e-12])
    return cm.StepColormap(SEQ_BLUE[: len(qs) - 1], index=list(qs), vmin=float(qs[0]), vmax=float(qs[-1]),
                           caption=caption)


def _overlay(m, inner: str, css: str) -> None:
    style = ("position:fixed;z-index:9999;background:#fff;color:#191919;border-radius:6px;"
             "box-shadow:0 1px 4px rgba(0,0,0,.3);font:12px -apple-system,Segoe UI,Roboto,sans-serif;")
    m.get_root().html.add_child(folium.Element(f'<div style="{style}{css}">{inner}</div>'))


def scale_legend_html(cmap: cm.StepColormap, title: str) -> str:
    """Step legend (one swatch per class with its value range): readable even when the quantile
    breaks are very close to each other, unlike the default branca colour bar."""
    idx = list(cmap.index)
    rows = "".join(
        f'<div style="display:flex;align-items:center;gap:6px;margin:1px 0">'
        f'<span style="width:14px;height:12px;border-radius:2px;background:{cmap.rgb_hex_str((lo + hi) / 2)};'
        f'display:inline-block"></span>{lo:.3g} to {hi:.3g}</div>'
        for lo, hi in zip(idx[:-1], idx[1:]))
    return f"<b>{html.escape(title)}</b>{rows}"


def add_scale_legend(m, cmap: cm.StepColormap, title: str) -> None:
    _overlay(m, scale_legend_html(cmap, title), "bottom:28px;right:12px;padding:8px 10px;")


def add_legend(m, items: list[tuple[str, str]], title: str = "") -> None:
    rows = "".join(
        f'<div style="display:flex;align-items:center;gap:6px;margin:2px 0">'
        f'<span style="width:12px;height:12px;border-radius:2px;background:{c};display:inline-block"></span>'
        f"{html.escape(label)}</div>" for label, c in items)
    head = f"<b>{html.escape(title)}</b>" if title else ""
    _overlay(m, head + rows, "bottom:28px;left:12px;padding:8px 10px;")


def add_title(m, text: str, sub: str = "") -> None:
    _overlay(m, f"<b style='font-size:14px'>{html.escape(text)}</b><br><span style='color:#666'>{html.escape(sub)}</span>",
             "top:12px;left:56px;padding:6px 12px;")


def add_table_panel(m, title: str, df: pd.DataFrame) -> None:
    """Collapsible table on top of the map (summary of the diagnostics / parity)."""
    table = df.to_html(index=False, border=0, float_format=lambda x: f"{x:.3f}")
    css_table = ("<style>.osm-panel table{border-collapse:collapse}.osm-panel th,.osm-panel td{padding:3px 8px;"
                 "border-bottom:1px solid #eee;text-align:right}.osm-panel th{color:#666}"
                 ".osm-panel td:nth-child(-n+2),.osm-panel th:nth-child(-n+2){text-align:left}</style>")
    inner = (f"{css_table}<details class='osm-panel' open><summary style='cursor:pointer;font-weight:600'>"
             f"{html.escape(title)}</summary><div style='max-height:45vh;overflow:auto;margin-top:6px'>{table}</div></details>")
    _overlay(m, inner, "top:70px;left:56px;padding:8px 10px;max-width:70vw;")


# --------------------------------------------------------------------------- (1) static PNG


def plot_base_map_png(bm, path: Path, dpi: int = 200) -> None:
    """Static map: city in grey, parks in green, water in blue, grid points, scale bar, north arrow."""
    fig, ax = plt.subplots(figsize=(10, 10))
    handles = []
    for geom, fc, ec, label in ((bm.city, CITY_FILL, CITY_EDGE, "City"), (bm.parks, PARK, "none", "Parks / green areas"),
                                (bm.water, WATER, "none", "Water")):
        if geom is not None and not geom.is_empty:
            gpd.GeoSeries([geom], crs=WGS84).plot(ax=ax, facecolor=fc, edgecolor=ec, linewidth=0.6)
            handles.append(plt.Rectangle((0, 0), 1, 1, fc=fc, ec=ec, label=label))
    ax.scatter(bm.grid["lon"], bm.grid["lat"], s=0.6, c=GRID, linewidths=0)
    handles.append(plt.Line2D([], [], marker="o", ls="", color=GRID, ms=3, label=f"Grid ({len(bm.grid):,} points)"))

    # framed on the parts of the city that hold the grid (a remote island would squash the map)
    xmin, ymin, xmax, ymax = _main_extent(bm)
    pad_x, pad_y = (xmax - xmin) * 0.05 + 1e-3, (ymax - ymin) * 0.05 + 1e-3
    xmin, xmax, ymin, ymax = xmin - pad_x, xmax + pad_x, ymin - pad_y, ymax + pad_y
    ax.set_xlim(xmin, xmax)
    ax.set_ylim(ymin, ymax)
    ax.set_aspect(1 / math.cos(math.radians((ymin + ymax) / 2)))
    _scale_bar(ax, xmin, ymin, xmax, ymax)
    ax.annotate("N", xy=(0.95, 0.95), xytext=(0.95, 0.87), xycoords="axes fraction", ha="center",
                fontsize=12, fontweight="bold", arrowprops=dict(arrowstyle="-|>", color="#191919", lw=1.5))
    ax.legend(handles=handles, loc="best", frameon=True, fontsize=9, framealpha=0.9)
    ax.set_title(f"Modelled area: {bm.city_name} (grid step {bm.step_m:g} m)", fontsize=14)
    ax.tick_params(labelsize=8, colors="#666666")
    for s in ax.spines.values():
        s.set_color("#cccccc")
    fig.tight_layout()
    fig.savefig(path, dpi=dpi, bbox_inches="tight")
    plt.close(fig)


def _main_extent(bm):
    """Extent of the parts of the city that hold at least 1 % of the grid points."""
    if not len(bm.grid):
        return bm.city.bounds
    x, y = bm.grid["lon"].to_numpy(), bm.grid["lat"].to_numpy()
    parts = [p for p in iter_polygons(bm.city) if shapely.intersects_xy(p, x, y).sum() >= 0.01 * len(x)]
    if not parts:
        return x.min(), y.min(), x.max(), y.max()
    b = np.array([p.bounds for p in parts])
    return b[:, 0].min(), b[:, 1].min(), b[:, 2].max(), b[:, 3].max()


def _scale_bar(ax, xmin, ymin, xmax, ymax):
    width_m = float(earth_dist(xmin, ymin, xmax, ymin))
    nice = 10 ** math.floor(math.log10(width_m / 4))
    for f in (5, 2, 1):
        if f * nice <= width_m / 4:
            nice *= f
            break
    deg = (xmax - xmin) * nice / width_m
    x0, y0 = xmin + (xmax - xmin) * 0.04, ymin + (ymax - ymin) * 0.04
    ax.plot([x0, x0 + deg], [y0, y0], color="#191919", lw=3, solid_capstyle="butt")
    ax.text(x0 + deg / 2, y0 + (ymax - ymin) * 0.012, f"{nice / 1000:g} km" if nice >= 1000 else f"{nice:g} m",
            ha="center", fontsize=9, color="#191919")


# --------------------------------------------------------------------------- (2) interactive maps


def base_map_html(bm, path: Path) -> None:
    m = new_map(bm.city)
    add_geometry(m, bm.city, "City", CITY_EDGE, fill_opacity=0.08, weight=1.5)
    add_geometry(m, bm.parks, "Parks / green areas", PARK, 0.45)
    add_geometry(m, bm.water, "Water", WATER, 0.55)
    add_points(m, bm.grid, f"Grid ({len(bm.grid)} points)", GRID, radius=2)
    folium.LayerControl(collapsed=False).add_to(m)
    add_title(m, f"{bm.city_name}: base map", f"{len(bm.grid)} grid points, step {bm.step_m:g} m")
    add_legend(m, [("Parks / green areas", PARK), ("Water", WATER), ("Grid points", GRID)])
    m.save(str(path))


def weighted_map_html(wm, bm, path: Path) -> None:
    """Grid cells coloured by total weight, one layer per feature, heatmap, kept OSM objects,
    and a tooltip with the weight of every feature at each grid point."""
    grid = wm.grid.copy()
    w_cols = [c for c in grid.columns if c.startswith(WEIGHT_PREFIX) and c != TOTAL_COL]
    dlon, dlat = grid_steps(grid)
    m = new_map(bm.city)
    add_geometry(m, bm.city, "City", CITY_EDGE, fill_opacity=0.0, weight=1.5)
    grid["detail"] = ["<br>".join(f"{c[len(WEIGHT_PREFIX):]}: {v:.4g}" for c, v in zip(w_cols, vals) if v > 0)
                      or "no feature" for vals in grid[w_cols].to_numpy()]

    cmap = quantile_colormap(grid[TOTAL_COL].to_numpy(), "Total weight")
    folium.GeoJson(
        cells_geojson(grid, [TOTAL_COL, "detail"], dlon, dlat), name="Total weight",
        style_function=lambda f: {
            "fillColor": cmap(f["properties"][TOTAL_COL]) if f["properties"][TOTAL_COL] > 0 else "#ffffff",
            "fillOpacity": 0.75 if f["properties"][TOTAL_COL] > 0 else 0.15, "color": "#ffffff", "weight": 0.3},
        tooltip=folium.GeoJsonTooltip([TOTAL_COL, "detail"], aliases=["Total weight", "Detail"], localize=True),
    ).add_to(m)
    add_scale_legend(m, cmap, "Total weight (quantile classes)")

    hot = grid[grid[TOTAL_COL] > 0]
    if not hot.empty:
        HeatMap(hot[["lat", "lon", TOTAL_COL]].to_numpy().tolist(), name="Heatmap", show=False,
                radius=14, blur=18, min_opacity=0.2).add_to(m)

    for col in w_cols:
        sub = grid[grid[col] > 0]
        if sub.empty:
            continue
        code = col[len(WEIGHT_PREFIX):]
        fmap = quantile_colormap(sub[col].to_numpy(), code)
        folium.GeoJson(
            cells_geojson(sub, [col], dlon, dlat), name=f"{code}: {wm.features[code].info} ({len(sub)} cells)",
            show=False,
            style_function=lambda f, c=col, fm=fmap: {"fillColor": fm(f["properties"][c]), "fillOpacity": 0.8,
                                                      "color": "#ffffff", "weight": 0.3},
            tooltip=folium.GeoJsonTooltip([col], aliases=[f"{code} weight"], localize=True),
        ).add_to(m)

    for code, res in wm.features.items():
        if len(res.polygons) or len(res.points):
            _objects_layer(m, res.polygons, res.points, f"OSM objects {code}", SERIES_1, show=False)

    folium.LayerControl(collapsed=True).add_to(m)
    add_title(m, f"{wm.city_name}: weighted map",
              f"{len(grid)} grid points, {int((grid[TOTAL_COL] > 0).sum())} with a weight > 0")
    m.save(str(path))


def _objects_layer(m, polys, pts, name, color, show):
    fg = folium.FeatureGroup(name=name, show=show)
    if polys is not None and len(polys):
        folium.GeoJson(polys.head(MAX_OBJECTS).simplify(1e-5).__geo_interface__,
                       style_function=lambda _f, c=color: {"color": c, "weight": 1, "fillColor": c,
                                                           "fillOpacity": 0.35}).add_to(fg)
    if pts is not None and len(pts):
        c = shapely.centroid(pts.geometry.iloc[:MAX_OBJECTS].to_numpy())  # planar centroid: fine for display
        add_points(fg, pd.DataFrame({"lon": shapely.get_x(c), "lat": shapely.get_y(c)}), name, color, radius=3)
    fg.add_to(m)


# --------------------------------------------------------------------------- (4) diagnostics and parity


def diagnostics_html(wm, bm, path: Path) -> None:
    """Per feature: kept vs dropped objects; PCP: commercial centres vs other retail.
    The per-feature summary table is shown in a panel on top of the map."""
    m = new_map(bm.city)
    add_geometry(m, bm.city, "City", CITY_EDGE, fill_opacity=0.05, weight=1.5)
    for i, (code, r) in enumerate(wm.features.items()):
        _objects_layer(m, r.polygons, r.points, f"{code} kept", SERIES_1, show=i == 0)
        if len(r.removed):
            is_pt = r.removed.geom_type == "Point"
            _objects_layer(m, r.removed[~is_pt], r.removed[is_pt], f"{code} dropped (> sqrt(2) x step)", SERIES_2,
                           show=i == 0)
        if r.pcp_other_polygons is not None:
            _objects_layer(m, r.polygons, r.points, "PCP commercial centres", SERIES_1, show=False)
            _objects_layer(m, r.pcp_other_polygons, r.pcp_other_points, "PCP other retail", SERIES_2, show=False)
    folium.LayerControl(collapsed=True).add_to(m)
    add_legend(m, [("Kept / commercial centre", SERIES_1), ("Dropped / other retail", SERIES_2)])
    add_title(m, f"{wm.city_name}: diagnostics", "switch the feature layers in the menu (top right)")
    add_table_panel(m, "Summary per feature", wm.summary())
    m.save(str(path))


def compare_grids(py_grid: pd.DataFrame, r_grid: pd.DataFrame, tol_m: float = 1.0) -> dict:
    """Python vs R parity: points matched within `tol_m` metres."""
    lat0 = float(r_grid["lat"].mean())
    tree = cKDTree(project_lonlat(r_grid["lon"], r_grid["lat"], lat0))
    d, idx = tree.query(project_lonlat(py_grid["lon"], py_grid["lat"], lat0), k=1)
    py_match = d <= tol_m
    r_matched = np.zeros(len(r_grid), bool)
    r_matched[idx[py_match]] = True
    n_common = int(py_match.sum())
    return {
        "n_python": len(py_grid), "n_r": len(r_grid), "common": n_common,
        "python_only": int((~py_match).sum()), "r_only": int((~r_matched).sum()),
        "jaccard": n_common / (len(py_grid) + len(r_grid) - n_common) if len(py_grid) + len(r_grid) else 1.0,
        "_py_only": py_grid[~py_match], "_r_only": r_grid[~r_matched],
    }


def parity_html(bm, r_grid: pd.DataFrame, path: Path) -> dict:
    """Map of the grid points that are only in the Python grid or only in the R grid."""
    stats = compare_grids(bm.grid, r_grid)
    m = new_map(bm.city)
    add_geometry(m, bm.city, "City", CITY_EDGE, fill_opacity=0.05, weight=1.5)
    for df, name, color in ((stats["_py_only"], "Python only", SERIES_1), (stats["_r_only"], "R only", SERIES_2)):
        add_points(m, df, f"{name} ({len(df)})", color, radius=4)
    folium.LayerControl(collapsed=False).add_to(m)
    add_legend(m, [("Python only", SERIES_1), ("R only", SERIES_2)], "Grid points not in common")
    public = {k: v for k, v in stats.items() if not k.startswith("_")}
    add_title(m, f"{bm.city_name}: R / Python parity", f"Jaccard index {public['jaccard']:.4f}")
    add_table_panel(m, "Parity", pd.DataFrame([public]))
    m.save(str(path))
    return public
