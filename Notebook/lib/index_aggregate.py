# index_aggregate.py
"""Étape 3_2 : agrégation de l'indice des segments (step-3/step3_index) sur des unités spatiales.

Méthode, pour chaque unité (territories.py, clé aggregation_units) :
- chaque segment est découpé par les polygones qu'il intersecte (pas de « within », qui perdait
  les segments à cheval sur une limite) ;
- chaque morceau est pondéré par sa longueur dans le polygone (length_in_zone) ;
- moyenne pondérée qui ignore les NaN au numérateur et au dénominateur, colonne par colonne :
  un polygone dont une colonne n'a que des NaN reçoit NaN (et non 0) ;
- les colonnes booléennes ou 0/1 donnent une part de longueur (urbain : part de réseau urbain,
  rd_hors_agglo_masked : part masquée).
Marche : en plus de la couche de tous les segments, couches <unité>_urban et <unité>_non_urban,
calculées sur les seuls segments du régime (polygones sans segment du régime non exportés).
"""
from __future__ import annotations

import geopandas as gpd
import numpy as np
import pandas as pd

from config import EXPORT_CRS, OPERATION_CRS

# Paramètres
NON_INDICATOR_COLS = {"segment_id", "length", "u", "v", "geometry"}
LAC_NAME = "Léman"                    # lac retiré du périmètre du builder gg_infra_communal
VAUD_KANTONSNUM = 22
VAUD_NAME = "Vaud"
REGIMES = (("urban", 1), ("non_urban", 0))


# =============================================================================
# Méthode
# =============================================================================
def split_segments_by_zones(segments: gpd.GeoDataFrame, zones: gpd.GeoDataFrame, zone_id_col: str) -> gpd.GeoDataFrame:
    """Un morceau par couple (segment, polygone), longueur du morceau dans 'length_in_zone'."""
    zones = zones[[zone_id_col, "geometry"]]
    assert zones.index.is_unique, "L'index des polygones doit être unique"
    pieces = gpd.sjoin(segments, zones, how="inner", predicate="intersects")
    zone_geom = gpd.GeoSeries(zones.geometry.loc[pieces["index_right"]].values, index=pieces.index, crs=zones.crs)
    pieces = pieces.set_geometry(pieces.geometry.intersection(zone_geom))
    pieces["length_in_zone"] = pieces.geometry.length
    return pieces[pieces["length_in_zone"] > 0].drop(columns="index_right")


def weighted_mean(df: pd.DataFrame, cols: list[str], weight_col: str) -> pd.Series:
    """Moyenne pondérée qui ignore les NaN au numérateur et au dénominateur."""
    x = df[cols].astype(float)
    w = df[weight_col]
    return x.multiply(w, axis=0).sum() / x.notna().multiply(w, axis=0).sum().replace(0, np.nan)


def indicator_columns(index: gpd.GeoDataFrame) -> list[str]:
    """Colonnes numériques et booléennes de step3_index, sauf identifiants, longueur et géométrie."""
    return [c for c in index.select_dtypes(["number", "bool"]).columns if c not in NON_INDICATOR_COLS]


def aggregate(index: gpd.GeoDataFrame, zones: gpd.GeoDataFrame, zone_id: str, cols: list[str],
              dropna_col: str) -> gpd.GeoDataFrame:
    """Polygones de `zones` avec la moyenne pondérée de `cols` ; polygones sans `dropna_col` retirés."""
    pieces = split_segments_by_zones(index, zones, zone_id)
    stats = (pieces.groupby(zone_id)[cols + ["length_in_zone"]]
             .apply(lambda d: weighted_mean(d, cols, "length_in_zone")).reset_index())
    out = zones.merge(stats, on=zone_id, how="left")
    return out.dropna(subset=[dropna_col])


# =============================================================================
# Unités d'agrégation
# =============================================================================
def _read(run, rel: str) -> gpd.GeoDataFrame:
    return gpd.read_file(run.input_path(rel)).to_crs(OPERATION_CRS)


