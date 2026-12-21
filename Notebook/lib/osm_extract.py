# osm_extract.py
"""Extraction des couches d'attributs OSM (notebooks 0_2_walk et 0_2_bike).

Chaque réseau a son propre GeoPackage, Data/output/{network}/{T}/step-0/osm_attributes.gpkg,
et sa propre liste de couches (`layer_specs(network)`). Les couches communes aux deux
réseaux (POI, nœuds, transports publics) sont définies une seule fois ici.

Une couche se décrit par un dictionnaire :
- "queries"   : liste de (tags OSM, types de géométrie) ; plusieurs requêtes sont concaténées ;
- "keep_cols" : colonnes conservées (en plus de geometry et de l'identifiant) ;
- "to_point"  : True pour ramener les polygones à un point intérieur (transports publics) ;
- "filter"    : à la place de "queries", filtre appliqué aux arêtes du graphe de 0_1.
"""
from __future__ import annotations

import re
import time
from datetime import datetime

import geopandas as gpd
import pandas as pd

from config import EXPORT_CRS
from lib.io_utils import export_layer_gpkg
from lib.osm_source import fetch_osm_features

# --- Paramètres --------------------------------------------------------------
MIN_COLS = ["geometry", "osmid"]
ID_COLS = ["osmid", "id", "fid", "edge_id"]   # premier identifiant présent, gardé par keep_columns
POINT = ("Point",)
LINE = ("LineString", "MultiLineString")
POLY = ("Polygon", "MultiPolygon")
POINT_OR_POLY = ("Point", "Polygon", "MultiPolygon")
TRUE = True   # pour OSMnx, True = « le tag existe, quelle que soit sa valeur »


# --- Masques sur colonnes optionnelles ---------------------------------------
def false_mask(df) -> pd.Series:
    return pd.Series(False, index=df.index)


def col_series(df, col, default=None) -> pd.Series:
    if col in df.columns:
        return df[col]
    return pd.Series(pd.NA if default is None else default, index=df.index)


def col_notna(df, col) -> pd.Series:
    return df[col].notna() if col in df.columns else false_mask(df)


def col_eq(df, col, value) -> pd.Series:
    if col not in df.columns:
        return false_mask(df)
    return df[col].astype("string").str.lower().eq(str(value).lower()).fillna(False).astype(bool)


def col_isin(df, col, values) -> pd.Series:
    if col not in df.columns:
        return false_mask(df)
    expected = {str(v).lower() for v in values}
    return df[col].astype("string").str.lower().isin(expected).fillna(False).astype(bool)


def col_contains_any(df, col, tokens) -> pd.Series:
    if col not in df.columns:
        return false_mask(df)
    pattern = "|".join(re.escape(str(t).lower()) for t in tokens)
    return df[col].astype("string").str.lower().str.contains(pattern, na=False).astype(bool)


def any_col_contains(df, cols, tokens) -> pd.Series:
    mask = false_mask(df)
    for col in cols:
        mask = mask | col_contains_any(df, col, tokens)
    return mask


# --- Colonnes -----------------------------------------------------------------
def ensure_osmid(gdf: gpd.GeoDataFrame) -> gpd.GeoDataFrame:
    """Ajoute une colonne osmid (depuis id, osm_id, @id ou index, sinon un compteur)."""
    if "osmid" in gdf.columns:
        return gdf
    gdf = gdf.copy()
    for candidate in ["id", "osm_id", "@id", "index"]:
        if candidate in gdf.columns:
            gdf["osmid"] = gdf[candidate]
            return gdf
    gdf["osmid"] = range(len(gdf))
    return gdf


def keep_columns(gdf: gpd.GeoDataFrame, keep_cols: list[str]) -> gpd.GeoDataFrame:
    """geometry + le premier identifiant présent (ID_COLS) + keep_cols présentes."""
    out_cols = ["geometry"]
    for id_col in ID_COLS:
        if id_col in gdf.columns:
            out_cols.append(id_col)
            break
    out_cols += [c for c in keep_cols if c in gdf.columns]
    return gdf[list(dict.fromkeys(out_cols))].copy()


