# osm_classify_bike.py
"""Réseau vélo de l'étape 0 (notebook 0_1_bike) : règles propres au vélo.

Classification des ways et typologie infra_bike (tags OSM, règles dans lib/osm_infra.py),
sens de circulation, fusion avec le schéma cyclable d'agglomération (infra_cyclable), graphe orienté.
"""
from __future__ import annotations

import geopandas as gpd
import numpy as np
import osmnx as ox
import pandas as pd
from shapely.geometry import LineString

from config import EXPORT_CRS, OPERATION_CRS
from lib.feature_rectangle import extract_rectangle_majority_class
from lib.network_build import (SNAP_PRECISION_M, build_osmnx_graph_from_segmented_edges,
                               deduplicate_geometries, index_edges, nodes_from_xy, round_xy,
                               to_metric_lines)
from lib.osm_infra import BIKE_VALID_CLASSES, classify_bike, map_bike_infra

# --- Paramètres --------------------------------------------------------------
BIKE_DIRECTED_GRAPH = True     # True = graphe orienté respectant les sens uniques vélo

# Rang : en cas de recouvrement, la classe de rang le plus haut l'emporte (ordre = score dans 2_1)
INFRA_RANK = {"piste_cyclable": 10, "bande_cyclable": 9, "voie_mixte": 8, "footway_designe": 7,
              "contresens": 6, "partage_bus": 5, "accotement": 4, "bike_pedestrian_area": 3,
              "partage": 2, "chaussee_partagee": 1, "bike_road": 0}

BIKE_KEEP_COLS = ["cycleway", "cycleway:left", "cycleway:right", "cycleway:both", "bicycle", "segregated",
                  "busway", "busway:left", "busway:right", "busway:both", "bus:lanes", "psv:lanes",
                  "oneway", "oneway:bicycle", "name", "maxspeed", "maxspeed:forward", "maxspeed:backward",
                  "zone:maxspeed", "maxspeed:type", "surface", "osmid"]

# Schéma cyclable d'agglomération (chemin dans territories.py, clé "cycling_schema")
SCHEMA_CLASS_COL = "amgt_exist"            # amgt_existant, tronqué dans le gpkg
SCHEMA_TO_INFRA = {
    "Site propre (voie verte ou piste cyclable)": "piste_cyclable",
    "Aménagement cyclable sur chaussée (marquage ou bande)": "bande_cyclable",
    "Route partagée sans nécessité d'aménagement": "partage",
}
SCHEMA_HALF_WIDTH_M = 10.0      # demi-largeur du rectangle autour de l'arête
SCHEMA_MIN_SHARE = 0.5          # part minimale de l'arête couverte par la classe du schéma
SCHEMA_MAX_ANGLE_DEG = 45.0
# Garde : le schéma ne met pas en piste une route déjà longée par une voie cyclable OSM à part
SEPARATE_WAY_HW = {"cycleway", "path", "footway", "pedestrian", "track", "bridleway"}
OSM_SEPARATE_DEDICATED = {"piste_cyclable", "voie_mixte", "footway_designe"}
SCHEMA_ROAD_GUARD_HALF_WIDTH_M = 10.0
SCHEMA_ROAD_GUARD_MAX_ANGLE_DEG = 30.0
SCHEMA_ROAD_GUARD_MIN_SHARE = 0.5
# Classes OSM que le schéma ne surclasse pas (« Site propre » mélange voies vertes et pistes)
SCHEMA_PROTECTED_OSM = {"voie_mixte", "footway_designe"}


# --- Sens de circulation -----------------------------------------------------
def get_bike_direction(row) -> str:
    """Sens de circulation vélo : 'oneway', 'reverse' ou 'both' (oneway:bicycle prioritaire)."""
    oneway_bike = str(row.get("oneway:bicycle", "")).lower()
    oneway = str(row.get("oneway", "")).lower()
    if oneway_bike == "yes":
        return "oneway"
    if oneway_bike == "-1":
        return "reverse"
    if oneway_bike == "no":
        return "both"
    if oneway == "yes":
        return "oneway"
    if oneway == "-1":
        return "reverse"
    return "both"


