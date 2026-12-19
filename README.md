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
├── docs/
│   └── images/              # screenshots used in this README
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

   Each output is explained, with a screenshot, in [How to read the outputs](#how-to-read-the-outputs).
5. **Optional Streamlit app**: `pip install streamlit streamlit-folium`, then `streamlit run app.py`. Pick a city, switch codes on/off and change their weights; the map and the top grid points update (see [Streamlit app](#streamlit-app-apppy)).
6. **Check the results**:
   - parity with R on Palma: 3,453 common grid points out of 3,464 (Python) / 3,458 (R), Jaccard 0.995; the differences come from OSM edits since the R run (validation status and known limits: [Limitations](#limitations-and-points-to-keep-in-mind));
   - open `_diagnostics.html`: a high share of dropped objects is expected (the query covers the whole bbox, e.g. New Jersey and Brooklyn for Manhattan);
   - large rivers mapped as `natural=water` appear in the park layer (as in R, `natural=water` is in the park list): they are excluded from the grid anyway.
7. **Run the tests**: from `py_osm_maps/`, `python -m unittest discover tests -v`. They are offline (Overpass is replaced by a synthetic city) and check:
   - rounding, haversine distance, cell-centred grid, grid step against the R Palma grid, zone filter, Mercator vs true area;
   - the R CSV format (read and write);
   - weights: allocation proportional to area and summing to `Weight`, points inside polygons dropped, overlaps merged, commercial centre window, R-style rounding of the `WEIGHT` string;
   - end to end: park and river excluded from the grid, grid inside the city, distant feature dropped, all files and maps written, OpenStreetMap basemap used.

---

## How to read the outputs

The screenshots below come from the Paris, Manhattan and Palma runs. All interactive maps (`.html`) open in any web browser, need an internet connection for the background map, and share the same controls:

- **zoom** with the `+` / `−` buttons (top left) or the mouse wheel; **scale bar** at the bottom left;
- **layer menu** (stacked-sheets icon, top right): pick the background map (*OpenStreetMap* by default, or *Light grey (Esri)*, which makes the coloured cells easier to read) and switch each data layer on or off;
- **title box** (top left): city, number of grid points, grid step;
- **legend** (bottom left or bottom right): what each colour means.

If the background map is blank while the data layers show, the tile requests are being blocked: check the browser's privacy settings (e.g. Brave Shields: click the lion icon in the address bar and turn Shields off for the page) or the company proxy, or open the file in another browser (Edge, Chrome). The data do not depend on the background map.

### Grid: what one point means

Each grid point stands for a square cell of `step_m` × `step_m` (200 m × 200 m by default) centred on it. A point exists only if its centre is inside the city boundary and outside the excluded parks and water. The number of points × 0.04 km² is roughly the "modelled" area of the city.

### Weights: what the numbers mean

For one feature code, every OSM object (school, church, station…) gives its weight to the **nearest grid point**, in proportion to its area: `object area / total area of the code in the city × Weight`. An isolated point (an object mapped as a single node) counts for the average area of the polygons of the code. Hence:

- **the weights of one code sum to its `Weight` over the city** (1 by default). `W_EDU = 0.02` at a point means "2 % of all the school area of the city is attached to this cell";
- `W_TOTAL` is the sum over all codes: with 15 codes of weight 1, the grid sums to about 15 (less if a code found nothing, e.g. TEL);
- weights are **relative within a city**: a cell at 0.05 in Paris and a cell at 0.05 in Palma are not comparable, because each city is normalised on its own;
- a large object (an airport, a university campus) gives all its weight to **one** grid point, the nearest to its centroid: isolated very high values (e.g. 0.8 in Paris, the top of the report) are often one large site.

### `<City>_base.png`: static map of the grid

![Static base map of Paris](docs/images/base_png.jpg)

- **grey**: inside the city boundary; **green**: parks and green areas excluded from the grid; **blue**: water excluded from the grid (lakes, rivers buffered by 50 m, canals by 20 m); **black dots**: grid points;
- check that big parks (here the Bois de Boulogne and the Bois de Vincennes) and rivers (the Seine, the canals) have no grid points, and that the dots cover the built-up area evenly;
- the map is framed on the parts of the city that hold the grid: a remote island of the municipality (e.g. Cabrera for Palma) is left out of the frame, not out of the grid.

### `<City>_base.html`: interactive grid

![Interactive base map of Paris](docs/images/base_html.jpg)

Same layers as the PNG, on top of a real map: zoom in to check a park edge or a river bank street by street. Layers *City*, *Parks / green areas*, *Water* and *Grid* can be switched off in the layer menu.

### `<City>_weighted.html`: weighted map

![Weighted map of Paris](docs/images/weighted_html.jpg)

- **Total weight** layer (shown by default): one square per grid cell, coloured by `W_TOTAL`. The colour classes are **quantiles** of the cells with a weight > 0 (7 classes, each holding about one seventh of the cells), from light blue (lowest) to dark blue (highest); the legend at the bottom right gives the value range of each class. Quantiles are used because weights are very skewed: with a linear scale almost every cell would be light blue. Cells with a weight of 0 are almost transparent.
- **hover a cell**: tooltip with its total weight and the weight of every code at that cell (e.g. `EDU: 0.0021, REL: 0.0008`).
- **layer menu**:
  - *Heatmap*: smooth density of the total weight, to spot hot areas at a glance;
  - *`<code>: <info> (<n> cells)`*: one layer per code, only the cells that code hits, with its own quantile colours. Switch **Total weight** off and one code on to read a single feature (e.g. where the schools are);
  - *OSM objects `<code>`*: the OSM polygons and points kept for that code, to see what is behind a cell.
- with all codes, most cells have some weight (97 % in Paris): the total map shows where weight **concentrates**; the per-code layers show **what** it is made of.

### `<City>_diagnostics.html`: what was kept and dropped

![Diagnostics of Paris](docs/images/diagnostics_html.jpg)

- **Summary per feature** panel (click its title to fold it), one row per code:

  | Column | Meaning |
  |---|---|
  | `osm_objects` | OSM objects returned by Overpass for the code, in the city bbox. |
  | `dropped_too_far` | Objects whose nearest grid point is further than √2 × `step_m` (283 m): outside the city, or deep inside a park, water, or a neighbouring city. |
  | `polygons_kept`, `points_kept` | Objects that receive a weight; points inside a polygon are not counted twice. |
  | `grid_points_hit` | Grid points with a weight > 0 for that code. |
  | `seconds` | Time spent on the code (Overpass + computation; ~0 when the answer is cached). |

- **map**: **blue** = kept objects, **orange** = dropped objects; the first code is shown, the others are in the layer menu. Dropped objects should lie outside the city or in excluded zones; a dropped object in the middle of the grid would point to a problem.
- **PCP layers**: *PCP commercial centres* (blue, kept) vs *PCP other retail* (orange, not commercial centres: less than `pcp_area_min_m2` of retail in their 3×3-point window).
- a high share of dropped objects is normal: the query covers the whole bbox (e.g. Paris' inner suburbs, or New Jersey for Manhattan). A code with `osm_objects = 0` (TEL here) is simply not mapped in OSM for that city.

### `<City>_parity.html`: comparison with the R grid

![Parity map of Palma](docs/images/parity_html.jpg)

Only produced when `inputs/r_true_maps/<City>.csv` exists. The panel gives the number of points of each grid, the points in common (same position within 1 m), the points only in Python (**blue**) or only in R (**orange**), and the **Jaccard index** = common / (all distinct points): 1 means identical grids. For Palma, 0.995: 11 + 5 points differ out of ~3,460, at a few places around the city and on a Cabrera islet, most likely where OSM was edited since the R run. Zoom on a coloured point to see which park or water edge moved.

### `<City>_weighted_3d.html`: 3D view (optional)

![3D weighted map of Paris](docs/images/weighted_3d.jpg)

One column per grid point with a weight > 0. **Height** = square root of `W_TOTAL / max` (the square root keeps small values visible), **colour** = rank of the weight, light to dark blue. Drag to pan, right-click (or Ctrl + drag) to rotate and tilt, scroll to zoom; hover a column to see its weight and its `WEIGHT` string. Best to show where the risk concentrates; use the 2D map to read values.

### `report.html`: multi-city report (optional)

![Multi-city report](docs/images/report.jpg)

- **Overview**: per city, grid points, real areas (km²) of the city, of the excluded parks and of the excluded water, grid points with a weight > 0 and their share;
- bar charts of the grid points and of the grid points with a weight;
- **Grid points hit per feature**: how widely each code is spread in each city (e.g. TRA everywhere, AIR on a few cells);
- **20 grid points with the highest weight** per city, with their coordinates, to paste into a map.

### CSV files

- `<City>.csv` and `<City>_weighted.csv` keep the R format: `"", lon, lat, WEIGHT, PROFILE`. In `_weighted.csv`, `WEIGHT` reads `1_EDU_0.012_REL_0.0031`: the base weight `1`, then one `_<code>_<weight>` pair per code that hits the point (rounded as R does: the smallest weight of a code keeps 2 significant digits).
- `<City>_weighted_wide.csv` holds the same information as numbers: `lon, lat, PROFILE`, one `W_<code>` column per code, and `W_TOTAL`. Use it for any analysis (filter, sort, pivot in Excel).
- `<City>_feature_summary.csv`: the table of the diagnostics panel.

### Streamlit app (`app.py`)

A local web page to explore the weighted maps already computed, **without recomputing anything** (it only reads `output_dir`). Start it with `streamlit run app.py`; it opens at `http://localhost:8501`.

![Streamlit app, all codes](docs/images/app_default.jpg)

- **sidebar**: the city (among those with a weighted map in `output_dir`), then for each code a checkbox (use it or not) and a slider (its weight, 0 to 5, starting at the weight of `features.csv`);
- **score**: for every grid point, `Σ W_<code> × new weight / original weight` over the active codes, recomputed at each change;
- **counters**: grid points, grid points with a score > 0, active codes;
- **map**: cells coloured by score (quantile classes, legend on the right), hover for the value;
- **tables**: the 25 grid points with the highest score with the detail per code, and the number of grid points hit per code;
- **Download the grid (CSV)**: the grid with the score, as currently set.

Typical use: test a weighting scenario without editing `features.csv` or rerunning `main.py`. Below, only EDU and REL are kept: 636 Manhattan grid points out of 1,236 have a score, and the top grid points are now driven by schools.

![Streamlit app, EDU and REL only](docs/images/app_edu_rel.jpg)

---

## Limitations and points to keep in mind

### Validation status

| What | How | Result |
|---|---|---|
| Base map | Python grid against the R grid of Palma (`inputs/r_true_maps/Palma.csv`) | 3,453 common grid points out of 3,464 (Python) / 3,458 (R), Jaccard 0.995 |
| Weighted map | Python run on the grid of an R weighted map of Geneva (`tc/inputs/che/areas/area2.csv`, April 2026), same feature table | every code sums to 1 on both sides; the grid points hit by R are almost all hit by Python (e.g. EDU 96 in common, R 107 / Python 105; REL 46, R 47 / Python 48); values differ |
| Unit tests | 15 offline tests (`tests/`) | pass |

Not proven: exact equality of the weighted values. The R map and the Python run use OSM data 8 months apart, and since the weight of a code is shared among all its objects, one new object changes every value of that code. A final check needs R and Python run on the same frozen OSM data. PCP on Geneva (R 11 / Python 22 grid points hit) is probably explained by the data but is not confirmed.

### Inherited from the R code (kept to stay comparable)

1. **Mercator areas**: the 40,000 m² zone threshold is measured in EPSG:3857, so it is about 17,000 m² of real area in Paris (×1/cos²(latitude)). `area_mode="true"` measures real areas.
2. **`natural=water` is in the park list**: large water bodies are excluded from the grid, but drawn as parks.
3. **Inconsistent merge of polygons**: ways and relations are merged into one union only when a code has both. Then, adjacent buildings become one object whose weight goes to one grid point; otherwise overlapping duplicates count twice.
4. **Grid bbox from the raw boundary**, before the city fix: if a fix enlarges the city (London), the added part has no grid points.
5. **Distance filter on the centroid**: a large object whose centroid is further than √2 × step from the grid is dropped, even if it touches the city.
6. **Coastline fixes of San Francisco and Miami not ported** (hard-coded coordinates in R): the raw boundary is used, with a warning.

### Deliberate differences with the R code

7. **Line vertices are not objects**. In R, `osmdata`'s `osm_points` also holds every vertex of the returned ways: vertices of polygons were dropped (within 1 m of a polygon), but vertices of lines (bridges, platforms...) were kept and each counted as one object, so a bridge drawn with 40 vertices weighed 40 times. On a small part of Geneva, `osmdata` returned 893 points, only 31 of them actual tagged nodes. Python keeps only tagged nodes; TRA is the most affected code (Geneva: R 211 grid points hit, Python 115). Lines themselves are ignored in both versions.
8. **Nearest grid point searched in metres** (local projection), not in raw degrees.
9. **Relations are also filtered by distance** (R let a distant relation give its weight to a grid point on the edge).

### State of the R code

The R weighted workflow does not run as it is: `OSM_weighted_main.r` sources an `R/` folder that is not in the repository, and `get_polygon_multipolygon` calls `geos_union` without loading the `geos` package.

### Points to keep in mind for future developments

- **Overpass is the main risk**: public servers are often saturated (HTTP 502/504, "runtime error"). Retries, endpoint rotation and the disk cache handle short outages; for lasting ones, a local OSM extract (Geofabrik + pyosmium) would remove the dependency.
- **Switch to real areas** (`area_mode="true"`) once matching R is no longer needed: grids will change, more at high latitudes.
- **Decide how lines count** (bridges, platforms, power lines): ignored today; they could count as one object each, e.g. at their midpoint with a weight based on length.
- **Make the polygon merge consistent** (always or never), to avoid double counts.
- **Basemaps**: CARTO raster tiles now require an API key; OpenStreetMap and Esri do not.
- **Adding a city**: one row in `inputs/cities.csv` (`ID` = OSM relation of the boundary), plus a boundary fix in `osm_maps/city_fixes.py` if the boundary includes sea, a park or another area to remove.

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

Deliberate differences with R: nearest-neighbour search in metres instead of raw degrees; relations are also filtered by distance; only tagged nodes are points (see [Limitations](#limitations-and-points-to-keep-in-mind)).

### `osm_maps/viz.py`
`plot_base_map_png` (framed on the parts of the city that hold the grid, so a remote island does not squash the map), `base_map_html`, `weighted_map_html`, `diagnostics_html`, `compare_grids` / `parity_html` (points matched within 1 m). Interactive maps use folium (Leaflet) with an OpenStreetMap basemap, as `leaflet::addTiles()` in R, and a light grey alternative.

### `osm_maps/viz3d.py`, `osm_maps/report.py`, `app.py`
Optional: pydeck 3D columns (colour by rank, height by square root of the weight); multi-city HTML report (overview table and bars, grid points hit per code, top 20 grid points per city); Streamlit app.