def empty_feature_gdf(keep_cols: list[str] | None = None) -> gpd.GeoDataFrame:
    cols = list(dict.fromkeys(MIN_COLS + list(keep_cols or [])))
    return gpd.GeoDataFrame(columns=cols, geometry="geometry", crs=EXPORT_CRS)


# --- Extraction ---------------------------------------------------------------
def extract_osm_features(aoi_polygon, tags: dict, run, *, geom_types=POINT, keep_cols=None,
                         label=None, failures: list | None = None) -> gpd.GeoDataFrame:
    """Entités OSM de l'extrait "full" (ou d'Overpass) : geometry, osmid, keep_cols.

    En cas d'échec, retourne une couche vide et ajoute `label` à `failures`.
    """
    keep_cols = keep_cols or []
    label = label or str(tags)
    try:
        gdf = fetch_osm_features(aoi_polygon, tags, label, run, variant="full",
                                 geometry_types=set(geom_types))
    except RuntimeError as exc:
        print(f"❌ {exc}")
        if failures is not None:
            failures.append(label)
        return empty_feature_gdf(keep_cols)

    if gdf.empty:
        return empty_feature_gdf(keep_cols)
    gdf = ensure_osmid(gdf[gdf.geometry.notna()].copy())
    cols = [c for c in dict.fromkeys(MIN_COLS + keep_cols) if c in gdf.columns]
    return gdf[cols].set_crs(EXPORT_CRS, allow_override=True)


# =============================================================================
# Définitions des couches
# =============================================================================
# --- Communes aux deux réseaux ----------------------------------------------
POI_PEDESTRIAN = {
    "fontaine": {"queries": [({"amenity": ["drinking_water", "fountain"]}, POINT)],
                 "keep_cols": ["amenity", "name", "operator", "access"]},
    "banc": {"queries": [({"amenity": "bench"}, POINT)],
             "keep_cols": ["amenity", "backrest", "covered"]},
    "toilette": {"queries": [({"amenity": "toilets"}, POINT)],
                 "keep_cols": ["amenity", "access", "wheelchair", "fee", "opening_hours"]},
}

POI_AMENITES = {
    "amenite": {"queries": [({"amenity": TRUE}, POINT)],
                "keep_cols": ["amenity", "name", "operator", "access"]},
}

OSM_NODE_FEATURES = {
    "crossing": {"queries": [({"crossing": TRUE}, POINT)],
                 "keep_cols": ["crossing", "crossing:markings", "crossing:signals"]},
    "traffic_signals": {"queries": [({"highway": "traffic_signals"}, POINT)],
                        "keep_cols": ["highway", "button_operated", "tactile_paving"]},
    "barrier": {"queries": [({"barrier": TRUE}, POINT)],
                "keep_cols": ["barrier", "access", "bicycle", "wheelchair"]},
    "traffic_calming_point": {"queries": [({"traffic_calming": TRUE}, POINT)],
                              "keep_cols": ["traffic_calming"]},
}

POI_TP = {
    "transport_public": {
        "queries": [({
            "highway": ["bus_stop"],
            "railway": ["station", "halt", "tram_stop"],
            "amenity": ["bus_station"],
            "public_transport": ["station"],
        }, POINT_OR_POLY)],
        "keep_cols": ["highway", "railway", "amenity", "public_transport", "name", "operator",
                      "network", "ref", "wheelchair", "shelter", "bench"],
        "to_point": True,
    },
}

# Eau, même définition pour les deux réseaux (Max, 2026-12-21) : lignes hydrographiques
# (rivières, ruisseaux, canaux, fossés) + surfaces d'eau, dans une même couche
LAC_COURS_DEAU = {
    "queries": [
        ({"waterway": ["river", "stream", "canal", "ditch", "flowline"]}, LINE),
        ({"natural": ["water"],
          "water": ["river", "lake", "pond", "reservoir", "lagoon"],
          "waterway": ["riverbank"]}, POLY),
    ],
    "keep_cols": ["natural", "water", "name", "waterway"],
}

