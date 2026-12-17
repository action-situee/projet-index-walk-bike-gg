# osm_source.py
"""Source des données OSM pour les notebooks de l'étape 0.

- OSM_SOURCE = "local"    : lecture des extraits .osm de Data/input/osm_raw
                            (préparés une fois avec prepare_osm_local.py) ;
- OSM_SOURCE = "overpass" : ancien comportement, téléchargement via l'API Overpass.

Deux variantes d'extrait du Grand Genève :
- "full"    : full.osm, tout le fichier OSM nettoyé pour OSMnx (attributs, 0_2) ;
- "network" : network.osm, ways highway / public_transport et nœuds utiles au réseau (0_1).

Le dossier des extraits peut être changé avec la variable d'environnement OSM_RAW_DIR.
"""
from __future__ import annotations

import os
from pathlib import Path

import geopandas as gpd
import osmnx as ox

try:
    from osmnx._errors import InsufficientResponseError  # aucune entité ne correspond aux tags
except ImportError:  # anciennes versions d'OSMnx
    InsufficientResponseError = ()

OSM_SOURCE = "local"  # "local" | "overpass"

# Data/input/osm_raw, résolu depuis ce fichier (Notebook/Step 0/osm_source.py)
_DEFAULT_OSM_RAW_DIR = Path(__file__).resolve().parents[2] / "Data" / "input" / "osm_raw"
OSM_RAW_DIR = Path(os.environ.get("OSM_RAW_DIR", _DEFAULT_OSM_RAW_DIR))

OSM_LOCAL_FILES = {
    "full":    OSM_RAW_DIR / "full.osm",
    "network": OSM_RAW_DIR / "network.osm",
}


def local_osm_path(variant: str = "full") -> Path:
    """Chemin de l'extrait local, avec un message clair s'il manque."""
    if variant not in OSM_LOCAL_FILES:
        raise ValueError(f"variant={variant!r} inconnu. Valeurs attendues : {list(OSM_LOCAL_FILES)}")
    path = Path(OSM_LOCAL_FILES[variant])
    if not path.exists():
        raise FileNotFoundError(
            f"Extrait OSM local introuvable : {path}\n"
            f"Le générer depuis Notebook/Step 0 avec :\n"
            f"    python prepare_osm_local.py\n"
            f"ou repasser OSM_SOURCE = \"overpass\" dans osm_source.py."
        )
    return path


def load_osm_features(polygon, tags, geometry_types=None, variant="full"):
    """Équivalent local de ox.features_from_polygon(polygon, tags).reset_index().

    Retourne une GeoDataFrame vide (colonne geometry seule) si aucune entité ne correspond.
    """
    path = local_osm_path(variant)
    try:
        gdf = ox.features_from_xml(path, polygon=polygon, tags=tags).reset_index()
    except InsufficientResponseError:
        return gpd.GeoDataFrame(columns=["geometry"], geometry="geometry", crs="EPSG:4326")
    gdf = gpd.GeoDataFrame(gdf, geometry="geometry", crs="EPSG:4326")
    if geometry_types:
        gdf = gdf[gdf.geometry.type.isin(sorted(geometry_types))].copy()
    return gdf