def gg_infra_communal(run) -> gpd.GeoDataFrame:
    """Secteurs infra-communaux du Grand Genève, limités aux terres du périmètre (lac retiré) :
    GIREC à Genève, IRIS en France, communes vaudoises."""
    c = run.territory_config["contours"]
    perimeter = gpd.read_file(run.aoi_path).to_crs(OPERATION_CRS)
    lac = _read(run, c["lac"])
    land = gpd.GeoDataFrame(geometry=[perimeter.union_all().difference(lac[lac["NOM"] == LAC_NAME].union_all())],
                            crs=OPERATION_CRS)
    land_geom = land.union_all()
    cols = ["source", "country", "territory", "unit_id", "unit_name", "commune_name", "geometry"]

    ge = gpd.clip(_read(run, c["girec"]), land)[["OBJECTID", "NOM", "geometry"]].copy()
    ge = ge.assign(source="zones_girec", country="CH", territory="GE", unit_id=ge["OBJECTID"].astype(str),
                   unit_name=ge["NOM"], commune_name=ge["NOM"])

    fr = gpd.clip(_read(run, c["iris"]), land)[["code_iris", "nom_iris", "nom_commune", "geometry"]].copy()
    fr = fr.assign(source="iris", country="FR", territory="FR", unit_id=fr["code_iris"].astype(str),
                   unit_name=fr["nom_iris"], commune_name=fr["nom_commune"])

    communes, cantons = _read(run, c["communes"]), _read(run, c["cantons"])
    vaud = cantons[cantons["NAME"] == VAUD_NAME].union_all()
    vd = communes[(communes["KANTONSNUM"] == VAUD_KANTONSNUM) & communes.intersects(land_geom) & communes.intersects(vaud)]
    vd = gpd.clip(vd, land)[["BFS_NUMMER", "NAME", "geometry"]].copy()
    vd = vd.assign(source="communes", country="CH", territory="VD", unit_id=vd["BFS_NUMMER"].astype(int).astype(str),
                   unit_name=vd["NAME"], commune_name=vd["NAME"])

    units = gpd.GeoDataFrame(pd.concat([ge[cols], fr[cols], vd[cols]], ignore_index=True), crs=OPERATION_CRS)
    print(units[["source", "territory"]].value_counts().to_string())
    return units


BUILDERS = {"gg_infra_communal": gg_infra_communal}


def load_units(run) -> dict[str, tuple[gpd.GeoDataFrame, str]]:
    """{nom : (polygones en OPERATION_CRS, colonne identifiant)} depuis territories.py."""
    specs = run.territory_config.get("aggregation_units") or {}
    if not specs:
        raise KeyError(f"Aucune unité d'agrégation pour {run.territory} dans territories.py (clé 'aggregation_units')")
    units = {}
    for name, spec in specs.items():
        gdf = BUILDERS[spec["builder"]](run) if "builder" in spec else _read(run, spec["path"])
        units[name] = (gdf.reset_index(drop=True), spec["id"])
    return units


# =============================================================================
# Orchestration
# =============================================================================
def aggregate_index(run, units: list[str] | None = None) -> dict[str, gpd.GeoDataFrame]:
    """3_2 complet : agrège step3_index sur chaque unité et exporte
    step3_aggregated_index_<unité>.gpkg / .parquet dans step-3."""
    out = run.step_dir(3)
    index = gpd.read_parquet(out / "step3_index.parquet").to_crs(OPERATION_CRS)
    cols = indicator_columns(index)
    walk = "urbain" in index.columns
    results = {}
    for name, (zones, zone_id) in load_units(run).items():
        if units is not None and name not in units:
            continue
        stem = f"step3_aggregated_index_{name}"
        agg = aggregate(index, zones, zone_id, cols, run.index_col)
        exp = agg.to_crs(EXPORT_CRS)
        gpkg = out / f"{stem}.gpkg"
        gpkg.unlink(missing_ok=True)
        exp.to_file(gpkg, layer=stem, driver="GPKG")
        exp.to_parquet(out / f"{stem}.parquet")
        print(f"{name:20s}: {len(exp):,} polygones -> {gpkg.name}")
        results[name] = agg
        if walk:
            for regime, value in REGIMES:
                sub = aggregate(index[index["urbain"] == value], zones, zone_id, cols, run.index_col)
                sub.to_crs(EXPORT_CRS).to_file(gpkg, layer=f"{stem}_{regime}", driver="GPKG")
                print(f"{'':20s}  couche {stem}_{regime} : {len(sub):,} polygones")
                results[f"{name}_{regime}"] = sub
    return results
