# stationnement_velo.py
"""Attribut vélo `stationnement_velo` : couche OSM de step-0, avec un score par parking :
score = PART_PLACES × min(places, PLAFOND_PLACES) / PLAFOND_PLACES + BONUS_ABRI × abri."""
from __future__ import annotations

import pandas as pd

from lib import attributes_common as ac

PLAFOND_PLACES = 20      # nombre de places à partir duquel la part « places » est pleine
PART_PLACES = 0.8        # part maximale due aux places
BONUS_ABRI = 0.2         # bonus si covered=yes ou bicycle_parking=shed


def prepare_bike(run, row, ctx):
    gdf = ac.read_source(run, row, ctx)
    gdf["filtered"] = 1
    gdf["capacity_num"] = pd.to_numeric(
        gdf["capacity"].astype(str).str.strip().replace({"": None, "nan": None, "None": None}),
        errors="coerce")
    places = gdf["capacity_num"].where(gdf["capacity_num"] > 0).fillna(1)
    abri = gdf["covered"].astype(str).str.strip().str.lower().eq("yes")
    if "bicycle_parking" in gdf.columns:
        abri |= gdf["bicycle_parking"].astype(str).str.strip().str.lower().eq("shed")
    gdf["score"] = PART_PLACES * places.clip(upper=PLAFOND_PLACES) / PLAFOND_PLACES + BONUS_ABRI * abri.astype(float)
    print(f"  capacité manquante : {int(gdf['capacity_num'].isna().sum()):,}")
    return gdf
