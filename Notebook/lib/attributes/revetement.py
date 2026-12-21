# revetement.py
"""
Attribut vélo `revetement` : classification du revêtement des segments en 5 classes.
Lit les segments (1_0) et l'extrait OSM "network" du territoire (tracktype) ; pas de fichier
dans l'Excel.

Règle par segment, dans cet ordre (le premier tag présent l'emporte) :
  1. tag OSM `surface` explicite ;
  2. sinon `tracktype` (lu dans le .osm, rattaché au segment) ;
  3. sinon type de voie `highway` (classe déduite).

Classes et scores (échelle « écrasée », 10.12.2026) :
  1 lisse                1.0
  2 revêtu irrégulier    0.8
  3 stabilisé            0.6
  4 meuble / cahoteux    0.3
  5 naturel / difficile  0.0
"""
from __future__ import annotations

import os
import xml.etree.ElementTree as ET

import numpy as np
import pandas as pd
import geopandas as gpd
from shapely.geometry import LineString

from config import OPERATION_CRS

# Paramètres
MATCH_BUFFER_M = 1.5   # distance max segment -> way OSM pour rattacher le tracktype

CLASSE_LABEL = {1: "lisse", 2: "revêtu irrégulier", 3: "stabilisé", 4: "meuble / cahoteux", 5: "naturel / difficile"}
CLASSE_SCORE = {1: 1.0, 2: 0.8, 3: 0.6, 4: 0.3, 5: 0.0}

# 1) surface -> classe
SURFACE_CLASSE = {
    1: ["asphalt", "concrete", "paved", "chipseal", "metal", "rubber", "tartan", "acrylic", "resin"],
    2: ["paving_stones", "concrete:plates", "concrete:lanes", "bricks", "wood"],
    3: ["compacted", "fine_gravel"],
    4: ["gravel", "pebblestone", "unpaved", "sett", "cobblestone", "unhewn_cobblestone",
        "grass_paver", "woodchips", "stone", "stones"],
    5: ["ground", "dirt", "earth", "grass", "mud", "sand", "rock", "clay"],
}
SURFACE_CLASSE = {v: k for k, vals in SURFACE_CLASSE.items() for v in vals}

# 2) tracktype -> classe
TRACKTYPE_CLASSE = {"grade1": 1, "grade2": 3, "grade3": 4, "grade4": 5, "grade5": 5}

# 3) highway -> classe (segments sans surface ni tracktype)
HIGHWAY_CLASSE = {
    **{h: 1 for h in ["primary", "secondary", "tertiary", "primary_link", "secondary_link", "tertiary_link",
                      "trunk", "trunk_link", "residential", "unclassified", "living_street", "cycleway",
                      "service", "busway"]},
    "footway": 2, "pedestrian": 2,
    "path": 4, "track": 4,
    "steps": 5, "bridleway": 5,
}

_LIST = (list, tuple, np.ndarray)


def first_value(v):
    """Listes OSM -> première valeur ; vide / None -> NaN."""
    if isinstance(v, _LIST):
        v = list(v)
        return v[0] if len(v) else np.nan
    if v is None or (isinstance(v, float) and np.isnan(v)):
        return np.nan
    return v


