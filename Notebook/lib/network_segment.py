# network_segment.py
"""Découpage du réseau en segments de longueur fixe (notebooks 1_0_walk et 1_0_bike).

Entrée  : step-0/{network}_edges_graph (graphe de 0_1)
Sortie  : step-1/step1_all_segments (parquet + gpkg), une ligne par segment, segment_id unique.
"""
from __future__ import annotations

import ast
from collections import defaultdict

import geopandas as gpd
import numpy as np
import pandas as pd
from shapely.geometry import LineString, MultiLineString
from shapely.ops import substring

from config import EXPORT_CRS, OPERATION_CRS

# --- Paramètres --------------------------------------------------------------
SEGMENT_LENGTH_M = 50.0                 # longueur max d'un segment
SEGMENTS_STEM = "step1_all_segments"    # nom des fichiers de sortie dans step-1
SEGMENT_FORMATS = ("gpkg", "parquet")


def load_edges(run) -> gpd.GeoDataFrame:
    """Arêtes du graphe de 0_1 du réseau de `run`, en CRS métrique."""
    from lib.osm_extract import load_network_edges

    edges = load_network_edges(run)
    if edges is None:
        raise FileNotFoundError(f"{run.network}_edges_graph absent de {run.step_dir(0, create=False)} : lancer 0_1_{run.network}")
    if edges.crs is None:
        raise ValueError(f"{run.network}_edges_graph n'a pas de CRS")
    return edges.to_crs(OPERATION_CRS)


def to_osmid_list(x) -> list:
    """osmid en liste (liste, tableau numpy ou liste écrite en texte)."""
    if isinstance(x, (list, np.ndarray)):
        return list(x)
    if isinstance(x, str):
        try:
            val = ast.literal_eval(x)
            return list(val) if isinstance(val, (list, np.ndarray)) else [val]
        except Exception:
            return [x]
    return [x]


def explode_osmid(net: gpd.GeoDataFrame) -> gpd.GeoDataFrame:
    """Une ligne par osmid quand une arête en porte plusieurs (sans effet sans colonne osmid)."""
    if "osmid" not in net.columns:
        return net
    net = net.copy()
    net["osmid"] = net["osmid"].apply(to_osmid_list)
    return net.explode("osmid").reset_index(drop=True)


def split_linestring(geom, segment_length: float = SEGMENT_LENGTH_M) -> list:
    """Découpe une LineString en morceaux de segment_length (le dernier plus court)."""
    if geom.length <= segment_length:
        return [geom]
    segments, start = [], 0.0
    while start < geom.length:
        end = min(start + segment_length, geom.length)
        segments.append(substring(geom, start, end))
        start = end
    return segments


def split_row(row, segment_length: float = SEGMENT_LENGTH_M) -> list:
    geom = row.geometry
    if geom.is_empty:
        return []
    if isinstance(geom, LineString):
        segments = split_linestring(geom, segment_length)
    elif isinstance(geom, MultiLineString):
        segments = [s for part in geom.geoms for s in split_linestring(part, segment_length)]
    else:
        return []
    out = []
    for seg in segments:
        new_row = row.copy()
        new_row.geometry = seg
        new_row["length"] = seg.length
        out.append(new_row)
    return out


def add_segment_ids(segments: gpd.GeoDataFrame) -> gpd.GeoDataFrame:
    """segment_id = osmid_NNN (compteur par osmid), ou numéro de ligne sur 6 chiffres sans osmid."""
    segments = segments.copy()
    if "osmid" in segments.columns:
        counters = defaultdict(int)
        ids = []
        for osm in segments["osmid"].astype(str):
            counters[osm] += 1
            ids.append(f"{osm}_{str(counters[osm]).zfill(3)}")
        segments["segment_id"] = ids
    else:
        segments["segment_id"] = segments.index.astype(str).str.zfill(6)
    return segments


def segment_network(net: gpd.GeoDataFrame, segment_length: float = SEGMENT_LENGTH_M) -> gpd.GeoDataFrame:
    """Arêtes -> segments de segment_length au plus, avec length et segment_id."""
    from tqdm import tqdm

    net = explode_osmid(net.set_geometry("geometry"))
    rows = []
    for _, row in tqdm(net.iterrows(), total=len(net), desc="Découpage"):
        rows.extend(split_row(row, segment_length))
    segments = gpd.GeoDataFrame(rows, crs=net.crs).reset_index(drop=True)
    segments = add_segment_ids(segments)
    if not segments["segment_id"].is_unique:
        print("⚠️ segment_id non unique")
    print(f"{len(net):,} arêtes -> {len(segments):,} segments (≤ {segment_length:g} m)")
    return segments


def export_segments(segments: gpd.GeoDataFrame, run) -> None:
    """step-1/step1_all_segments.{gpkg,parquet} en EXPORT_CRS."""
    out = run.step_dir(1)
    seg = segments.to_crs(EXPORT_CRS)
    if "gpkg" in SEGMENT_FORMATS:
        seg.to_file(out / f"{SEGMENTS_STEM}.gpkg", driver="GPKG")
    if "parquet" in SEGMENT_FORMATS:
        seg.to_parquet(out / f"{SEGMENTS_STEM}.parquet")
    print(f"Segments enregistrés dans {out}")


def load_segments(run) -> gpd.GeoDataFrame:
    """Segments de 1_0 (step-1/step1_all_segments.parquet), en CRS métrique."""
    path = run.step_dir(1, create=False) / f"{SEGMENTS_STEM}.parquet"
    if not path.exists():
        raise FileNotFoundError(f"{path} absent : lancer 1_0_{run.network}")
    return gpd.read_parquet(path).to_crs(OPERATION_CRS)
