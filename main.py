import importlib.util
import logging
import subprocess
import sys
from pathlib import Path

# importable module -> pip requirement
REQUIREMENTS = {
    "osmnx": "osmnx>=2.0,<3",
    "geopandas": "geopandas>=1.0",
    "shapely": "shapely>=2.0",
    "pyogrio": "pyogrio>=0.7",
    "numpy": "numpy>=1.24",
    "pandas": "pandas>=2.0",
    "scipy": "scipy>=1.11",
    "requests": "requests>=2.31",
    "matplotlib": "matplotlib>=3.8",
    "folium": "folium>=0.17",
}
OPTIONAL_3D = {"pydeck": "pydeck>=0.9"}


def ensure_dependencies(extra: dict | None = None) -> None:
    """Install the missing packages before importing the osm_maps package."""
    wanted = {**REQUIREMENTS, **(extra or {})}
    missing = [spec for mod, spec in wanted.items() if importlib.util.find_spec(mod) is None]
    if missing:
        subprocess.check_call([sys.executable, "-m", "pip", "install", *missing])


VIZ_3D = False  # optional 3D map (pydeck); set before the dependency check
ensure_dependencies(OPTIONAL_3D if VIZ_3D else None)

from osm_maps import OsmMapsPipeline  # noqa: E402

if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s", datefmt="%H:%M:%S")
    logging.getLogger("pyogrio").setLevel(logging.WARNING)

    root = Path(__file__).parent
    output_dir = root.parent / "o_osm_maps"

    OsmMapsPipeline(
        cities=["Paris", "Manhattan"],                 # names from inputs/cities.csv (Name or Nom_FR)
        cities_file=root / "inputs" / "cities.csv",    # city -> OSM relation id of its boundary
        features_file=root / "inputs" / "features.csv",  # Key;Value;Info;Code;Weight (FeatureTerror.csv in R)
        output_dir=output_dir,                         # one sub-folder per city
        cache_dir=output_dir / "_cache",               # Overpass answers: a second run is offline
        build_base=True,                               # grid; False = reuse the grid already in output_dir
        build_weighted=True,                           # weighted map on top of the grid
        step_m=200,                                    # grid step in metres (sto_dist in R)
        min_zone_area_m2=40000,                        # parks / water smaller than this stay in the grid
        area_mode="mercator",                          # "mercator" = as R, "true" = real area. Known issue with
                                                       # "mercator": the area is measured in EPSG:3857, which
                                                       # inflates it by 1/cos²(latitude) (x2.3 in Paris, x1.7 in
                                                       # Madrid), so the 40,000 m² threshold really means ~17,000 m²
                                                       # in Paris: more small parks are excluded from the grid than
                                                       # intended, and the bias depends on the city's latitude.
        pcp_area_min_m2=3500,                          # PCP: retail area of a commercial centre (area_min in R)
        feature_codes=None,                            # e.g. ["EDU", "POL"]; None = every code of features_file
        input_grids=None,                              # e.g. {"Palma": root / "inputs/r_true_maps/Palma.csv"}
        visualise=True,                                # PNG + interactive maps + diagnostics
        viz_3d=VIZ_3D,                                 # optional 3D map (pydeck)
        report=False,                                  # optional multi-city HTML report
        r_grids_dir=root / "inputs" / "r_true_maps",   # parity map when an R grid of the city exists; None = off
    ).run()