# --- Assemblage ----------------------------------------------------------------
def build_bike_edges(ways_raw: gpd.GeoDataFrame) -> gpd.GeoDataFrame:
    """Lignes du réseau vélo (EPSG:4326) avec infra_bike et bike_direction."""
    ways = ways_raw.copy()
    ways["bike_class"] = ways.apply(classify_bike, axis=1)
    bike = ways[ways["bike_class"].isin(BIKE_VALID_CLASSES)].copy()
    bike["infra_bike"] = bike.apply(map_bike_infra, axis=1)
    bike["bike_direction"] = bike.apply(get_bike_direction, axis=1)
    bike["source"] = "OSM_highway_bike"
    keep_cols = ["geometry", "infra_bike", "bike_direction", "source", "highway"]
    keep_cols += [c for c in BIKE_KEEP_COLS if c in bike.columns]
    bike = gpd.GeoDataFrame(bike[keep_cols].copy(), geometry="geometry", crs=EXPORT_CRS)
    print("infra_bike :", bike["infra_bike"].value_counts().to_dict())
    return bike


def clean_bike_edges(bike_edges: gpd.GeoDataFrame) -> gpd.GeoDataFrame:
    """CRS métrique, lignes éclatées, len_m, déduplication."""
    return deduplicate_geometries(to_metric_lines(bike_edges))


# --- Schéma cyclable --------------------------------------------------------------
def apply_cycling_schema(bike_edges_seg: gpd.GeoDataFrame, run) -> gpd.GeoDataFrame:
    """infra_cyclable = la classe de rang le plus haut entre infra_bike (OSM) et le schéma
    cyclable d'agglomération, lu dans un rectangle autour de chaque arête découpée.

    Ajoute infra_schema, infra_schema_share, schema_piste_ignoree, infra_cyclable et
    infra_cyclable_source. Sans schéma pour le territoire : infra_cyclable = infra_bike.
    """
    seg = bike_edges_seg.copy()
    rel = run.territory_config.get("cycling_schema")
    schema_path = run.input_path(rel) if rel else None

    if schema_path is not None and schema_path.exists():
        schema = gpd.read_file(schema_path).to_crs(OPERATION_CRS)
        schema["geometry"] = schema.geometry.force_2d()
        schema["infra_schema"] = schema[SCHEMA_CLASS_COL].map(SCHEMA_TO_INFRA)
        schema = schema[schema["infra_schema"].notna()].explode(index_parts=False, ignore_index=True)
        print(f"Schéma cyclable : {len(schema):,} lignes retenues")
        print((schema.length.groupby(schema["infra_schema"]).sum() / 1000).round(1).rename("km").to_string())

        seg["_eid"] = np.arange(len(seg))
        match = extract_rectangle_majority_class(
            seg[["_eid", "geometry"]], schema[["infra_schema", "geometry"]], "infra_schema",
            SCHEMA_HALF_WIDTH_M, max_angle_deg=SCHEMA_MAX_ANGLE_DEG, min_share=SCHEMA_MIN_SHARE,
            crs_meter_epsg=OPERATION_CRS, segment_id_col="_eid",
        )
        seg = seg.drop(columns="_eid")
        seg["infra_schema"] = match["infra_schema"].to_numpy()
        seg["infra_schema_share"] = match["infra_schema_share"].to_numpy()

        # Garde sur les routes : la ligne « Site propre » du schéma suit la piste, à 5-8 m de
        # l'axe de la route ; sans garde, la route passe en piste et compte double.
        is_road = ~seg["highway"].astype(str).isin(SEPARATE_WAY_HW).to_numpy()
        osm_sep = seg.loc[~is_road & seg["infra_bike"].isin(OSM_SEPARATE_DEDICATED).to_numpy(), ["geometry"]]
        cand = np.flatnonzero(is_road & (seg["infra_schema"] == "piste_cyclable").to_numpy())
        ignored = np.zeros(len(seg), dtype=bool)
        if len(cand) and len(osm_sep):
            sub = seg.iloc[cand][["geometry"]].assign(_eid=np.arange(len(cand)))
            guard = extract_rectangle_majority_class(
                sub, osm_sep.assign(_voie_osm="voie_cyclable_osm"), "_voie_osm",
                SCHEMA_ROAD_GUARD_HALF_WIDTH_M, max_angle_deg=SCHEMA_ROAD_GUARD_MAX_ANGLE_DEG,
                min_share=SCHEMA_ROAD_GUARD_MIN_SHARE, crs_meter_epsg=OPERATION_CRS,
                segment_id_col="_eid", verbose=False,
            )
            ignored[cand[guard["_voie_osm"].notna().to_numpy()]] = True
        infra_schema = seg["infra_schema"].to_numpy(dtype=object)
        infra_schema[ignored] = None
        seg["infra_schema"] = infra_schema
        seg["schema_piste_ignoree"] = ignored
        L_c = seg.length.to_numpy() / 1000
        print(f"Garde schéma : {L_c[cand].sum():.1f} km de routes en « Site propre » dans le schéma, "
              f"dont {L_c[ignored].sum():.1f} km ignorés (piste OSM dessinée à part à côté)")
    else:
        print(f"⚠️ Schéma cyclable absent ({schema_path}) : infra_cyclable = infra_bike")
        seg["infra_schema"] = None
        seg["infra_schema_share"] = 0.0
        seg["schema_piste_ignoree"] = False

    r_osm = seg["infra_bike"].map(INFRA_RANK).fillna(0)
    r_sch = seg["infra_schema"].map(INFRA_RANK).fillna(-1)
    schema_wins = (r_sch > r_osm) & ~seg["infra_bike"].isin(SCHEMA_PROTECTED_OSM)
    L_prot = seg.length[(r_sch > r_osm) & ~schema_wins].sum() / 1000
    print(f"Classes OSM protégées du schéma ({', '.join(sorted(SCHEMA_PROTECTED_OSM))}) : {L_prot:.1f} km non surclassés")
    seg["infra_cyclable"] = np.where(schema_wins, seg["infra_schema"], seg["infra_bike"])
    seg["infra_cyclable_source"] = np.where(schema_wins, "schema", "osm")

    L = seg.length / 1000
    print("\nLongueur par classe (km) :")
    print(pd.DataFrame({"infra_bike (OSM)": L.groupby(seg["infra_bike"]).sum(),
                        "infra_cyclable": L.groupby(seg["infra_cyclable"]).sum()})
          .reindex(sorted(INFRA_RANK, key=INFRA_RANK.get, reverse=True)).round(1).fillna(0).to_string())
    print(f"Arêtes reclassées par le schéma : {int((seg['infra_cyclable_source'] == 'schema').sum()):,}")
    return seg


