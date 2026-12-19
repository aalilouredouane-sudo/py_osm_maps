"""(Optional) Streamlit app to explore the weighted maps.

    pip install streamlit streamlit-folium
    streamlit run app.py

Reads the outputs of main.py in OUTPUT_DIR. The feature weights can be changed on the fly: each
W_<code> column is (area share) x (original weight), so it is rescaled by new / original weight.
"""

from pathlib import Path

import folium
import pandas as pd
import streamlit as st
from streamlit_folium import st_folium

from osm_maps.base_map import load_base_map
from osm_maps.config import CITY_EDGE, TOTAL_COL, WEIGHT_PREFIX
from osm_maps.viz import add_geometry, cells_geojson, grid_steps, new_map, quantile_colormap, scale_legend_html
from osm_maps.weighted_map import load_feature_table

ROOT = Path(__file__).parent
OUTPUT_DIR = ROOT.parent / "o_osm_maps"
FEATURES_FILE = ROOT / "inputs" / "features.csv"

st.set_page_config(page_title="OSM weighted maps", layout="wide")
st.title("OSM weighted maps")

cities = sorted(p.name for p in OUTPUT_DIR.iterdir() if (p / f"{p.name}_weighted_wide.csv").exists()) \
    if OUTPUT_DIR.exists() else []
if not cities:
    st.info(f"No weighted map found in {OUTPUT_DIR}. Run `python main.py` first.")
    st.stop()

city = st.sidebar.selectbox("City", cities)
wide = pd.read_csv(OUTPUT_DIR / city / f"{city}_weighted_wide.csv")
bm = load_base_map(city, OUTPUT_DIR / city)
features = load_feature_table(FEATURES_FILE).drop_duplicates("Code").set_index("Code")
codes = [c[len(WEIGHT_PREFIX):] for c in wide.columns if c.startswith(WEIGHT_PREFIX) and c != TOTAL_COL]

st.sidebar.markdown("### Features and weights")
selected, scale = [], {}
for code in codes:
    original = float(features.loc[code, "Weight"]) if code in features.index else 1.0
    label = f"{code}: {features.loc[code, 'Info']}" if code in features.index else code
    if st.sidebar.checkbox(label, value=True, key=f"on_{code}"):
        selected.append(code)
        scale[code] = st.sidebar.slider(f"{code} weight", 0.0, 5.0, original, 0.1, key=f"w_{code}") / (original or 1.0)

wide["SCORE"] = sum(wide[WEIGHT_PREFIX + c] * scale[c] for c in selected) if selected else 0.0

c1, c2, c3 = st.columns(3)
c1.metric("Grid points", f"{len(wide):,}")
c2.metric("Grid points with score > 0", f"{int((wide['SCORE'] > 0).sum()):,}")
c3.metric("Active features", f"{len(selected)} / {len(codes)}")

m = new_map(bm.city)
add_geometry(m, bm.city, "City", CITY_EDGE, fill_opacity=0.0, weight=1.5)
hot = wide[wide["SCORE"] > 0]
if not hot.empty:
    dlon, dlat = grid_steps(wide)
    cmap = quantile_colormap(hot["SCORE"].to_numpy(), "Score (quantiles)")
    folium.GeoJson(
        cells_geojson(hot, ["SCORE"], dlon, dlat), name="Score",
        style_function=lambda f: {"fillColor": cmap(f["properties"]["SCORE"]), "fillOpacity": 0.75,
                                  "color": "#fff", "weight": 0.3},
        tooltip=folium.GeoJsonTooltip(["SCORE"], aliases=["Score"]),
    ).add_to(m)
folium.LayerControl(collapsed=True).add_to(m)
map_col, legend_col = st.columns([5, 1])
with map_col:
    st_folium(m, height=620, use_container_width=True, returned_objects=[])
with legend_col:
    if not hot.empty:
        st.markdown(scale_legend_html(cmap, "Score (quantile classes)"), unsafe_allow_html=True)

left, right = st.columns(2)
with left:
    st.subheader("Grid points with the highest score")
    st.dataframe(wide.nlargest(25, "SCORE")[["lon", "lat", "SCORE", *[WEIGHT_PREFIX + c for c in selected]]],
                 hide_index=True)
with right:
    st.subheader("Grid points hit per feature")
    if selected:
        hits = (wide[[WEIGHT_PREFIX + c for c in selected]] > 0).sum()
        st.bar_chart(hits.rename(lambda s: s[len(WEIGHT_PREFIX):]), horizontal=True)

st.download_button("Download the grid (CSV)", wide.to_csv(index=False), file_name=f"{city}_score.csv")
