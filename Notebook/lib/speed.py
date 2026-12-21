# speed.py
"""Vitesse motorisée par tronçon (notebooks 1_1_walk et 1_1_bike).

Entrée  : step-0/{network}_edges_graph et la tache urbaine du territoire
          (territories.py, clé "urban_footprint")
Sortie  : step-1/vitesse_edges (parquet, gpkg, geojson), colonnes speed_kph et vitesse_type.

Marche (compute_speed_walk) : la route de référence est l'arête elle-même pour un proxy
de trottoir, sinon la chaussée adjacente trouvée en 0_1 (≤ 15 m).
Vélo (compute_speed_bike) : la route de référence est l'arête elle-même.
"""
from __future__ import annotations

import re

import geopandas as gpd
import numpy as np
import pandas as pd

from config import EXPORT_CRS, OPERATION_CRS

# --- Paramètres --------------------------------------------------------------
TACHE_BUFFER_M = 200.0        # dilatation de la tache urbaine (0 = aucune)
SPEED_URBAN_KMH = 50.0        # base : milieu du tronçon dans la tache urbaine
SPEED_RURAL_KMH = 80.0        # base : hors tache urbaine
TYPE_SPEED_KMH = {"living_street": 20.0, "residential": 30.0, "service": 30.0}   # sans tag explicite
TRACK_SPEED_KMH = 10.0        # track : véhicules agricoles
NO_CAR_SPEED_KMH = 0.0        # « pas de voiture », repéré par vitesse_type = "no_car"

# Marche
NO_CAR_OWN_HW = {"pedestrian", "corridor"}   # l'arête est elle-même un espace sans voiture
PROXY_CLASS = "sidewalk_proxy_road_axis"

# Vélo
BIKE_NO_CAR_HW = {"cycleway", "path", "footway", "pedestrian", "bridleway", "steps", "corridor"}
BIKE_SPEED_TAG_COLS = ["maxspeed", "maxspeed:forward", "maxspeed:backward"]   # le plus élevé l'emporte
BIKE_ZONE_TAG_COLS = ["zone:maxspeed", "maxspeed:type", "maxspeed"]
ZONE_WORD_KMH = {"living_street": 20.0, "walk": 5.0, "urban": 50.0, "rural": 80.0,
                 "trunk": 100.0, "motorway": 120.0}

SPEED_STEM = "vitesse_edges"  # nom des fichiers de sortie dans step-1
EXPORT_COLS = ["edge_id", "u", "v", "key", "osm_id", "id", "element", "name",
               "highway", "highway_norm", "walk_class", "ref_highway",
               "adj_osm_id", "adj_highway", "adj_dist_m", "speed_ctx_kmh",
               "maxspeed", "zone:maxspeed", "maxspeed:type", "infra_cyclable",
               "in_tache_urbaine", "speed_kph", "vitesse_type",
               "length", "len_m", "geometry"]

_NUMERIC_RE = re.compile(r"\d+(\.\d+)?")
_ZONE_RE = re.compile(r"zone\s*:?\s*(\d+)", re.IGNORECASE)
_LISTLIKE = (list, tuple, set, np.ndarray)


# --- Entrées -------------------------------------------------------------------
def load_urban_footprint(run, buffer_m: float = TACHE_BUFFER_M) -> gpd.GeoDataFrame:
    """Tache urbaine du territoire, dilatée de buffer_m, en CRS métrique."""
    rel = run.territory_config.get("urban_footprint")
    if not rel:
        raise KeyError(f"Pas de tache urbaine pour {run.territory} dans territories.py (clé 'urban_footprint')")
    tache = gpd.read_file(run.input_path(rel))
    tache["geometry"] = tache.geometry.force_2d().make_valid()
    tache = tache.to_crs(OPERATION_CRS)[["geometry"]]
    if buffer_m > 0:
        tache["geometry"] = tache.geometry.buffer(buffer_m)
    return tache


# --- Tags ------------------------------------------------------------------------
def parse_explicit_maxspeed(v):
    """Nombre seul ('50', 50) -> float ; tout le reste ('walk', 'CH:urban', '30;50'...) -> NaN."""
    if v is None or isinstance(v, _LISTLIKE):
        return np.nan
    if isinstance(v, (int, float, np.integer, np.floating)):
        return float(v) if np.isfinite(v) and v > 0 else np.nan
    s = str(v).strip()
    if _NUMERIC_RE.fullmatch(s):
        x = float(s)
        return x if x > 0 else np.nan
    return np.nan


