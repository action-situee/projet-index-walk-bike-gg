# network_build.py
"""Construction des réseaux de l'étape 0 (notebooks 0_1_walk et 0_1_bike) : partie commune.

Téléchargement des ways OSM, nettoyage géométrique, découpage aux intersections,
graphe OSMnx, enrichissement des nœuds et exports. Les règles propres à chaque
réseau sont dans osm_classify_walk.py et osm_classify_bike.py.
"""
from __future__ import annotations

import re
from pathlib import Path

import geopandas as gpd
import networkx as nx
import numpy as np
import osmnx as ox
import pandas as pd
from shapely.geometry import MultiPoint, Point
from shapely.ops import split

from config import EXPORT_CRS, OPERATION_CRS
from lib.geo_utils import explode_lines, simplify_gdf, to_metric_crs
from lib.io_utils import export_gdf
from lib.osm_source import fetch_osm_features

# --- Paramètres --------------------------------------------------------------
TAGS_WAYS = {"highway": True}          # téléchargement large : toutes les ways highway=*
TAGS_NODES = {"highway": "crossing"}   # nœuds de traversée exportés tels quels

SIMPLIFY_TOL_M = 0.0                   # simplification des lignes (0 = off)
DEDUPLICATE_BY_GEOMETRY = True         # retire les lignes à géométrie identique
MIN_SEG_LEN_M = 1.0                    # segments plus courts écartés après découpage
SNAP_PRECISION_M = 0.5                 # grille d'accrochage des extrémités en nœuds

ENABLE_ENRICHMENTS = True              # attributs OSM des nœuds (et surface des arêtes vélo)
NODE_SNAP_M = 20.0                     # rayon d'association nœud de graphe -> nœud OSM
OSM_NODE_TAGS = {"crossing": True, "traffic_signals": True, "barrier": True,
                 "traffic_calming": True, "public_transport": True}
NODE_ATTR_COLS = ["crossing", "traffic_signals", "barrier", "traffic_calming"]

EXPORT_SEGMENTED = False               # *_edges_segmented (lu par aucune étape aval)
EXPORT_GRAPHML = False                 # *_graph.graphml (lu par aucune étape aval)


# --- Téléchargement ----------------------------------------------------------
def download_ways(aoi_polygon, run) -> gpd.GeoDataFrame:
    """Toutes les ways highway=* de l'AOI, éclatées, avec un identifiant stable osm_id."""
    ways_raw = fetch_osm_features(aoi_polygon, TAGS_WAYS, "ways/highway", run, variant="network",
                                  geometry_types={"LineString", "MultiLineString"},
                                  max_attempts=4, timeout_s=300)
    ways_raw = explode_lines(ways_raw)
    ways_raw["osm_id"] = ways_raw["element"].astype(str) + "/" + ways_raw["id"].astype(str)
    return ways_raw


def download_crossing_nodes(aoi_polygon, run) -> gpd.GeoDataFrame:
    """Nœuds highway=crossing (couche vide si le téléchargement échoue)."""
    return fetch_osm_features(aoi_polygon, TAGS_NODES, "nodes/crossing", run, variant="network",
                              geometry_types={"Point"}, raise_on_failure=False,
                              max_attempts=3, timeout_s=240)


# --- Tags ----------------------------------------------------------------------
def first_value(v):
    """Première valeur d'un tag qui peut être une liste ; None pour une valeur manquante."""
    if isinstance(v, (list, tuple, set)):
        v = next(iter(v), None)
    if v is None or (isinstance(v, float) and np.isnan(v)):
        return None
    return v


def parse_maxspeed_kmh(v) -> float | None:
    """Vitesse en km/h depuis un tag maxspeed ("50", "30;50", "CH:zone30"...)."""
    v = first_value(v)
    if v is None:
        return None
    s = str(v).lower().strip().replace("km/h", "").replace("kph", "").strip()
    if s in {"none", "signals", "variable"}:
        return None
    if ";" in s:
        s = s.split(";")[0].strip()
    m = re.search(r"(\d+(?:\.\d+)?)", s)
    if not m:
        return None
    try:
        return float(m.group(1))
    except Exception:
        return None


SPEED_TAGS = ["maxspeed", "zone:maxspeed", "maxspeed:type"]


def speed_kmh(row, speed_cols=SPEED_TAGS, prefix: str = "") -> float | None:
    """maxspeed explicite d'abord, puis l'encodage de zone (ex. "CH:zone30" -> 30)."""
    for c in speed_cols:
        v = parse_maxspeed_kmh(row.get(prefix + c))
        if v is not None:
            return v
    return None


