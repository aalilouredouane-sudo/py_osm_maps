"""Orchestration: base maps, weighted maps and visualisations for a list of cities."""

from __future__ import annotations

import logging
from pathlib import Path

import pandas as pd

from . import overpass, viz
from .base_map import BaseMap, build_base_map, load_base_map, read_grid_csv, save_base_map
from .config import (
    AREA_MODE,
    AREA_MODES,
    CITY_NAME_COLS,
    CITY_RELATION_COL,
    MIN_ZONE_AREA_M2,
    PCP_AREA_MIN_M2,
    STEP_M,
)
from .weighted_map import build_weighted_map, load_feature_table, save_weighted_map

log = logging.getLogger(__name__)


class OsmMapsPipeline:
    """Builds, for each city, the base map (grid) and/or the weighted map, and their visualisations.

    Outputs are written to `output_dir/<city>/`. Overpass answers are cached in `cache_dir`, so a
    second run on the same cities does not query Overpass again.
    """

    def __init__(self, cities: list[str], cities_file: Path, features_file: Path, output_dir: Path,
                 cache_dir: Path, build_base: bool = True, build_weighted: bool = True,
                 step_m: float = STEP_M, min_zone_area_m2: float = MIN_ZONE_AREA_M2, area_mode: str = AREA_MODE,
                 pcp_area_min_m2: float = PCP_AREA_MIN_M2, feature_codes: list[str] | None = None,
                 input_grids: dict[str, Path] | None = None, visualise: bool = True, viz_3d: bool = False,
                 report: bool = False, r_grids_dir: Path | None = None):
        self.cities = cities
        self.cities_file = Path(cities_file)
        self.features_file = Path(features_file)
        self.output_dir = Path(output_dir)
        self.cache_dir = Path(cache_dir)
        self.build_base = build_base
        self.build_weighted = build_weighted
        self.step_m = step_m
        self.min_zone_area_m2 = min_zone_area_m2
        self.area_mode = area_mode
        self.pcp_area_min_m2 = pcp_area_min_m2
        self.feature_codes = feature_codes
        self.input_grids = {k: Path(v) for k, v in (input_grids or {}).items()}
        self.visualise = visualise
        self.viz_3d = viz_3d
        self.report = report
        self.r_grids_dir = Path(r_grids_dir) if r_grids_dir else None
        self._check_parameters()
        self.city_table = pd.read_csv(self.cities_file)

    def _check_parameters(self) -> None:
        if not self.cities:
            raise ValueError("`cities` is empty")
        if self.area_mode not in AREA_MODES:
            raise ValueError(f"area_mode must be one of {AREA_MODES}, got {self.area_mode!r}")
        if self.step_m <= 0:
            raise ValueError("step_m must be > 0")
        for f in (self.cities_file, self.features_file):
            if not f.exists():
                raise FileNotFoundError(f)
        if self.r_grids_dir and not self.r_grids_dir.is_dir():
            raise FileNotFoundError(self.r_grids_dir)

    # ------------------------------------------------------------------ cities

    def _lookup(self, name: str) -> pd.Series:
        t = self.city_table
        mask = False
        for col in CITY_NAME_COLS:
            mask = mask | (t[col].astype(str).str.lower() == name.lower())
        if not mask.any():
            raise ValueError(f"Unknown city {name!r}: add it to {self.cities_file} "
                             f"(column {CITY_RELATION_COL} = OSM relation id of the boundary)")
        return t[mask].iloc[0]

    # ------------------------------------------------------------------ steps

    def run_base(self, city: str, relation_id: int) -> BaseMap:
        out = self.output_dir / city
        bm = build_base_map(city, relation_id, self.step_m, self.min_zone_area_m2, self.area_mode)
        save_base_map(bm, out)
        if self.visualise:
            viz.plot_base_map_png(bm, out / f"{city}_base.png")
            viz.base_map_html(bm, out / f"{city}_base.html")
        if self.r_grids_dir and (self.r_grids_dir / f"{city}.csv").exists():
            stats = viz.parity_html(bm, read_grid_csv(self.r_grids_dir / f"{city}.csv"), out / f"{city}_parity.html")
            log.info("[%s] parity with the R grid: %s", city, stats)
        log.info("[%s] base map written to %s", city, out)
        return bm

    def run_weighted(self, city: str, bm: BaseMap) -> None:
        out = self.output_dir / city
        grid = read_grid_csv(self.input_grids[city]) if city in self.input_grids else bm.grid
        wm = build_weighted_map(city, grid, bm.bbox, load_feature_table(self.features_file), bm.step_m,
                                self.pcp_area_min_m2, self.feature_codes)
        save_weighted_map(wm, out)
        if self.visualise:
            viz.weighted_map_html(wm, bm, out / f"{city}_weighted.html")
            viz.diagnostics_html(wm, bm, out / f"{city}_diagnostics.html")
        if self.viz_3d:
            from .viz3d import weighted_map_3d_html
            weighted_map_3d_html(wm, out / f"{city}_weighted_3d.html", bm.step_m)
        log.info("[%s] weighted map written to %s", city, out)

    def run(self) -> None:
        overpass.configure(self.cache_dir)
        done = []
        for name in self.cities:
            row = self._lookup(name)
            city = str(row[CITY_NAME_COLS[0]])
            if self.build_base:
                bm = self.run_base(city, int(row[CITY_RELATION_COL]))
            else:
                bm = load_base_map(city, self.output_dir / city)
            if self.build_weighted:
                self.run_weighted(city, bm)
            done.append(city)
        if self.report:
            from .report import build_report
            build_report(done, self.output_dir, self.output_dir / "report.html")
            log.info("Multi-city report written to %s", self.output_dir / "report.html")