CANOPEE = {"queries": [({"landuse": ["forest"], "natural": ["wood"]}, POLY)],
           "keep_cols": ["landuse", "natural", "name"]}

# --- Marche -------------------------------------------------------------------
WALK_CHEMIN_HW = ["path", "track"]

WALK_LINE_LAYERS = {
    "chemin": {"queries": [({"highway": WALK_CHEMIN_HW}, LINE)],
               "keep_cols": ["highway", "tracktype", "surface"]},
    "eclairage": {"queries": [({"lit": TRUE}, LINE)], "keep_cols": ["lit"]},
    # pente OSM indicative ; la pente fiable vient du MNT (1_1, lib/attributes/pente.py)
    "topographie_osm": {"queries": [({"incline": TRUE}, LINE)], "keep_cols": ["incline"]},
}

WALK_POLY_LAYERS = {
    "canopee": CANOPEE,
    "espaces_ouverts": {
        "queries": [({
            "leisure": ["park", "playground"],
            "landuse": ["recreation_ground"],
            "amenity": ["grave_yard"],
            "place": ["islet", "square"],
        }, POLY)],
        "keep_cols": ["leisure", "landuse", "amenity", "name", "access", "operator", "ownership"],
    },
    "zone_pietonne_area": {
        "queries": [({"highway": ["pedestrian"], "area:highway": ["pedestrian"]}, POLY)],
        "keep_cols": ["highway", "area", "area:highway", "name", "access"],
    },
    "lac_cours_deau": LAC_COURS_DEAU,
}

# Couches filtrées dans walk_edges_graph (0_1_walk), sans requête OSM
WALK_EDGE_LAYERS = {
    "vitesse": {
        "filter": lambda e: (
            col_notna(e, "speed_ctx_kmh")          # vitesse de contexte (0_1_walk)
            | col_notna(e, "maxspeed")
            | col_notna(e, "maxspeed:forward")
            | col_notna(e, "maxspeed:backward")
            | col_notna(e, "zone:maxspeed")
            | col_notna(e, "maxspeed:type")
        ),
        "keep_cols": [
            "speed_ctx_kmh", "walk_class",
            "adj_osm_id", "adj_highway", "adj_speed_kmh", "adj_dist_m",
            "highway", "maxspeed", "maxspeed:forward", "maxspeed:backward",
            "zone:maxspeed", "maxspeed:type", "traffic_calming", "living_street", "name",
        ],
    },
    "zone_pietonne_edge": {
        "filter": lambda e: col_eq(e, "highway", "pedestrian") | col_eq(e, "area:highway", "pedestrian"),
        "keep_cols": ["highway", "area:highway", "access", "motor_vehicle"],
    },
    "chemin_edge": {
        "filter": lambda e: col_isin(e, "highway", ["footway", "pedestrian", "steps", *WALK_CHEMIN_HW]),
        "keep_cols": ["highway", "footway", "surface", "smoothness", "lit", "incline", "segregated", "tracktype"],
    },
}

# --- Vélo ---------------------------------------------------------------------
POI_VELO = {
    "borne_reparation": {"queries": [({"amenity": "bicycle_repair_station"}, POINT)],
                         "keep_cols": ["amenity", "access"]},
    "stationnement_velo": {"queries": [({"amenity": "bicycle_parking"}, POINT)],
                           "keep_cols": ["amenity", "access", "capacity", "covered", "bicycle_parking"]},
    "location": {"queries": [({"amenity": "bicycle_rental"}, POINT)],
                 "keep_cols": ["amenity", "operator"]},
    "service_velo": {"queries": [({"shop": "bicycle"}, POINT)],
                     "keep_cols": ["shop", "name", "operator", "service:bicycle:repair",
                                   "service:bicycle:sales", "service:bicycle:rental",
                                   "service:bicycle:pump"]},
}

