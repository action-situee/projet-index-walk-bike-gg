# osm_classify_walk.py
"""Réseau marche de l'étape 0 (notebook 0_1_walk) : règles propres à la marche.

Classification des ways, trottoirs proxies, axes des quais, filtre des proxies
redondants, rôle des arêtes et vitesse de la chaussée adjacente.
"""
from __future__ import annotations

import geopandas as gpd
import numpy as np
import pandas as pd
from shapely.geometry import LineString
from shapely.ops import unary_union

from config import EXPORT_CRS, OPERATION_CRS
from lib.geo_utils import to_metric_crs
from lib.network_build import first_value, parse_maxspeed_kmh, speed_kmh
from lib.osm_infra import espace_partage
from lib.osm_source import fetch_osm_features

# --- Paramètres --------------------------------------------------------------
# Options qui changent le réseau (valeurs de la source, commit 1860cd8)
ADD_PLATFORM_EDGES = True          # axes des quais (public_transport=platform, polygones)
ADD_SIDEWALK_PROXY = True          # axes routiers utilisés comme proxy de trottoir
REMOVE_PROXY_NEAR_DEDICATED = True # retire les proxies déjà longés par un cheminement dédié

# highway=track pour la marche :
#   "walk_track" : chemin piéton, classe walk_track (rôle dedicated)
#   "proxy"      : track seulement via le proxy de trottoir
#   "exclude"    : track retiré du réseau piéton
TRACK_WALK_MODE = "walk_track"
TRACK_EXTRA_COLS = ["tracktype", "surface", "smoothness"]   # gardées pour pondérer les track

# Classes OSM
WALK_DEDICATED_HW = {"footway", "pedestrian", "steps", "corridor", "platform"}
WALK_CYCLEWAY_HW = {"cycleway"}      # gardées si explicitement ouvertes aux piétons (tag foot)
WALK_CYCLEWAY_FOOT_VALUES = {"yes", "designated", "permissive"}
WALK_PATHLIKE_HW = {"path"}
WALK_TRACK_HW = {"track"}
WALK_PROXY_ROAD_HW = {               # axes routiers acceptés comme proxy (trottoir ou zone 20)
    "motorway", "trunk", "primary", "secondary", "tertiary",
    "motorway_link", "trunk_link", "primary_link", "secondary_link", "tertiary_link",
    "unclassified", "residential", "living_street", "service",
}
WALK_DEDICATED_CLASSES = {"walk_dedicated", "walk_path", "walk_track"}

# Proxy de trottoir
PROXY_INCLUDE_HIGHWAYS = {"residential", "living_street", "service", "unclassified",
                          "tertiary", "path", "track"}
PROXY_MAXSPEED_KMH = 60            # inclure si maxspeed <= seuil (ou absent)

# Filtre des proxies redondants
PROXY_DUPLICATE_CLASS = "sidewalk_proxy_road_axis"
PROXY_DEDICATED_CLASSES = {"walk_dedicated"}
PROXY_DEDICATED_BUFFER_M = 12.0
PROXY_MIN_COVERED_LEN_M = 20.0
PROXY_MIN_COVERAGE_RATIO = 0.65
PROXY_MIN_DEDICATED_LEN_M = 8.0

# Rôle des arêtes
MOTOR_AXES = {"primary", "secondary", "tertiary", "primary_link", "secondary_link", "tertiary_link"}

# Quais
TRAM_BUS_KEYS = ("tram", "bus", "trolleybus")
TRAIN_KEYS = ("train", "light_rail", "subway")
PLATFORM_MIN_LEN_M = 2.0

# Vitesse de la chaussée adjacente
ROAD_HW = {"motorway", "trunk", "primary", "secondary", "tertiary", "unclassified",
           "residential", "living_street", "service",
           "motorway_link", "trunk_link", "primary_link", "secondary_link", "tertiary_link"}
ADJ_ROAD_MAX_DIST_M = 15.0         # milieu du segment piéton -> chaussée la plus proche

DEDICATED_KEEP_COLS = ["id", "element", "footway", "sidewalk", "name", "maxspeed", "service",
                       "access", "foot", "platform_type", *TRACK_EXTRA_COLS, "espace_partage"]