# --- Nettoyage géométrique ------------------------------------------------------
def to_metric_lines(edges: gpd.GeoDataFrame, simplify_tol_m: float = SIMPLIFY_TOL_M) -> gpd.GeoDataFrame:
    """CRS métrique, lignes éclatées, simplification optionnelle, colonne len_m."""
    out = explode_lines(to_metric_crs(edges, OPERATION_CRS))
    out = simplify_gdf(out, simplify_tol_m, OPERATION_CRS)
    out["len_m"] = out.length
    return out


def deduplicate_geometries(gdf: gpd.GeoDataFrame, enabled: bool = DEDUPLICATE_BY_GEOMETRY) -> gpd.GeoDataFrame:
    if not enabled:
        return gdf
    out = gdf.copy()
    out["__wkb"] = out.geometry.to_wkb()
    return out.drop_duplicates(subset="__wkb").drop(columns="__wkb")


# --- Découpage aux intersections --------------------------------------------------
def _iter_intersection_points(geom):
    """Points d'une géométrie d'intersection (les superpositions linéaires sont ignorées)."""
    if geom is None or geom.is_empty:
        return []
    gt = geom.geom_type
    if gt == "Point":
        return [geom]
    if gt == "MultiPoint":
        return list(geom.geoms)
    if gt == "GeometryCollection":
        pts = []
        for g in geom.geoms:
            pts.extend(_iter_intersection_points(g))
        return pts
    return []


def split_edges_at_intersections(edges: gpd.GeoDataFrame, crs_metric: str = OPERATION_CRS,
                                 min_seg_len_m: float = MIN_SEG_LEN_M) -> gpd.GeoDataFrame:
    """Découpe toutes les LineString aux intersections géométriques (y compris en T).

    Retourne les arêtes segmentées, attributs dupliqués, colonne edge_id d'origine.
    """
    e = edges.to_crs(crs_metric).copy()
    e = e[e.geometry.notna()].copy()
    e = e[e.geometry.geom_type == "LineString"].copy()
    e = e.reset_index(drop=True)
    e["edge_id"] = np.arange(len(e), dtype=int)
    if e.empty:
        return e

    sidx = e.sindex
    split_pts_by_edge = {i: [] for i in e.index}
    for i, geom_i in zip(e.index, e.geometry):
        for j in sidx.intersection(geom_i.bounds):
            if j <= i:
                continue
            geom_j = e.geometry.iloc[j]
            if not geom_i.intersects(geom_j):
                continue
            pts = _iter_intersection_points(geom_i.intersection(geom_j))
            if pts:
                split_pts_by_edge[i].extend(pts)
                split_pts_by_edge[j].extend(pts)

    out_rows = []
    for idx, row in e.iterrows():
        geom = row.geometry
        pts = split_pts_by_edge.get(idx, [])
        coords = list(geom.coords)
        pts.append(Point(coords[0]))
        pts.append(Point(coords[-1]))
        seen, pts_u = set(), []
        for p in pts:
            if p.wkb not in seen:
                seen.add(p.wkb)
                pts_u.append(p)
        pts = pts_u

        if len(pts) <= 2:
            geoms = [geom]
        else:
            try:
                geoms = list(split(geom, MultiPoint(pts)).geoms)
            except Exception:
                geoms = [geom]

        attrs = row.drop(labels=["geometry"]).to_dict()
        for g in geoms:
            if g is None or g.is_empty or g.length < float(min_seg_len_m):
                continue
            out_rows.append({**attrs, "geometry": g})

    return gpd.GeoDataFrame(out_rows, geometry="geometry", crs=crs_metric).reset_index(drop=True)


# --- Graphe ----------------------------------------------------------------------
def round_xy(x, y, snap_precision_m: float = SNAP_PRECISION_M):
    return (round(x / snap_precision_m) * snap_precision_m,
            round(y / snap_precision_m) * snap_precision_m)


def nodes_from_xy(uniq_xy, crs_metric: str) -> gpd.GeoDataFrame:
    nodes = gpd.GeoDataFrame({"osmid": np.arange(len(uniq_xy), dtype=int)},
                             geometry=[Point(x, y) for (x, y) in uniq_xy], crs=crs_metric)
    nodes["x"] = nodes.geometry.x
    nodes["y"] = nodes.geometry.y
    return nodes.set_index("osmid", drop=True)


def index_edges(e: gpd.GeoDataFrame) -> gpd.GeoDataFrame:
    """Retire les boucles, numérote les arêtes parallèles et indexe par (u, v, key)."""
    e = e[e["u"] != e["v"]].copy()
    e["_key"] = e.groupby(["u", "v"]).cumcount()
    edges_gdf = e.set_index(["u", "v", "_key"], drop=True)
    edges_gdf.index = edges_gdf.index.set_names(["u", "v", "key"])
    if not edges_gdf.index.is_unique:
        raise ValueError("edges index (u,v,key) not unique, check snapping or duplicates")
    return edges_gdf