# --- Graphe ----------------------------------------------------------------------
def build_directed_bike_graph_from_segmented_edges(edges_seg: gpd.GeoDataFrame,
                                                   crs_metric: str = OPERATION_CRS,
                                                   snap_precision_m: float = SNAP_PRECISION_M):
    """Graphe orienté : une arête par sens autorisé (bike_direction). Retourne (G, nodes, edges)."""
    e = edges_seg.to_crs(crs_metric).copy()
    e = e[e.geometry.notna()].copy()
    e = e[e.geometry.geom_type == "LineString"].copy().reset_index(drop=True)

    expanded = []
    for _, row in e.iterrows():
        geom = row.geometry
        coords = list(geom.coords)
        u_xy = round_xy(*coords[0], snap_precision_m)
        v_xy = round_xy(*coords[-1], snap_precision_m)
        attrs = row.drop("geometry").to_dict()
        direction = row.get("bike_direction", "both")   # toute autre valeur = double sens
        if direction != "reverse":
            expanded.append({**attrs, "u_xy": u_xy, "v_xy": v_xy, "geometry": geom})
        if direction != "oneway":
            expanded.append({**attrs, "u_xy": v_xy, "v_xy": u_xy, "geometry": LineString(coords[::-1])})

    ex = gpd.GeoDataFrame(expanded, geometry="geometry", crs=crs_metric)
    uniq_xy = pd.Index(pd.unique(pd.Index(list(ex["u_xy"]) + list(ex["v_xy"]))))
    nodes = nodes_from_xy(uniq_xy, crs_metric)
    xy_to_id = {xy: int(i) for i, xy in enumerate(uniq_xy)}
    ex["u"] = [xy_to_id[xy] for xy in ex["u_xy"]]
    ex["v"] = [xy_to_id[xy] for xy in ex["v_xy"]]
    ex["length"] = ex.geometry.length
    edges_gdf = index_edges(ex.drop(columns=["u_xy", "v_xy"]))

    G = ox.graph_from_gdfs(nodes, edges_gdf)   # MultiDiGraph
    return G, nodes, edges_gdf.reset_index()


def build_bike_graph(bike_edges_seg: gpd.GeoDataFrame):
    """Graphe vélo, orienté si BIKE_DIRECTED_GRAPH. Retourne (G, nodes, edges)."""
    if BIKE_DIRECTED_GRAPH:
        out = build_directed_bike_graph_from_segmented_edges(bike_edges_seg)
        print("Graphe vélo orienté construit.")
    else:
        out = build_osmnx_graph_from_segmented_edges(bike_edges_seg, directed=False)
        print("Graphe vélo non orienté construit.")
    return out


def enrich_bike_edges_with_surface(bike_edges: gpd.GeoDataFrame) -> gpd.GeoDataFrame:
    """Colonne surface en texte brut (None si absente)."""
    out = bike_edges.copy()
    if "surface" not in out.columns:
        out["surface"] = None
        return out
    out["surface"] = out["surface"].apply(lambda s: None if s is None or pd.isna(s) else str(s))
    return out