PROXY_KEEP_COLS = ["id", "element", "sidewalk", "maxspeed", "name", "service", "access", "foot",
                   "espace_partage"]


def proxy_include_highways() -> set[str]:
    if TRACK_WALK_MODE == "exclude":
        return PROXY_INCLUDE_HIGHWAYS - {"track"}
    return set(PROXY_INCLUDE_HIGHWAYS)


# --- Classification ----------------------------------------------------------
def _str_tag(row, key) -> str:
    v = first_value(row.get(key, None))
    return "" if v is None else str(v).lower().strip()


def has_explicit_sidewalk(row) -> bool:
    """sidewalk=yes/both/left/right/separate, ou footway=sidewalk sur l'axe routier."""
    sw = _str_tag(row, "sidewalk")
    if sw == "no":
        return False
    if sw in {"yes", "both", "left", "right", "separate"}:
        return True
    return _str_tag(row, "footway") == "sidewalk"


def is_zone_20(row) -> bool:
    """zone:maxspeed=CH:zone20 ou maxspeed:type=CH:zone20."""
    for key in ("zone:maxspeed", "maxspeed:type"):
        v = first_value(row.get(key, None))
        if v is not None and str(v).strip() == "CH:zone20":
            return True
    return False


def classify_walk(row) -> str:
    hw = str(row.get("highway", "")).lower()
    foot = str(row.get("foot", "")).lower()
    access = str(row.get("access", "")).lower()

    if foot == "no":
        return "exclude"
    if access in {"no", "private"} and foot not in {"yes", "designated", "permissive"}:
        return "exclude"
    if hw in WALK_DEDICATED_HW:
        return "walk_dedicated"
    if hw in WALK_CYCLEWAY_HW and foot in WALK_CYCLEWAY_FOOT_VALUES:
        return "walk_dedicated"      # voie verte, piste ouverte aux piétons
    if hw in WALK_PATHLIKE_HW:
        return "walk_path"
    if hw in WALK_TRACK_HW and TRACK_WALK_MODE == "walk_track":
        return "walk_track"
    if hw in WALK_PROXY_ROAD_HW and has_explicit_sidewalk(row):
        return "walk_proxy_sidewalk"
    if hw in WALK_PROXY_ROAD_HW:
        v = parse_maxspeed_kmh(row.get("maxspeed", None))
        if is_zone_20(row) or (v is not None and v <= 20):
            return "walk_proxy_zone20"
    return "other"


# --- Quais -------------------------------------------------------------------
def platform_axis(poly, min_len_m: float = PLATFORM_MIN_LEN_M):
    """Axe long d'un quai : ligne joignant les milieux des petits côtés du rectangle
    orienté minimal, découpée par le polygone (CRS métrique)."""
    if poly is None or poly.is_empty:
        return None
    rect = poly.minimum_rotated_rectangle
    if rect.geom_type != "Polygon":
        return None
    p = list(rect.exterior.coords)[:4]
    side01 = LineString([p[0], p[1]])
    side12 = LineString([p[1], p[2]])
    if side01.length >= side12.length:
        a = side12.interpolate(0.5, normalized=True)
        b = LineString([p[3], p[0]]).interpolate(0.5, normalized=True)
    else:
        a = side01.interpolate(0.5, normalized=True)
        b = LineString([p[2], p[3]]).interpolate(0.5, normalized=True)
    axis = LineString([a, b]).intersection(poly)
    if axis.is_empty:
        return None
    if axis.geom_type == "MultiLineString":
        axis = max(axis.geoms, key=lambda g: g.length)
    if axis.geom_type != "LineString" or axis.length < min_len_m:
        return None
    return axis


def classify_platform(row) -> str:
    if any(_str_tag(row, k) == "yes" for k in TRAM_BUS_KEYS):
        return "tram_bus"
    if any(_str_tag(row, k) == "yes" for k in TRAIN_KEYS):
        return "train"
    if _str_tag(row, "railway") == "platform":
        return "train"
    return "tram_bus"   # highway=platform, bus_stop ou inconnu -> vitesse adjacente