def build_osmnx_graph_from_segmented_edges(edges_seg: gpd.GeoDataFrame, crs_metric: str = OPERATION_CRS,
                                           snap_precision_m: float = SNAP_PRECISION_M,
                                           directed: bool = False):
    """Graphe OSMnx (non orienté par défaut) : nœuds = extrémités accrochées à la grille.

    Retourne (G, nodes_gdf, edges_gdf).
    """
    e = edges_seg.to_crs(crs_metric).copy()
    e = e[e.geometry.notna()].copy()
    e = e[e.geometry.geom_type == "LineString"].copy().reset_index(drop=True)

    u_xy, v_xy = [], []
    for geom in e.geometry:
        coords = list(geom.coords)
        u_xy.append(round_xy(*coords[0], snap_precision_m))
        v_xy.append(round_xy(*coords[-1], snap_precision_m))

    uniq_xy = pd.Index(pd.unique(pd.Index(u_xy + v_xy)))
    nodes = nodes_from_xy(uniq_xy, crs_metric)
    if not nodes.index.is_unique:
        raise ValueError("nodes index not unique after snapping")
    xy_to_id = {xy: int(i) for i, xy in enumerate(uniq_xy)}

    e["u"] = [xy_to_id[xy] for xy in u_xy]
    e["v"] = [xy_to_id[xy] for xy in v_xy]
    e["length"] = e.geometry.length
    edges_gdf = index_edges(e)

    G = ox.graph_from_gdfs(nodes, edges_gdf)
    if not directed:
        G = nx.MultiGraph(G)
    return G, nodes, edges_gdf.reset_index()


# --- Enrichissements ---------------------------------------------------------------
def enrich_nodes_with_osm_attributes(nodes_gdf: gpd.GeoDataFrame, aoi_polygon, run,
                                     snap_distance: float = NODE_SNAP_M) -> gpd.GeoDataFrame:
    """Copie sur chaque nœud de graphe les tags du nœud OSM le plus proche (≤ snap_distance)."""
    try:
        osm_nodes = fetch_osm_features(aoi_polygon, OSM_NODE_TAGS, "nodes/attributs", run,
                                       variant="network", geometry_types={"Point"})
    except Exception:
        print("Aucun nœud OSM avec attributs trouvé")
        return nodes_gdf
    if osm_nodes.empty:
        return nodes_gdf

    nodes_metric = to_metric_crs(nodes_gdf, OPERATION_CRS)
    osm_nodes_metric = to_metric_crs(osm_nodes, OPERATION_CRS)
    nodes_enriched = nodes_gdf.copy()
    for col in NODE_ATTR_COLS:
        nodes_enriched[col] = None

    sindex = osm_nodes_metric.sindex
    for idx, node in nodes_metric.iterrows():
        candidates = list(sindex.intersection(node.geometry.buffer(snap_distance).bounds))
        if not candidates:
            continue
        nearby = osm_nodes_metric.iloc[candidates]
        dist = nearby.distance(node.geometry)
        nearby = nearby[dist <= snap_distance]
        if nearby.empty:
            continue
        closest = nearby.loc[nearby.distance(node.geometry).idxmin()]
        for col in NODE_ATTR_COLS:
            if col in closest and pd.notna(closest[col]):
                nodes_enriched.loc[idx, col] = str(closest[col])
    return nodes_enriched


# --- Exports -------------------------------------------------------------------------
def export_network(run, *, edges_graph, nodes_graph, edges_segmented=None, crossing_nodes=None,
                   graph=None, export_formats=None) -> Path:
    """Écrit les sorties de 0_1 dans Data/output/{network}/{T}/step-0.

    {network}_edges_graph, {network}_nodes_graph, crossing_nodes (si fourni) ;
    {network}_edges_segmented et {network}_graph.graphml selon EXPORT_SEGMENTED / EXPORT_GRAPHML.
    """
    import config

    formats = export_formats or config.EXPORT_FORMATS
    out = run.step_dir(0)
    n = run.network
    export_gdf(edges_graph, f"{n}_edges_graph", formats, out, EXPORT_CRS)
    # osmid des nœuds sorti de l'index : sinon le parquet (index=False) le perd
    nodes_out = nodes_graph.reset_index() if nodes_graph.index.name else nodes_graph
    export_gdf(nodes_out, f"{n}_nodes_graph", formats, out, EXPORT_CRS)
    if crossing_nodes is not None and len(crossing_nodes) > 0:
        export_gdf(crossing_nodes, "crossing_nodes", formats, out, EXPORT_CRS)
    if EXPORT_SEGMENTED and edges_segmented is not None:
        export_gdf(edges_segmented, f"{n}_edges_segmented", formats, out, EXPORT_CRS)
    if EXPORT_GRAPHML and graph is not None:
        ox.save_graphml(graph, filepath=str(out / f"{n}_graph.graphml"))
    print(f"Sorties écrites dans {out}")
    return out
