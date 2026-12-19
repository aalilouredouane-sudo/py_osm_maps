"""(Optional) 3D map with pydeck: one column per grid point, height and colour from its weight."""

from __future__ import annotations

from pathlib import Path

import numpy as np

from .config import SEQ_BLUE_RGB, TOTAL_COL


def weighted_map_3d_html(wm, path: Path, step_m: float, column: str = TOTAL_COL) -> None:
    import pydeck as pdk  # optional dependency, imported only when the 3D map is requested

    df = wm.grid[wm.grid[column] > 0][["lon", "lat", column, "WEIGHT"]].copy()
    if df.empty:
        raise ValueError(f"{wm.city_name}: no weight > 0 in {column}, nothing to draw in 3D")
    vals = df[column].to_numpy()
    # colour by rank (weights are very skewed), height by square root (small values stay visible)
    ranks = vals.argsort().argsort() / max(len(vals) - 1, 1)
    n = len(SEQ_BLUE_RGB)
    df["color"] = [list(SEQ_BLUE_RGB[min(int(r * n), n - 1)]) + [220] for r in ranks]
    df["height"] = np.sqrt(vals / vals.max())
    df["label"] = df[column].map(lambda v: f"{v:.4g}")

    layer = pdk.Layer("ColumnLayer", data=df, get_position=["lon", "lat"], get_elevation="height",
                      elevation_scale=3000, radius=step_m * 0.45, disk_resolution=4, angle=45,
                      get_fill_color="color", pickable=True, extruded=True)
    view = pdk.ViewState(latitude=float(df["lat"].mean()), longitude=float(df["lon"].mean()), zoom=11.5,
                         pitch=50, bearing=-15)
    deck = pdk.Deck(layers=[layer], initial_view_state=view, map_style=pdk.map_styles.CARTO_LIGHT,
                    tooltip={"html": f"<b>{column}</b>: {{label}}<br>{{WEIGHT}}", "style": {"fontSize": "12px"}})
    deck.to_html(str(path), open_browser=False, notebook_display=False)