def normalize_highway(v):
    """Liste OSM (ex. ['tertiary', 'primary']) -> première valeur."""
    if isinstance(v, _LISTLIKE):
        v = list(v)
        return str(v[0]) if len(v) else np.nan
    if v is None or pd.isna(v):
        return np.nan
    return str(v)


def parse_zone_speed(v):
    """Tag de zone OSM -> km/h : 'CH:zone30' -> 30, 'FR:urban' -> 50, 'CH:rural' -> 80 ; sinon NaN."""
    if isinstance(v, _LISTLIKE):
        v = list(v)[0] if len(v) else None
    if v is None or (isinstance(v, float) and np.isnan(v)):
        return np.nan
    s = str(v).strip().lower()
    m = _ZONE_RE.search(s)
    if m:
        return float(m.group(1))
    for word, kmh in ZONE_WORD_KMH.items():
        if s == word or s.endswith(":" + word):
            return kmh
    return np.nan


def _base_speed(df: gpd.GeoDataFrame, tache: gpd.GeoDataFrame):
    """Base 50 / 80 km/h selon que le milieu du tronçon est dans la tache urbaine."""
    mid = gpd.GeoDataFrame(geometry=df.to_crs(OPERATION_CRS).geometry.interpolate(0.5, normalized=True),
                           index=df.index, crs=OPERATION_CRS)
    in_tache = gpd.sjoin(mid, tache, how="inner", predicate="intersects").index.unique()
    df["in_tache_urbaine"] = df.index.isin(in_tache)
    speed = pd.Series(np.where(df["in_tache_urbaine"], SPEED_URBAN_KMH, SPEED_RURAL_KMH),
                      index=df.index, dtype="float64")
    vtype = pd.Series("zone", index=df.index, dtype="object")
    return speed, vtype


# --- Marche ------------------------------------------------------------------------
def compute_speed_walk(edges: gpd.GeoDataFrame, tache: gpd.GeoDataFrame) -> gpd.GeoDataFrame:
    """1) zone 50/80 ; 2) type de la route de référence ; 3) vitesse de contexte de 0_1
    (tag propre du proxy ou chaussée adjacente) ; 4) pas de voiture / track isolé."""
    df = edges.copy()
    if "speed_ctx_kmh" not in df.columns:
        raise ValueError("speed_ctx_kmh absent : relancer 0_1_walk.")
    speed, vtype = _base_speed(df, tache)

    hw = df["highway"].apply(normalize_highway)
    adj_hw = df["adj_highway"].apply(normalize_highway)
    is_proxy = df["walk_class"].eq(PROXY_CLASS)
    has_adj = df["adj_dist_m"].notna()
    ref_hw = hw.where(is_proxy, adj_hw)

    type_speed = ref_hw.map(TYPE_SPEED_KMH)
    m = type_speed.notna()
    speed[m] = type_speed[m]
    vtype[m] = "type_inferred"

    ctx = pd.to_numeric(df["speed_ctx_kmh"], errors="coerce")
    m = ctx.notna() & (ctx > 0)
    speed[m] = ctx[m]
    vtype[m & is_proxy] = "osm_tag"
    vtype[m & ~is_proxy] = "osm_tag_adjacent"

    isolated = ~is_proxy & ~has_adj
    m_track = isolated & hw.eq("track")
    speed[m_track] = TRACK_SPEED_KMH
    vtype[m_track] = "type_inferred"
    m_nocar = hw.isin(NO_CAR_OWN_HW) | (isolated & ~hw.eq("track"))
    speed[m_nocar] = NO_CAR_SPEED_KMH
    vtype[m_nocar] = "no_car"

    df["highway_norm"] = hw
    df["ref_highway"] = ref_hw
    df["speed_kph"] = speed
    df["vitesse_type"] = vtype
    return df


