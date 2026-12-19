"""Global constants: OSM tags, Overpass endpoints, default parameters, colours, basemaps."""

# --------------------------------------------------------------------------- CRS
WGS84 = "EPSG:4326"
WEB_MERCATOR = "EPSG:3857"
EARTH_RADIUS_M = 6378145.0  # same radius as earth.dist() in the R code

# --------------------------------------------------------------------------- default parameters
STEP_M = 200                # grid step in metres (sto_dist in the R code)
MIN_ZONE_AREA_M2 = 40000    # parks / water bodies smaller than this are not excluded from the grid
AREA_MODE = "mercator"      # "mercator" = R behaviour (area measured in EPSG:3857), "true" = real area
AREA_MODES = ("mercator", "true")
PCP_AREA_MIN_M2 = 3500      # PCP: retail area above which a 3x3 window is a commercial centre
BBOX_DIGITS = 4             # the city bbox is rounded outwards to 4 significant digits (as in R)

# --------------------------------------------------------------------------- base map: zones excluded from the grid
# Same lists as extractZone() calls in get_OSM_map (R). natural=water is in the "park" list in R:
# large rivers mapped as natural=water therefore end up in the park layer (they are excluded anyway).
PARK_TAGS = {
    "leisure": ["park", "golf_course", "garden", "miniature_golf", "nature_reserve", "pitch", "track"],
    "landuse": ["cemetery", "forest", "flowerbed", "meadow", "vineyard", "grass", "greenfield", "farmland"],
    "natural": ["wood", "grassland", "heath", "tree_row", "tundra", "beach", "bay", "water", "scrub", "wetland"],
}
LAKE_TAGS = {"water": ["lake", "lagoon", "basin"]}
WATERWAY_TAGS = {"waterway": ["river", "canal"]}
RIVER_AREA_TAGS = {"water": ["river"]}
RIVER_BUFFER_M = 50
CANAL_BUFFER_M = 20
RIVER_FALLBACK_SHARE = 0.10  # buffered rivers > 10 % of the city -> use mapped water=river areas instead

# --------------------------------------------------------------------------- Overpass
# Order of preference. Mid-December 2026: kumi.systems and private.coffee answered
# "runtime error" (database unavailable); the overpass-api.de instances answered but were
# often "at capacity" (HTTP 502), hence several rounds over all endpoints.
OVERPASS_ENDPOINTS = [
    "https://overpass-api.de/api",
    "https://z.overpass-api.de/api",
    "https://lz4.overpass-api.de/api",
    "https://overpass.kumi.systems/api",
    "https://maps.mail.ru/osm/tools/overpass/api",
    "https://overpass.private.coffee/api",
]
OVERPASS_ROUNDS = 6
OVERPASS_BACKOFF_S = 5.0
OVERPASS_MAX_BACKOFF_S = 120.0
OVERPASS_TIMEOUT_S = 300

# --------------------------------------------------------------------------- input files layout
CITY_NAME_COLS = ("Name", "Nom_FR")  # a city can be referred to by either column
CITY_RELATION_COL = "ID"             # OSM relation id of the city boundary
FEATURE_COLS = ("Key", "Value", "Info", "Code", "Weight")
FEATURE_SEP = ";"

# --------------------------------------------------------------------------- output layout
GRID_COLS = ["lon", "lat", "WEIGHT", "PROFILE"]
DEFAULT_PROFILE = "Neutral"
WEIGHT_PREFIX = "W_"      # numeric weight columns of the wide output (W_EDU, ...)
TOTAL_COL = "W_TOTAL"

# --------------------------------------------------------------------------- colours
CITY_FILL = "#d9d9d9"
CITY_EDGE = "#666666"
PARK = "#4caf50"
WATER = "#6aabf1"
GRID = "#191919"
SEQ_BLUE = ["#cce3fd", "#9dc8f7", "#6aabf1", "#338ced", "#2370cd", "#1757ac", "#0e3d7e"]  # light -> dark
SERIES_1 = "#257de0"  # kept / Python
SERIES_2 = "#f47230"  # dropped / R
SEQ_BLUE_RGB = [(204, 227, 253), (157, 200, 247), (106, 171, 241), (51, 140, 237), (35, 112, 205),
                (23, 87, 172), (14, 61, 126)]

# --------------------------------------------------------------------------- basemaps (no API key needed)
# CARTO raster tiles now require an API key (they render "API KEY REQUIRED"): not used.
BASEMAPS = [
    ("OpenStreetMap", "https://tile.openstreetmap.org/{z}/{x}/{y}.png",
     '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors'),
    ("Light grey (Esri)",
     "https://server.arcgisonline.com/ArcGIS/rest/services/Canvas/World_Light_Gray_Base/MapServer/tile/{z}/{y}/{x}",
     "Tiles &copy; Esri &mdash; Esri, DeLorme, NAVTEQ"),
]
