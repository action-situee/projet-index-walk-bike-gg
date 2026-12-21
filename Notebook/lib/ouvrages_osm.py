# ouvrages_osm.py
"""Ponts et tunnels OSM (ways highway=* avec bridge=* / tunnel=*) de l'extrait "network".

Couche intermédiaire de 1_1 (`ouvrages_osm`), partagée par plusieurs attributs :
pente (correction des altitudes, vélo), interaction_tram (croisements sur ouvrage écartés)
et coupure (tunnels). Un seul cache par territoire dans run.cache_dir.
"""
from __future__ import annotations

import os
import xml.etree.ElementTree as ET

import geopandas as gpd
import pandas as pd
from shapely.geometry import LineString

# --- Paramètres ------------------------------------------------------------
STRUCTURES_CACHE = "osm_ouvrages_ponts_tunnels.parquet"   # dans run.cache_dir
# Valeurs de bridge=* / tunnel=* exclues : ouvrages au niveau du sol, où le MNT est déjà juste
BRIDGE_EXCLUDE = {"no", "boardwalk", "low_water_crossing"}
TUNNEL_EXCLUDE = {"no", "building_passage", "culvert", "avalanche_protector", "covered", "colonnade"}


def _structure_kind(tags: dict):
    """'pont', 'tunnel' ou None pour un way OSM (seulement les highway=*)."""
    if "highway" not in tags:
        return None
    bridge = tags.get("bridge")
    tunnel = tags.get("tunnel")
    if bridge is not None and bridge not in BRIDGE_EXCLUDE:
        return "pont"
    if tunnel is not None and tunnel not in TUNNEL_EXCLUDE:
        return "tunnel"
    return None


def load_osm_structures(osm_path: str, cache_path: str | None = None, *, force: bool = False,
                        verbose: bool = True) -> gpd.GeoDataFrame:
    """
    Extrait du fichier .osm (XML) les ways highway=* portant bridge=* ou tunnel=*.
    Deux passes en streaming (ways puis nœuds) pour tenir en mémoire.
    Résultat mis en cache (parquet) si cache_path est donné.
    Colonnes : osm_id, ouvrage ('pont'|'tunnel'), valeur (tag), highway, layer, name, geometry (EPSG:4326).
    """
    if cache_path is not None and not force and os.path.exists(cache_path):
        gdf = gpd.read_parquet(cache_path)
        if verbose:
            print(f"Ouvrages OSM lus depuis le cache : {cache_path} ({len(gdf):,} ways)")
        return gdf

    # Passe 1 : ways ponts / tunnels et liste des nœuds nécessaires
    ways, needed = [], set()
    context = ET.iterparse(osm_path, events=("start", "end"))
    _, root = next(context)
    for event, elem in context:
        if event != "end":
            continue
        if elem.tag == "way":
            tags = {t.get("k"): t.get("v") for t in elem.findall("tag")}
            kind = _structure_kind(tags)
            if kind is not None:
                refs = [int(nd.get("ref")) for nd in elem.findall("nd")]
                if len(refs) >= 2:
                    ways.append((int(elem.get("id")), kind,
                                 tags.get("bridge") if kind == "pont" else tags.get("tunnel"),
                                 tags.get("highway"), tags.get("layer"), tags.get("name"), refs))
                    needed.update(refs)
            root.clear()
        elif elem.tag in ("node", "relation"):
            root.clear()

    # Passe 2 : coordonnées des nœuds utiles (les nœuds précèdent les ways dans un .osm)
    coords = {}
    context = ET.iterparse(osm_path, events=("start", "end"))
    _, root = next(context)
    for event, elem in context:
        if event == "start":
            if elem.tag == "way":
                break
            continue
        if elem.tag == "node":
            node_id = int(elem.get("id"))
            if node_id in needed:
                coords[node_id] = (float(elem.get("lon")), float(elem.get("lat")))
            root.clear()

    records, geoms = [], []
    for osm_id, kind, value, highway, layer, name, refs in ways:
        pts = [coords[r] for r in refs if r in coords]
        if len(pts) < 2:
            continue
        records.append({"osm_id": osm_id, "ouvrage": kind, "valeur": value,
                        "highway": highway, "layer": layer, "name": name})
        geoms.append(LineString(pts))
    cols = ["osm_id", "ouvrage", "valeur", "highway", "layer", "name"]
    gdf = gpd.GeoDataFrame(pd.DataFrame(records, columns=cols), geometry=geoms, crs="EPSG:4326")

    if verbose:
        print(f"Ouvrages OSM extraits : {len(gdf):,} ways "
              f"({gdf['ouvrage'].value_counts().to_dict()})")
    if cache_path is not None:
        os.makedirs(os.path.dirname(cache_path) or ".", exist_ok=True)
        gdf.to_parquet(cache_path)
        if verbose:
            print(f"Cache écrit : {cache_path}")
    return gdf


def load_run_structures(run, *, force: bool = False) -> gpd.GeoDataFrame:
    """Ponts / tunnels OSM de l'extrait "network" du territoire, avec cache dans run.cache_dir."""
    return load_osm_structures(str(run.osm_path("network")), str(run.cache_dir / STRUCTURES_CACHE), force=force)