BIKE_LINE_LAYERS = {
    # path + track (la source n'extrayait que track : clé highway écrite deux fois ; corrigé, Max 2026-12-21)
    "chemin": {"queries": [({"highway": ["path", "track"]}, LINE)], "keep_cols": ["highway"]},
    "revetement": {"queries": [({"surface": TRUE}, LINE)], "keep_cols": ["surface"]},
    "etat_chaussee": {"queries": [({"smoothness": TRUE}, LINE)], "keep_cols": ["smoothness"]},
    "eclairage": {"queries": [({"lit": TRUE}, LINE)], "keep_cols": ["lit"]},
    "largeur": {"queries": [({"width": TRUE}, LINE)], "keep_cols": ["width"]},
    "pente": {"queries": [({"incline": TRUE}, LINE)], "keep_cols": ["incline"]},
    "giratoire": {"queries": [({"junction": "roundabout"}, LINE)], "keep_cols": ["junction"]},
}

BIKE_POLY_LAYERS = {
    "canopee": CANOPEE,
    "lac_cours_deau": LAC_COURS_DEAU,
    "espaces_ouverts": {
        "queries": [({
            "leisure": ["park", "playground"],
            "landuse": ["recreation_ground"],
            "amenity": ["grave_yard"],
        }, POLY)],
        "keep_cols": ["leisure", "landuse", "amenity", "name", "access", "operator", "ownership"],
    },
    "landuse_env": {
        "queries": [({"landuse": ["forest", "grass", "meadow", "recreation_ground", "residential",
                                  "cemetery", "allotments", "commercial", "retail", "industrial",
                                  "construction", "railway"]}, POLY)],
        "keep_cols": ["landuse", "name"],
    },
}

CYCLEWAY_TAG_COLS = ["cycleway", "cycleway:left", "cycleway:right", "cycleway:both"]


def filter_piste(gdf) -> pd.Series:
    return (col_isin(gdf, "infra_bike", {"piste_cyclable"})
            | col_eq(gdf, "highway", "cycleway")
            | any_col_contains(gdf, CYCLEWAY_TAG_COLS, {"track", "separated"}))


def filter_bande(gdf) -> pd.Series:
    return (col_isin(gdf, "infra_bike", {"bande_cyclable"})
            | any_col_contains(gdf, CYCLEWAY_TAG_COLS, {"lane", "advisory", "shared"}))


def filter_vitesse(gdf) -> pd.Series:
    return col_notna(gdf, "maxspeed")


# Couches filtrées dans bike_edges_graph (0_1_bike), sans requête OSM
BIKE_EDGE_LAYERS = {
    "piste": {"filter": filter_piste,
              "keep_cols": ["infra_bike", "bike_direction", "source", "highway", *CYCLEWAY_TAG_COLS,
                            "bicycle", "segregated", "oneway", "oneway:bicycle", "name", "maxspeed"]},
    "bande": {"filter": filter_bande,
              "keep_cols": ["infra_bike", "bike_direction", "source", "highway", *CYCLEWAY_TAG_COLS,
                            "bicycle", "oneway", "oneway:bicycle", "name", "maxspeed"]},
    "vitesse": {"filter": filter_vitesse, "keep_cols": ["highway", "maxspeed", "source:maxspeed", "name"]},
}


def layer_specs(network: str) -> dict[str, dict]:
    """Couches du GeoPackage d'attributs OSM d'un réseau, dans l'ordre d'extraction."""
    if network == "walk":
        groups = [POI_PEDESTRIAN, OSM_NODE_FEATURES, POI_AMENITES, WALK_LINE_LAYERS,
                  WALK_POLY_LAYERS, POI_TP, WALK_EDGE_LAYERS]
    elif network == "bike":
        groups = [POI_VELO, POI_PEDESTRIAN, POI_AMENITES, OSM_NODE_FEATURES, POI_TP,
                  BIKE_EDGE_LAYERS, BIKE_LINE_LAYERS, BIKE_POLY_LAYERS]
    else:
        raise ValueError(f"Réseau inconnu : {network!r}")
    specs: dict[str, dict] = {}
    for group in groups:
        specs.update(group)
    return specs


