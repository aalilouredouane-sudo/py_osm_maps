# py_osm_maps

Python port of [r_osm_maps](../r_osm_maps). It builds, for a list of cities, from OpenStreetMap:

1. a **base map**: a regular lat/lon grid (200 m step by default) covering the city, without parks, green areas and water bodies;
2. a **weighted map**: for each feature code of [inputs/features.csv](inputs/features.csv) (ABO, AIR, BUS, EDU, FWS, GOV, MED, MAR, MIL, POL, PCP, REL, TEL, TRA, UTI), the OSM objects of that code are downloaded and their weight is allocated to the nearest grid point, in proportion to their area.

Outputs keep the R format (`"", lon, lat, WEIGHT, PROFILE`), so they can replace the R outputs downstream. Visualisations (static PNG, interactive maps, diagnostics, R/Python parity) are produced alongside.

---

## Folder structure

```
py_osm_maps/
├── main.py                  # entry point: run parameters and pipeline launch
├── app.py                   # optional Streamlit app to explore the weighted maps
├── requirements.txt         # dependencies (pydeck and streamlit are optional)
├── README.md
├── inputs/
│   ├── cities.csv           # city -> OSM relation id of its boundary (Referentiel_villes_osm.csv in R)
│   ├── features.csv         # Key;Value;Info;Code;Weight (FeatureTerror.csv in R)
│   └── r_true_maps/         # grids produced by the R code, used for the parity check
├── tests/
│   └── test_osm_maps.py     # unit and offline end-to-end tests (unittest)
└── osm_maps/                # computation package
    ├── __init__.py          # classes and functions exposed by the package
    ├── config.py            # constants: OSM tags, Overpass endpoints, defaults, colours, basemaps
    ├── pipeline.py          # OsmMapsPipeline: orchestration per city
    ├── overpass.py          # robust Overpass / Nominatim access (endpoint rotation, backoff, cache)
    ├── geometry.py          # grid, haversine distance, rounding, zone dissolve, areas, buffers
    ├── city_fixes.py        # city-specific boundary fixes (clearsea() in R)
    ├── base_map.py          # base map (get_OSM_map in R), CSV / GeoPackage I/O
    ├── weighted_map.py      # weighted map (allocate_weights in R)
    ├── viz.py               # PNG, interactive maps, diagnostics, parity
    ├── viz3d.py             # optional 3D map (pydeck)
    └── report.py            # optional multi-city HTML report
```

Outputs are written outside the repository, in `../o_osm_maps/` (one sub-folder per city), with the Overpass cache in `../o_osm_maps/_cache/`.

### Input files

- **`inputs/cities.csv`**: same layout as `Referentiel_villes_osm.csv` in R (`Country, Nom_FR, Name, RELATION_ID, ID, NODE_ID, Continent, squared`). A city is referred to by `Name` or `Nom_FR`; **`ID` is the OSM relation id of its boundary** (e.g. Paris 7444, Manhattan 8398124, Madrid 5326784). To add a city, look up its relation on openstreetmap.org and add a row.
- **`inputs/features.csv`**: `Key;Value;Info;Code;Weight`, `;`-separated, same file as `FeatureTerror.csv`. All rows of a code are queried together (logical OR). The `Weight` of the first row of a code is used.
- **`inputs/r_true_maps/<City>.csv`**: grids written by the R code. When `r_grids_dir` is set and a file exists for a city, a parity map is produced.

### Input checks

The run stops with an explicit error when: `cities` is empty; a city is not in `cities.csv`; `area_mode` is not `"mercator"` or `"true"`; `step_m <= 0`; `cities_file`, `features_file` or `r_grids_dir` does not exist; `features.csv` misses a column; a code of `feature_codes` is not in `features.csv`; `build_base=False` and no base map exists for a city; all Overpass endpoints fail after every retry round.

---

## User guide