def platform_edges_from_polygon(aoi_polygon, run) -> gpd.GeoDataFrame:
    """Axes des quais dessinés en polygones (public_transport=platform)."""
    out_cols = ["geometry", "walk_class", "source", "highway", "platform_type", "osm_id"]
    empty = gpd.GeoDataFrame(columns=out_cols, geometry="geometry", crs=EXPORT_CRS)
    try:
        plats = fetch_osm_features(aoi_polygon, {"public_transport": "platform"}, "quais", run,
                                   variant="network")
    except Exception as exc:
        print(f"⚠️ quais non chargés : {type(exc).__name__}: {exc}")
        return empty
    if plats.empty:
        return empty

    plats = gpd.GeoDataFrame(plats, geometry="geometry", crs=EXPORT_CRS)
    if "element" in plats.columns and "id" in plats.columns:
        plats["osm_id"] = plats["element"].astype(str) + "/" + plats["id"].astype(str)
    else:
        plats["osm_id"] = None
    plats = plats[plats.geometry.type.isin(["Polygon", "MultiPolygon"])].copy()
    plats = plats.explode(index_parts=False, ignore_index=True)
    plats["platform_type"] = plats.apply(classify_platform, axis=1)

    plats = to_metric_crs(plats, OPERATION_CRS)
    plats["geometry"] = plats.geometry.apply(platform_axis)
    plats = plats[plats.geometry.notna()].copy()
    plats["walk_class"] = "walk_dedicated"
    plats["highway"] = "platform"
    plats["source"] = "OSM_platform_polygon"
    print("Quais (axes) :", plats["platform_type"].value_counts().to_dict())
    return plats.to_crs(EXPORT_CRS)[out_cols].copy()


# --- Proxy de trottoir ----------------------------------------------------------
def has_sidewalk_tag(v) -> bool:
    v = first_value(v)
    if v is None:
        return False
    return str(v).strip().lower() not in {"", "no", "none", "separate", "separated"}


def sidewalk_proxy_from_roads(ways: gpd.GeoDataFrame) -> gpd.GeoDataFrame:
    """Axes routiers pris comme proxy de trottoir : sidewalk explicite, ou maxspeed <= seuil."""
    roads = ways[ways["highway"].isin(proxy_include_highways())].copy()
    if roads.empty:
        return gpd.GeoDataFrame(columns=["geometry", "walk_class", "source", "osm_id"],
                                geometry="geometry", crs=ways.crs)

    has_sw = roads["sidewalk"].apply(has_sidewalk_tag) if "sidewalk" in roads.columns \
        else pd.Series(False, index=roads.index)
    speed = roads["maxspeed"].apply(parse_maxspeed_kmh) if "maxspeed" in roads.columns \
        else pd.Series(None, index=roads.index, dtype=float)
    speed = pd.to_numeric(speed, errors="coerce")
    if PROXY_MAXSPEED_KMH is not None:
        m_speed = speed.isna() | (speed <= float(PROXY_MAXSPEED_KMH))
    else:
        m_speed = pd.Series(True, index=roads.index)

    roads = roads[has_sw | m_speed].copy()
    roads["walk_class"] = PROXY_DUPLICATE_CLASS
    roads["source"] = "OSM_highway_proxy"
    keep_cols = ["geometry", "walk_class", "source", "highway", "osm_id"]
    keep_cols += [c for c in PROXY_KEEP_COLS if c in roads.columns]
    return roads[keep_cols].copy()