# --- Vélo --------------------------------------------------------------------------
def compute_speed_bike(edges: gpd.GeoDataFrame, tache: gpd.GeoDataFrame) -> gpd.GeoDataFrame:
    """1) zone 50/80 ; 2) type de route, track 10 km/h ; 3) tag de zone OSM ;
    4) maxspeed numérique (le plus élevé des sens) ; 5) voies sans voiture -> 0."""
    df = edges.copy()
    speed, vtype = _base_speed(df, tache)
    hw = df["highway"].apply(normalize_highway)

    type_speed = hw.map(TYPE_SPEED_KMH)
    m = type_speed.notna()
    speed[m] = type_speed[m]
    vtype[m] = "type_inferred"
    m = hw.eq("track")
    speed[m] = TRACK_SPEED_KMH
    vtype[m] = "type_inferred"

    zone = pd.Series(np.nan, index=df.index)
    for c in BIKE_ZONE_TAG_COLS:
        if c in df.columns:
            zone = zone.fillna(df[c].map(parse_zone_speed))
    m = zone.notna()
    speed[m] = zone[m]
    vtype[m] = "osm_zone_tag"

    cols = [c for c in BIKE_SPEED_TAG_COLS if c in df.columns]
    explicit = (df[cols].apply(lambda col: col.map(parse_explicit_maxspeed)).max(axis=1)
                if cols else pd.Series(np.nan, index=df.index))
    m = explicit.notna()
    speed[m] = explicit[m]
    vtype[m] = "osm_tag"

    m = hw.isin(BIKE_NO_CAR_HW)
    speed[m] = NO_CAR_SPEED_KMH
    vtype[m] = "no_car"

    df["highway_norm"] = hw
    df["speed_kph"] = speed
    df["vitesse_type"] = vtype
    return df


def compute_speed(edges: gpd.GeoDataFrame, tache: gpd.GeoDataFrame, network: str) -> gpd.GeoDataFrame:
    if network == "walk":
        return compute_speed_walk(edges, tache)
    if network == "bike":
        return compute_speed_bike(edges, tache)
    raise ValueError(f"Réseau inconnu : {network!r}")


# --- Bilan et export -------------------------------------------------------------------
def speed_summary(df: gpd.GeoDataFrame) -> pd.DataFrame:
    length_m = df.to_crs(OPERATION_CRS).geometry.length
    summary = pd.DataFrame({
        "n_troncons": df.groupby("vitesse_type").size(),
        "longueur_km": length_m.groupby(df["vitesse_type"]).sum() / 1000,
    })
    summary["part_troncons_%"] = 100 * summary["n_troncons"] / summary["n_troncons"].sum()
    summary["part_longueur_%"] = 100 * summary["longueur_km"] / summary["longueur_km"].sum()
    z = df["vitesse_type"] == "zone"
    print(f"Zone : {int((z & df['in_tache_urbaine']).sum())} tronçons à {SPEED_URBAN_KMH:g} km/h, "
          f"{int((z & ~df['in_tache_urbaine']).sum())} à {SPEED_RURAL_KMH:g} km/h")
    print("Classes highway notées par la zone (top 10) :")
    print(df.loc[z, "highway_norm"].value_counts(dropna=False).head(10).to_string())
    return summary.round(1)


def export_speed(df: gpd.GeoDataFrame, run, export_formats=None) -> gpd.GeoDataFrame:
    """step-1/vitesse_edges dans les formats de config.EXPORT_FORMATS."""
    import config
    from lib.io_utils import export_gdf

    out = df[[c for c in EXPORT_COLS if c in df.columns]].copy()
    for c in out.columns.drop("geometry"):
        if out[c].map(lambda x: isinstance(x, _LISTLIKE)).any():
            out[c] = out[c].map(lambda x: ";".join(map(str, x)) if isinstance(x, _LISTLIKE) else x)
    export_gdf(out, SPEED_STEM, export_formats or config.EXPORT_FORMATS, run.step_dir(1), EXPORT_CRS)
    print(f"Vitesse enregistrée dans {run.step_dir(1)} ({SPEED_STEM}) · speed_kph manquant : "
          f"{int(out['speed_kph'].isna().sum())}")
    return out


def load_speed(run) -> pd.DataFrame:
    """Table edge_id -> speed_kph de step-1/vitesse_edges.parquet."""
    path = run.step_dir(1, create=False) / f"{SPEED_STEM}.parquet"
    if not path.exists():
        raise FileNotFoundError(f"{path} absent : lancer la section Vitesse de 1_1_{run.network}")
    return pd.read_parquet(path, columns=["edge_id", "speed_kph"]).drop_duplicates("edge_id")