1. **Install the dependencies**: `pip install -r requirements.txt`. `main.py` also installs missing packages at startup (and `pydeck` if `VIZ_3D = True`).
2. **Set the parameters** in [main.py](main.py):

   | Parameter | Purpose |
   |---|---|
   | `cities` | Cities to build, as in `Name` or `Nom_FR` of `cities.csv`, e.g. `["Paris", "Manhattan"]`. |
   | `cities_file` | City reference file. |
   | `features_file` | Feature table (`Key;Value;Info;Code;Weight`). |
   | `output_dir` | Output folder, one sub-folder per city. `../o_osm_maps` in `main.py`. |
   | `cache_dir` | Overpass answer cache. A second run on the same cities does not query Overpass (Paris + Manhattan: ~15 s instead of ~30 min). Delete it to get fresh OSM data. |
   | `build_base` | `True`: build the grid. `False`: reuse the grid already in `output_dir`. |
   | `build_weighted` | `True`: build the weighted map on top of the grid. |
   | `step_m` | Grid step in metres (`sto_dist` in R), 200 by default. |
   | `min_zone_area_m2` | Parks and water bodies smaller than this stay in the grid, 40,000 by default. |
   | `area_mode` | How that area is measured: `"mercator"` (default) = as R, in EPSG:3857, i.e. inflated by 1/cos²(latitude) (×2.3 in Paris); `"true"` = real area. |
   | `pcp_area_min_m2` | PCP: retail area above which a 3×3 window is a commercial centre (`area_min` in R), 3,500 by default. |
   | `feature_codes` | Subset of codes, e.g. `["EDU", "POL"]`. `None` = all codes. |
   | `input_grids` | Grid to weight instead of the base map, per city, e.g. `{"Palma": root / "inputs/r_true_maps/Palma.csv"}` (weight an R grid). |
   | `visualise` | PNG, interactive maps and diagnostics. |
   | `viz_3d` | Optional 3D map (pydeck). Set with `VIZ_3D` at the top of `main.py`. |
   | `report` | Optional multi-city HTML report. |
   | `r_grids_dir` | Folder of R grids for the parity map; `None` = off. |

3. **Run**: `python main.py`. Progress is logged per city and per feature code (OSM objects found, dropped, kept, grid points hit, time).
4. **Collect the outputs** in `output_dir/<City>/`:

   | File | Content |
   |---|---|
   | `<City>.csv` | Grid in R format: `"", lon, lat, WEIGHT=1, PROFILE=Neutral`. |
   | `<City>_base.gpkg` | GeoPackage, layers `city`, `parks`, `water`, `grid`, `meta` (replaces the R `.rds`). Opens in QGIS. |
   | `<City>_base.png` | Static map: city, parks, water, grid, scale bar, north arrow. |
   | `<City>_base.html` | Interactive base map (OpenStreetMap or light grey basemap). |
   | `<City>_weighted.csv` | Grid in R format; `WEIGHT` reads e.g. `1_EDU_0.012_REL_0.0031`. |
   | `<City>_weighted_wide.csv` | One numeric column per code (`W_EDU`…) and `W_TOTAL`: easier to analyse. |
   | `<City>_feature_summary.csv` | Per code: OSM objects, dropped (too far), polygons and points kept, grid points hit, time. |
   | `<City>_weighted.html` | Grid cells coloured by total weight (quantile scale), one layer per code, heatmap, kept OSM objects, tooltip with the weight of each code. |
   | `<City>_diagnostics.html` | Kept vs dropped objects per code, PCP commercial centres vs other retail, summary table. |
   | `<City>_parity.html` | Grid points only in Python / only in R, with the Jaccard index (if an R grid exists). |
   | `<City>_weighted_3d.html` | Optional 3D columns (`viz_3d=True`). |
   | `report.html` (in `output_dir`) | Optional multi-city report (`report=True`). |

5. **Optional Streamlit app**: `pip install streamlit streamlit-folium`, then `streamlit run app.py`. Pick a city, switch codes on/off and change their weights; the map and the top grid points update.
6. **Check the results**:
   - parity with R on Palma: 3,453 common grid points out of 3,464 (Python) / 3,458 (R), Jaccard 0.995; the differences come from OSM edits since the R run;
   - open `_diagnostics.html`: a high share of dropped objects is expected (the query covers the whole bbox, e.g. New Jersey and Brooklyn for Manhattan);
   - large rivers mapped as `natural=water` appear in the park layer (as in R, `natural=water` is in the park list): they are excluded from the grid anyway.
7. **Run the tests**: from `py_osm_maps/`, `python -m unittest discover tests -v`. They are offline (Overpass is replaced by a synthetic city) and check:
   - rounding, haversine distance, cell-centred grid, grid step against the R Palma grid, zone filter, Mercator vs true area;
   - the R CSV format (read and write);
   - weights: allocation proportional to area and summing to `Weight`, points inside polygons dropped, overlaps merged, commercial centre window, R-style rounding of the `WEIGHT` string;
   - end to end: park and river excluded from the grid, grid inside the city, distant feature dropped, all files and maps written, OpenStreetMap basemap used.

---

## Code description

### `main.py`
Checks that the dependencies are installed and installs missing ones, sets the logging, then builds an `OsmMapsPipeline` with the run parameters and calls `.run()`.

### `osm_maps/config.py`
All constants: default parameters (`STEP_M`, `MIN_ZONE_AREA_M2`, `AREA_MODE`, `PCP_AREA_MIN_M2`, `BBOX_DIGITS`); tags of the zones excluded from the grid (`PARK_TAGS`, `LAKE_TAGS`, `WATERWAY_TAGS`, `RIVER_AREA_TAGS`, the same lists as `extractZone()` in R), river / canal buffers (50 m / 20 m) and the 10 % fallback rule; Overpass endpoints, rounds and backoff; input / output layouts; colours; basemaps (OpenStreetMap and Esri light grey, no API key; CARTO tiles now require a key and are not used).

