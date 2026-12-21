# infra_cyclable.py
"""Attribut vélo `infra_cyclable` : classe infra_cyclable des arêtes de step-0/bike_edges_graph
(0_1_bike, schéma cyclable compris) convertie en score. Écrit aussi des exemples par classe pour
contrôle dans QGIS (step-1/attributs/infra_cyclable_exemples.gpkg)."""
from __future__ import annotations

import geopandas as gpd
import pandas as pd
import shapely

from config import OPERATION_CRS
from lib import attributes_common as ac

SCORES = {
    "piste_cyclable": 1.0,
    "bande_cyclable": 0.7,
    "voie_mixte": 0.7,
    "footway_designe": 0.6,
    "contresens": 0.5,
    "partage_bus": 0.5,
    "accotement": 0.5,
    "bike_pedestrian_area": 0.4,
    "partage": 0.3,
    "chaussee_partagee": 0.2,
    "bike_road": 0.0,
}
VALUE_COLUMN = "infra_cyclable_score"     # = value_column de l'Excel
EXEMPLES = True                           # écrit infra_cyclable_exemples.gpkg
N_EXEMPLES = 20
EXEMPLES_MIN_M = 30
EXEMPLES_SEED = 42
EXEMPLES_COLS = ["infra_cyclable", VALUE_COLUMN, "infra_cyclable_source", "infra_schema",
                 "schema_piste_ignoree", "highway", "cycleway", "cycleway:left", "cycleway:right",
                 "cycleway:both", "bicycle", "segregated", "busway", "busway:left", "busway:right",
                 "bus:lanes", "psv:lanes", "oneway", "oneway:bicycle", "name", "edge_id", "u", "v"]


def prepare_bike(run, row, ctx):
    gdf = ac.read_source(run, row, ctx)
    if "infra_cyclable" not in gdf.columns:
        raise KeyError("infra_cyclable absent de bike_edges_graph : relancer 0_1_bike (schéma cyclable)")
    unknown = sorted(set(gdf["infra_cyclable"].dropna()) - set(SCORES))
    if unknown:
        print(f"  ⚠️ classes sans score (comptées 0) : {unknown}")
    gdf[VALUE_COLUMN] = gdf["infra_cyclable"].map(SCORES).fillna(0.0)
    gdf["filtered"] = 1        # toutes les arêtes : bike_road compte à 0 dans la moyenne
    cov = coverage(gdf)
    print(cov.round(1).to_string())
    if EXEMPLES:
        examples(gdf, cov.index, run.attributes_dir / "infra_cyclable_exemples.gpkg")
    return gdf


def _unique_edges(gdf):
    """Arêtes uniques (les deux sens d'une rue ont la même géométrie)."""
    key = shapely.to_wkb(shapely.normalize(gdf.geometry.values))
    return ~pd.Series(key, index=gdf.index).duplicated()


def coverage(gdf) -> pd.DataFrame:
    """km et % du réseau vélo par classe (arêtes uniques)."""
    uniq = _unique_edges(gdf)
    km = gdf.length[uniq] / 1000
    cov = pd.DataFrame({"score": pd.Series(SCORES),
                        "km": km.groupby(gdf.loc[uniq, "infra_cyclable"]).sum()}).fillna({"km": 0.0})
    cov["% du réseau vélo"] = cov["km"] / cov["km"].sum() * 100
    return cov.sort_values(["score", "km"], ascending=False)


def examples(gdf, classes, path) -> None:
    """N_EXEMPLES arêtes tirées au hasard par classe, pour contrôle dans QGIS."""
    from lib.io_utils import normalize_object_columns
    cand = gdf.loc[_unique_edges(gdf)].copy()
    cand["longueur_m"] = cand.length.round(1)
    picked = []
    for classe in classes:
        sub = cand[cand["infra_cyclable"] == classe]
        if sub.empty:
            continue
        longs = sub[sub["longueur_m"] >= EXEMPLES_MIN_M]
        pool = longs if len(longs) >= N_EXEMPLES else sub
        ex = pool.sample(n=min(N_EXEMPLES, len(pool)), random_state=EXEMPLES_SEED).copy()
        ex["exemple"] = range(1, len(ex) + 1)
        picked.append(ex)
    if not picked:
        return
    ex = pd.concat(picked)
    cols = [c for c in ["exemple"] + EXEMPLES_COLS + ["longueur_m"] if c in ex.columns]
    ex = gpd.GeoDataFrame(ex[cols], geometry=ex.geometry, crs=OPERATION_CRS)
    if {"u", "v"} <= set(ex.columns):
        ex["osm_link"] = "https://www.openstreetmap.org/node/" + ex["u"].astype(str)
    normalize_object_columns(ex).to_file(path, driver="GPKG", layer="exemples")
    print(f"  exemples : {len(ex)} arêtes -> {path.name}")