# --- Assemblage ----------------------------------------------------------------
def build_walk_edges(ways_raw: gpd.GeoDataFrame, aoi_polygon, run) -> gpd.GeoDataFrame:
    """Lignes du réseau marche (EPSG:4326) : dédiés + quais + proxies de trottoir."""
    ways = ways_raw.copy()
    ways["walk_class"] = ways.apply(classify_walk, axis=1)
    ways["espace_partage"] = ways.apply(espace_partage, axis=1)   # lu par conflit_md (1_1)

    wd = ways[ways["walk_class"].isin(WALK_DEDICATED_CLASSES)].copy()
    wd["source"] = "OSM_highway_dedicated"
    wd["platform_type"] = None
    m_plat = wd["highway"].eq("platform")
    if m_plat.any():
        wd.loc[m_plat, "platform_type"] = wd[m_plat].apply(classify_platform, axis=1)
    keep_cols = ["geometry", "walk_class", "source", "highway", "osm_id"]
    keep_cols += [c for c in DEDICATED_KEEP_COLS if c in wd.columns]

    parts = [wd[keep_cols]]
    if ADD_PLATFORM_EDGES:
        parts.append(platform_edges_from_polygon(aoi_polygon, run))
    if ADD_SIDEWALK_PROXY:
        parts.append(sidewalk_proxy_from_roads(ways))

    walk_edges = gpd.GeoDataFrame(pd.concat(parts, ignore_index=True), geometry="geometry", crs=EXPORT_CRS)
    walk_edges = walk_edges[walk_edges.geometry.notna()].copy()
    print("Classes marche :", walk_edges["walk_class"].value_counts().to_dict())
    print("Espaces partagés avec les vélos :", walk_edges["espace_partage"].value_counts().to_dict())
    return walk_edges


def assign_walk_role(row) -> str:
    """dedicated | crossing | proxy_primary | proxy_local"""
    wc = str(row.get("walk_class", ""))
    if wc == "crossing_synthetic":
        return "crossing"
    if wc == PROXY_DUPLICATE_CLASS:
        return "proxy_primary" if str(row.get("highway", "")) in MOTOR_AXES else "proxy_local"
    return "dedicated"


def filter_redundant_sidewalk_proxies(
    walk_edges_metric: gpd.GeoDataFrame,
    proxy_class: str = PROXY_DUPLICATE_CLASS,
    dedicated_classes: set[str] = PROXY_DEDICATED_CLASSES,
    buffer_m: float = PROXY_DEDICATED_BUFFER_M,
    min_covered_len_m: float = PROXY_MIN_COVERED_LEN_M,
    min_coverage_ratio: float = PROXY_MIN_COVERAGE_RATIO,
    min_dedicated_len_m: float = PROXY_MIN_DEDICATED_LEN_M,
) -> tuple[gpd.GeoDataFrame, gpd.GeoDataFrame, dict]:
    """Supprime les proxies déjà couverts par des lignes dédiées proches.

    Un proxy est supprimé si sa longueur dans le buffer des dédiés dépasse
    min_covered_len_m et min_coverage_ratio × sa longueur.
    Retourne (arêtes nettoyées, proxies supprimés, bilan).
    """
    edges = walk_edges_metric.copy()
    empty_removed = gpd.GeoDataFrame(columns=edges.columns, geometry="geometry", crs=edges.crs)
    if edges.empty:
        return edges, empty_removed, {"proxy_initial": 0, "proxy_removed": 0, "proxy_kept": 0}

    proxy_mask = edges["walk_class"].eq(proxy_class)
    proxies = edges[proxy_mask].copy()
    dedicated = edges[edges["walk_class"].isin(dedicated_classes)].copy()
    others = edges[~proxy_mask].copy()
    if min_dedicated_len_m and "len_m" in dedicated.columns:
        dedicated = dedicated[dedicated["len_m"] >= float(min_dedicated_len_m)].copy()
    if proxies.empty or dedicated.empty:
        return edges, empty_removed, {"proxy_initial": int(len(proxies)), "proxy_removed": 0,
                                      "proxy_kept": int(len(proxies))}

    sidx = dedicated.sindex
    keep_flags, covered_lengths, coverage_ratios = [], [], []
    for geom in proxies.geometry:
        covered_len = ratio = 0.0
        drop = False
        if geom is not None and not geom.is_empty and geom.length > 0:
            search = geom.buffer(float(buffer_m))
            cand = list(sidx.intersection(search.bounds))
            if cand:
                near = dedicated.iloc[cand]
                near = near[near.distance(geom) <= float(buffer_m)]
                if not near.empty:
                    zone = unary_union(list(near.geometry)).buffer(float(buffer_m))
                    inter = geom.intersection(zone)
                    covered_len = inter.length if not inter.is_empty else 0.0
                    ratio = covered_len / geom.length
                    drop = covered_len >= float(min_covered_len_m) and ratio >= float(min_coverage_ratio)
        keep_flags.append(not drop)
        covered_lengths.append(float(covered_len))
        coverage_ratios.append(float(ratio))

    proxies["proxy_dedicated_covered_len_m"] = covered_lengths
    proxies["proxy_dedicated_coverage_ratio"] = coverage_ratios
    keep = np.array(keep_flags, dtype=bool)
    kept, removed = proxies[keep].copy(), proxies[~keep].copy()
    cleaned = gpd.GeoDataFrame(pd.concat([others, kept], ignore_index=True), geometry="geometry", crs=edges.crs)
    summary = {"proxy_initial": int(len(proxies)), "proxy_removed": int(len(removed)),
               "proxy_kept": int(len(kept)), "buffer_m": float(buffer_m),
               "min_covered_len_m": float(min_covered_len_m), "min_coverage_ratio": float(min_coverage_ratio)}
    return cleaned, removed, summary