### `osm_maps/pipeline.py` — `OsmMapsPipeline`
Checks the parameters at construction, reads `cities.csv`, then for each city: builds and saves the base map (or reloads it if `build_base=False`), draws it, writes the parity map if an R grid exists, builds and saves the weighted map with its maps, then the optional 3D map and report.

### `osm_maps/overpass.py`
- `configure` sets the osmnx disk cache and replaces osmnx's HTTP request function by `_robust_overpass_request`: osmnx retries the same server forever (55 s pause) on HTTP 429/502/504. The replacement loops over `OVERPASS_ENDPOINTS` in up to 6 rounds with a bounded exponential backoff, drops an endpoint answering 400/403/406, treats Overpass "runtime error" answers as failures, and caches answers with a key independent of the endpoint.
- `features_in_bbox(bbox, tags)`: OSM objects matching any of the tags in the bbox (osmnx builds the polygons from ways and relations).
- `relation_geometry(osm_id)`: boundary of a relation through Nominatim.
- `split_by_type`: points (nodes), polygons (ways), multipolygons (relations), as `osm_points` / `osm_polygons` / `osm_multipolygons` in osmdata. Lines are ignored.

### `osm_maps/geometry.py`
`signif_floor` / `signif_ceiling` and `rounded_bbox` (bbox rounded outwards to 4 significant digits), `earth_dist` (haversine, same radius as R), `regular_grid` (cell centres; number of columns = ceil(width along the southern edge / step), rows = ceil(height along the eastern edge / step), as `raster()` in R), `dissolve_zones` (union, explode, area filter: `createZoneGlobal`), `areas_m2` and `buffer_m` (local UTM), `project_lonlat` (local metric projection for nearest-neighbour searches).

### `osm_maps/city_fixes.py`
Registry of boundary fixes, applied after the bbox is computed (as `clearsea()` in R): Brooklyn, Queens, The Bronx, Liverpool, London, Shanghai, Belfast, Beijing, Los Angeles. San Francisco and Miami (hard-coded coastline) are not ported and log a warning; the San Jose fix of R used the Liverpool relation (bug) and is not ported. Add a city with `@register("City")`.

### `osm_maps/base_map.py`
- `build_base_map`: boundary → rounded bbox → city fix → parks (Overpass, clipped to the city) → water (lakes, rivers buffered 50 m, canals 20 m; if the buffers cover more than 10 % of the city, mapped `water=river` areas are used instead) → `dissolve_zones` → grid points kept if inside the city and outside water and parks → sorted by lon, lat, with `WEIGHT=1`, `PROFILE=Neutral`.
- `write_grid_csv` / `read_grid_csv`: R `write.csv` format (quoted strings and row numbers, unquoted numbers). `save_base_map` / `load_base_map`: CSV + GeoPackage.

### `osm_maps/weighted_map.py`
For each code: Overpass query on its tags → `remove_distant_features` (nearest grid point further than √2 × step) → `merge_polygons` (relations exploded; union with ways when both exist, as `get_polygon_multipolygon`) → `points_outside_polygons` (points within 1 m of a polygon dropped) → average polygon area (1 if none) → for PCP, `commercial_centers`: retail areas summed per cell of the full grid, then over every 2×2-cell (3×3-point) window; objects in a window above `pcp_area_min_m2` are kept (vectorised replacement of the parallel R loop) → `allocate_feature_weights`: each polygon gives its nearest grid point `area / total area × Weight`, each point `average area / total area × Weight`, so the weights of a code sum to its `Weight` over the city. The `WEIGHT` string gets `_<code>_<value>`, rounded as `format(x, digits=2)` in R. `WeightedMap.summary()` gives the per-code table.

Deliberate differences with R: nearest-neighbour search in metres instead of raw degrees; relations are also filtered by distance.

### `osm_maps/viz.py`
`plot_base_map_png` (framed on the parts of the city that hold the grid, so a remote island does not squash the map), `base_map_html`, `weighted_map_html`, `diagnostics_html`, `compare_grids` / `parity_html` (points matched within 1 m). Interactive maps use folium (Leaflet) with an OpenStreetMap basemap, as `leaflet::addTiles()` in R, and a light grey alternative.

### `osm_maps/viz3d.py`, `osm_maps/report.py`, `app.py`
Optional: pydeck 3D columns (colour by rank, height by square root of the weight); multi-city HTML report (overview table and bars, grid points hit per code, top 20 grid points per city); Streamlit app.