# =============================================================================
# Exécution
# =============================================================================
def load_network_edges(run) -> gpd.GeoDataFrame | None:
    """Arêtes du graphe de 0_1 ({network}_edges_graph dans step-0), parquet puis gpkg / geojson."""
    folder = run.step_dir(0, create=False)
    stem = f"{run.network}_edges_graph"
    for ext in ("parquet", "gpkg", "geojson"):
        path = folder / f"{stem}.{ext}"
        if path.exists():
            gdf = gpd.read_parquet(path) if ext == "parquet" else gpd.read_file(path)
            print(f"{stem}: {len(gdf):,} arêtes ({path.name})")
            return gdf
    print(f"⚠️ {stem} introuvable dans {folder} : lancer d'abord 0_1_{run.network}")
    return None


def build_layer(layer: str, spec: dict, aoi_polygon, run, *, edges: gpd.GeoDataFrame | None = None,
                failures: list | None = None) -> gpd.GeoDataFrame:
    """Construit une couche à partir de sa définition (requêtes OSM ou filtre d'arêtes)."""
    keep = spec["keep_cols"]
    if "filter" in spec:
        if edges is None or edges.empty:
            print(f"⚠️ {layer}: graphe de 0_1 absent, couche ignorée")
            return empty_feature_gdf(keep)
        return keep_columns(edges[spec["filter"](edges)].copy(), keep)

    parts = [extract_osm_features(aoi_polygon, tags, run, geom_types=geom_types, keep_cols=keep,
                                  label=layer, failures=failures)
             for tags, geom_types in spec["queries"]]
    gdf = parts[0] if len(parts) == 1 else gpd.GeoDataFrame(
        pd.concat(parts, ignore_index=True), geometry="geometry", crs=EXPORT_CRS)
    if spec.get("to_point") and not gdf.empty:
        poly_mask = gdf.geometry.type.isin(["Polygon", "MultiPolygon"])
        if poly_mask.any():
            gdf.loc[poly_mask, "geometry"] = gdf.loc[poly_mask].geometry.representative_point()
    return keep_columns(gdf, keep)


def extract_layers(aoi_polygon, run, gpkg_path, *, edges: gpd.GeoDataFrame | None = None,
                   only: list[str] | None = None) -> tuple[pd.DataFrame, list[str]]:
    """Extrait et écrit dans `gpkg_path` toutes les couches du réseau de `run`.

    only : sous-ensemble de couches à (ré)extraire (None = toutes).
    Chaque couche est remplacée une à une ; les autres couches du gpkg restent.
    Retourne (bilan par couche, couches en échec).
    """
    specs = layer_specs(run.network)
    if only is not None:
        unknown = sorted(set(only) - set(specs))
        if unknown:
            raise ValueError(f"Couches inconnues pour {run.network} : {unknown}. Connues : {list(specs)}")
        specs = {k: v for k, v in specs.items() if k in only}

    log: list[dict] = []
    failures: list[str] = []
    t_start = time.perf_counter()
    for i, (layer, spec) in enumerate(specs.items(), 1):
        now = datetime.now().strftime("%H:%M:%S")
        print(f"[{now}] ({i}/{len(specs)}) {layer} …", flush=True)
        t0 = time.perf_counter()
        gdf = build_layer(layer, spec, aoi_polygon, run, edges=edges, failures=failures)
        source = "graphe_0_1" if "filter" in spec else "osm"
        export_layer_gpkg(gdf, gpkg_path, layer, source=source, log=log)
        log[-1]["duree_s"] = round(time.perf_counter() - t0, 1)
    print(f"Terminé en {(time.perf_counter() - t_start) / 60:.1f} min")
    return pd.DataFrame(log), failures


def check_layers(layer_summary: pd.DataFrame, failures: list[str]) -> None:
    """Un run propre ne laisse ni échec ni couche vide."""
    empty = layer_summary.loc[~layer_summary["exported"], "layer"].tolist() if len(layer_summary) else []
    if failures or empty:
        raise RuntimeError(
            f"Échecs OSM : {failures} | couches vides non écrites : {empty}. "
            f"Relancer avec ONLY_LAYERS = {sorted(set(failures) | set(empty))}"
        )
    print("✅ Toutes les couches extraites et écrites.")