def load_osm_tracktype(osm_path: str, cache_path: str | None = None, force: bool = False) -> gpd.GeoDataFrame:
    """Ways OSM highway=* portant tracktype (deux passes en streaming), mis en cache (parquet).
    Colonnes : osm_id, highway_osm, tracktype, surface_osm, geometry (EPSG:4326)."""
    if cache_path and not force and os.path.exists(cache_path):
        gdf = gpd.read_parquet(cache_path)
        print(f"tracktype (cache) : {len(gdf):,} ways")
        return gdf
    ways, needed = [], set()
    ctx = ET.iterparse(osm_path, events=("start", "end"))
    _, root = next(ctx)
    for ev, el in ctx:
        if ev != "end":
            continue
        if el.tag == "way":
            tags = {t.get("k"): t.get("v") for t in el.findall("tag")}
            if "tracktype" in tags and "highway" in tags:
                refs = [int(nd.get("ref")) for nd in el.findall("nd")]
                if len(refs) >= 2:
                    ways.append((int(el.get("id")), tags["highway"], tags["tracktype"], tags.get("surface"), refs))
                    needed.update(refs)
            root.clear()
        elif el.tag in ("node", "relation"):
            root.clear()
    coords = {}
    ctx = ET.iterparse(osm_path, events=("start", "end"))
    _, root = next(ctx)
    for ev, el in ctx:
        if ev == "start":
            if el.tag == "way":
                break
            continue
        if el.tag == "node":
            i = int(el.get("id"))
            if i in needed:
                coords[i] = (float(el.get("lon")), float(el.get("lat")))
            root.clear()
    recs, geoms = [], []
    for osm_id, hw, tt, surf, refs in ways:
        pts = [coords[r] for r in refs if r in coords]
        if len(pts) >= 2:
            recs.append({"osm_id": osm_id, "highway_osm": hw, "tracktype": tt, "surface_osm": surf})
            geoms.append(LineString(pts))
    gdf = gpd.GeoDataFrame(pd.DataFrame(recs, columns=["osm_id", "highway_osm", "tracktype", "surface_osm"]),
                           geometry=geoms, crs="EPSG:4326")   # colonnes gardées même sans aucun way
    print(f"tracktype extrait : {len(gdf):,} ways")
    if cache_path:
        os.makedirs(os.path.dirname(cache_path), exist_ok=True)
        gdf.to_parquet(cache_path)
    return gdf


def attach_tracktype(segments: gpd.GeoDataFrame, tracktype_ways: gpd.GeoDataFrame,
                     match_buffer_m: float = MATCH_BUFFER_M, crs: str = OPERATION_CRS) -> pd.Series:
    """tracktype du way le plus proche du milieu de chaque segment (à moins de match_buffer_m), sinon NaN."""
    seg = segments.to_crs(crs)
    mid = gpd.GeoDataFrame(geometry=seg.geometry.interpolate(0.5, normalized=True), index=seg.index, crs=crs)
    hit = gpd.sjoin_nearest(mid, tracktype_ways.to_crs(crs)[["tracktype", "geometry"]],
                            how="inner", max_distance=match_buffer_m)
    hit = hit[~hit.index.duplicated()]
    return hit["tracktype"].reindex(segments.index)


def classify_surface(highway: pd.Series, surface: pd.Series, tracktype: pd.Series) -> pd.DataFrame:
    """Classe (1-5), score et source ('surface' | 'tracktype' | 'highway') par segment."""
    hw = highway.map(first_value)
    sf = surface.map(first_value)
    c_sf = sf.map(SURFACE_CLASSE)
    c_tt = tracktype.map(TRACKTYPE_CLASSE)
    c_hw = hw.map(HIGHWAY_CLASSE)
    classe = c_sf.fillna(c_tt).fillna(c_hw)
    source = np.select([c_sf.notna(), c_tt.notna(), c_hw.notna()], ["surface", "tracktype", "highway"], default="aucune")
    out = pd.DataFrame({
        "highway": hw, "surface": sf, "tracktype": tracktype,
        "revetement_classe": classe.astype("Int64"),
        "revetement_label": classe.map(CLASSE_LABEL),
        "revetement_score": classe.map(CLASSE_SCORE).astype(float),
        "revetement_source": source,
    }, index=highway.index)
    return out


# =============================================================================
# Préparation (1_1)
# =============================================================================

TRACKTYPE_CACHE = "osm_tracktype.parquet"     # dans run.cache_dir
NO_SOURCE = True
DEPENDS = ["segments"]


def prepare_bike(run, row, ctx) -> gpd.GeoDataFrame:
    from lib import attributes_common as ac
    seg = ctx.segments
    tt_ways = load_osm_tracktype(str(ac.require(run.osm_path("network"))), str(run.cache_dir / TRACKTYPE_CACHE))
    tracktype = attach_tracktype(seg, tt_ways, match_buffer_m=MATCH_BUFFER_M, crs=OPERATION_CRS)
    out = ac.on_segments(ctx, classify_surface(seg["highway"], seg["surface"], tracktype))
    out["filtered"] = out["revetement_score"].notna().astype(int)
    return out
