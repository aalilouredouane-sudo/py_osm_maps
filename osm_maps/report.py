"""(Optional) Multi-city HTML report, built from the outputs already written in output_dir/<city>/."""

from __future__ import annotations

import html
from pathlib import Path

import pandas as pd

from .base_map import load_base_map
from .config import SERIES_1, TOTAL_COL, WEIGHT_PREFIX
from .geometry import areas_m2, polygons_gdf

PAGE_CSS = """
body{font-family:-apple-system,Segoe UI,Roboto,sans-serif;margin:24px;color:#191919;background:#fff}
h1{font-size:20px} h2{font-size:16px;margin-top:28px} h3{font-size:14px;margin:18px 0 4px}
table{border-collapse:collapse;font-size:12px;margin:8px 0 16px}
th,td{padding:4px 10px;border-bottom:1px solid #eee;text-align:right}
th:first-child,td:first-child{text-align:left} th{color:#666;font-weight:600}
.muted{color:#666;font-size:12px}
"""


def _km2(geom) -> float:
    return round(areas_m2(polygons_gdf([geom])).sum() / 1e6, 1) if geom is not None else 0.0


def _city_row(city: str, out_root: Path) -> tuple[dict, pd.DataFrame | None]:
    bm = load_base_map(city, out_root / city)
    row = {"city": city, "grid points": len(bm.grid), "city area (km²)": _km2(bm.city),
           "parks (km²)": _km2(bm.parks), "water (km²)": _km2(bm.water)}
    wide_path = out_root / city / f"{city}_weighted_wide.csv"
    wide = pd.read_csv(wide_path) if wide_path.exists() else None
    if wide is not None:
        row["points with weight > 0"] = int((wide[TOTAL_COL] > 0).sum())
        row["share of points hit"] = f"{(wide[TOTAL_COL] > 0).mean():.0%}"
    return row, wide


def _bars(values: pd.Series, title: str) -> str:
    """Horizontal SVG bars (one series: no legend, value at the end of each bar, tooltip on hover)."""
    values = values.sort_values(ascending=False)
    vmax = float(values.max()) or 1.0
    h, label_w, bar_w = 22, 140, 420
    rows = []
    for i, (name, v) in enumerate(values.items()):
        w, y, txt = max(2.0, bar_w * float(v) / vmax), i * h, f"{v:,.0f}"
        rows.append(
            f'<g><title>{html.escape(str(name))}: {txt}</title>'
            f'<text x="{label_w - 8}" y="{y + 15}" text-anchor="end" font-size="12" fill="#191919">{html.escape(str(name))}</text>'
            f'<rect x="{label_w}" y="{y + 4}" width="{w:.1f}" height="14" rx="4" fill="{SERIES_1}"/>'
            f'<text x="{label_w + w + 6:.1f}" y="{y + 15}" font-size="11" fill="#666">{txt}</text></g>')
    return (f"<h3>{html.escape(title)}</h3><svg width=\"{label_w + bar_w + 90}\" height=\"{h * len(values) + 4}\" "
            f"role=\"img\" aria-label=\"{html.escape(title)}\">{''.join(rows)}</svg>")


def build_report(cities: list[str], out_root: Path, path: Path) -> None:
    rows, wides = [], {}
    for c in cities:
        row, wide = _city_row(c, out_root)
        rows.append(row)
        if wide is not None:
            wides[c] = wide
    summary = pd.DataFrame(rows)

    parts = ["<h2>Overview</h2>", summary.to_html(index=False, border=0),
             _bars(summary.set_index("city")["grid points"], "Number of grid points")]
    if "points with weight > 0" in summary:
        parts.append(_bars(summary.set_index("city")["points with weight > 0"].dropna(), "Grid points with a weight > 0"))

    if wides:
        parts.append("<h2>Grid points hit per feature</h2>"
                     "<p class='muted'>Number of grid points receiving a weight > 0, per feature code.</p>")
        per_feat = pd.DataFrame({c: (w.filter(like=WEIGHT_PREFIX).drop(columns=TOTAL_COL) > 0).sum()
                                 for c, w in wides.items()})
        per_feat.index = [i[len(WEIGHT_PREFIX):] for i in per_feat.index]
        parts.append(per_feat.fillna(0).astype(int).to_html(border=0))
        for c, w in wides.items():
            top = w.nlargest(20, TOTAL_COL)[["lon", "lat", TOTAL_COL]].round(5)
            top.insert(0, "rank", range(1, len(top) + 1))
            parts += [f"<h2>{html.escape(c)}: 20 grid points with the highest weight</h2>", top.to_html(index=False, border=0)]

    path.write_text(f"<!DOCTYPE html><html lang='en'><head><meta charset='utf-8'><title>Multi-city report</title>"
                    f"<style>{PAGE_CSS}</style></head><body><h1>Multi-city report</h1>{''.join(parts)}</body></html>",
                    encoding="utf-8")