def clean_walk_edges(walk_edges: gpd.GeoDataFrame) -> tuple[gpd.GeoDataFrame, gpd.GeoDataFrame]:
    """CRS métrique, walk_role, filtre des proxies redondants, déduplication.

    Retourne (arêtes nettoyées en métrique, proxies supprimés).
    """
    from lib.network_build import deduplicate_geometries, to_metric_lines

    edges = to_metric_lines(walk_edges)
    edges["walk_role"] = edges.apply(assign_walk_role, axis=1)
    removed = gpd.GeoDataFrame(columns=edges.columns, geometry="geometry", crs=edges.crs)
    if REMOVE_PROXY_NEAR_DEDICATED:
        edges, removed, summary = filter_redundant_sidewalk_proxies(edges)
    else:
        n = int(edges["walk_class"].eq(PROXY_DUPLICATE_CLASS).sum())
        summary = {"proxy_initial": n, "proxy_removed": 0, "proxy_kept": n}
    print("Nettoyage proxies redondants :", summary)
    return deduplicate_geometries(edges), removed


# --- Vitesse de contexte ---------------------------------------------------------
ADJ_COLS = ["adj_osm_id", "adj_highway", "adj_speed_kmh", "adj_dist_m", "speed_ctx_kmh"]


def add_adjacent_road_speed(walk_edges_seg: gpd.GeoDataFrame, ways_raw: gpd.GeoDataFrame) -> gpd.GeoDataFrame:
    """speed_ctx_kmh : vitesse du tag propre pour un proxy, sinon celle de la chaussée la plus
    proche (≤ ADJ_ROAD_MAX_DIST_M du milieu du segment), tirée des ways avant tout filtre."""
    speed_cols = [c for c in ["maxspeed", "zone:maxspeed", "maxspeed:type"] if c in ways_raw.columns]
    seg = walk_edges_seg.drop(columns=ADJ_COLS, errors="ignore")

    roads = ways_raw[ways_raw["highway"].isin(ROAD_HW)][["osm_id", "highway", "geometry", *speed_cols]]
    roads = to_metric_crs(roads, OPERATION_CRS)
    roads["adj_speed_kmh"] = roads.apply(lambda r: speed_kmh(r, speed_cols), axis=1)
    roads = roads.rename(columns={"osm_id": "adj_osm_id", "highway": "adj_highway"})[
        ["adj_osm_id", "adj_highway", "adj_speed_kmh", "geometry"]]

    mids = seg[["geometry"]].copy()
    mids["geometry"] = mids.geometry.interpolate(0.5, normalized=True)
    j = gpd.sjoin_nearest(mids, roads, how="left", max_distance=ADJ_ROAD_MAX_DIST_M, distance_col="adj_dist_m")
    j = j[~j.index.duplicated(keep="first")].drop(columns=["index_right", "geometry"])
    seg = seg.join(j)

    own = seg.apply(lambda r: speed_kmh(r, speed_cols), axis=1)
    is_proxy = seg["walk_class"].eq(PROXY_DUPLICATE_CLASS)
    seg["speed_ctx_kmh"] = pd.to_numeric(np.where(is_proxy, own, seg["adj_speed_kmh"]), errors="coerce")
    print(f"Vitesse de contexte renseignée : {seg['speed_ctx_kmh'].notna().mean():.1%} des segments piétons")
    return seg
