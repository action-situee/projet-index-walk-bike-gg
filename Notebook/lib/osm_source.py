# osm_source.py
"""Lecture des données OSM : extrait local (défaut) ou API Overpass.

La source se règle dans config.py (`OSM_SOURCE = "local" | "overpass"`), jamais
dans un notebook.

- "local"    : lecture des extraits du territoire (territories.py, clé "osm_files"),
               préparés une fois avec `python tools/prepare_osm_local.py` ;
- "overpass" : téléchargement via l'API Overpass, avec retries et alternance des serveurs.

Deux variantes d'extrait :
- "full"    : tout le fichier OSM nettoyé pour OSMnx (attributs, notebooks 0_2) ;
- "network" : ways highway / public_transport et nœuds utiles au réseau (notebooks 0_1).
"""
from __future__ import annotations

import time
from pathlib import Path

import geopandas as gpd
import osmnx as ox

import config
from config import EXPORT_CRS

try:
    from osmnx._errors import InsufficientResponseError  # requête aboutie mais aucune entité
except ImportError:  # anciennes versions d'OSMnx
    InsufficientResponseError = ()

# --- Paramètres --------------------------------------------------------------
OVERPASS_ENDPOINTS = [
    "https://overpass.kumi.systems/api/interpreter",
    "https://overpass.private.coffee/api",
    "https://overpass-api.de/api",
]
MAX_ATTEMPTS = 4        # tentatives Overpass avant abandon
TIMEOUT_S = 600         # délai d'une requête Overpass (s)
BASE_PAUSE_S = 6.0      # pause avant la 2e tentative, doublée ensuite


def empty_gdf(columns: list[str] | None = None) -> gpd.GeoDataFrame:
    cols = list(dict.fromkeys(["geometry"] + list(columns or [])))
    return gpd.GeoDataFrame(columns=cols, geometry="geometry", crs=EXPORT_CRS)


def local_osm_path(run, variant: str = "full") -> Path:
    """Chemin de l'extrait local du territoire, avec un message clair s'il manque."""
    files = run.territory_config["osm_files"]
    if variant not in files:
        raise ValueError(f"variant={variant!r} inconnu. Valeurs attendues : {list(files)}")
    path = run.osm_path(variant)
    if not path.exists():
        raise FileNotFoundError(
            f"Extrait OSM local introuvable : {path}\n"
            f"Le générer avec :\n"
            f"    python tools/prepare_osm_local.py\n"
            f"ou passer OSM_SOURCE = \"overpass\" dans config.py."
        )
    return path


def _filter_geom_types(gdf: gpd.GeoDataFrame, geometry_types) -> gpd.GeoDataFrame:
    if geometry_types:
        gdf = gdf[gdf.geometry.type.isin(sorted(geometry_types))].copy()
    return gdf


def load_osm_features(polygon, tags: dict, run, geometry_types=None, variant: str = "full") -> gpd.GeoDataFrame:
    """Équivalent local de ox.features_from_polygon(polygon, tags).reset_index().

    Retourne une couche vide si aucune entité ne correspond.
    """
    path = local_osm_path(run, variant)
    try:
        gdf = ox.features_from_xml(path, polygon=polygon, tags=tags).reset_index()
    except InsufficientResponseError:
        return empty_gdf()
    gdf = gpd.GeoDataFrame(gdf, geometry="geometry", crs=EXPORT_CRS)
    return _filter_geom_types(gdf, geometry_types)


def fetch_overpass(polygon, tags: dict, label: str, *, geometry_types=None,
                   max_attempts: int = MAX_ATTEMPTS, timeout_s: int = TIMEOUT_S,
                   base_pause_s: float = BASE_PAUSE_S,
                   endpoints: list[str] | None = None) -> gpd.GeoDataFrame:
    """Téléchargement Overpass avec retries et alternance des serveurs.

    Lève RuntimeError si toutes les tentatives échouent.
    """
    endpoints = endpoints or OVERPASS_ENDPOINTS
    endpoint_attr = "overpass_url" if hasattr(ox.settings, "overpass_url") else "overpass_endpoint"
    previous_endpoint = getattr(ox.settings, endpoint_attr, None)
    previous_timeout = ox.settings.requests_timeout
    last_error = None
    try:
        for attempt in range(1, max_attempts + 1):
            endpoint = endpoints[(attempt - 1) % len(endpoints)]
            setattr(ox.settings, endpoint_attr, endpoint)
            ox.settings.requests_timeout = timeout_s
            try:
                gdf = ox.features_from_polygon(polygon, tags).reset_index()
            except InsufficientResponseError:
                return empty_gdf()
            except Exception as exc:
                last_error = exc
                print(f"[{label}] tentative {attempt}/{max_attempts} échouée sur {endpoint}: {type(exc).__name__}")
                if attempt < max_attempts:
                    time.sleep(base_pause_s * 2 ** (attempt - 1))
                continue
            gdf = gpd.GeoDataFrame(gdf, geometry="geometry", crs=EXPORT_CRS)
            return _filter_geom_types(gdf, geometry_types)
        raise RuntimeError(f"Échec OSM pour '{label}' après {max_attempts} tentatives") from last_error
    finally:
        if previous_endpoint is not None:
            setattr(ox.settings, endpoint_attr, previous_endpoint)
        ox.settings.requests_timeout = previous_timeout


def fetch_osm_features(polygon, tags: dict, label: str, run, *, variant: str = "full",
                       geometry_types=None, raise_on_failure: bool = True,
                       **overpass_kwargs) -> gpd.GeoDataFrame:
    """Point d'entrée unique : extrait local ou Overpass selon config.OSM_SOURCE.

    variant : extrait local à lire ("full" pour 0_2, "network" pour 0_1) ; ignoré en Overpass.
    raise_on_failure=False : couche vide au lieu d'une RuntimeError.
    """
    try:
        if config.OSM_SOURCE == "local":
            try:
                return load_osm_features(polygon, tags, run, geometry_types, variant=variant)
            except FileNotFoundError:
                raise
            except Exception as exc:
                raise RuntimeError(f"Lecture locale échouée pour '{label}' : {type(exc).__name__}: {exc}") from exc
        if config.OSM_SOURCE == "overpass":
            return fetch_overpass(polygon, tags, label, geometry_types=geometry_types, **overpass_kwargs)
        raise ValueError(f"OSM_SOURCE inconnu dans config.py : {config.OSM_SOURCE!r} (\"local\" | \"overpass\")")
    except RuntimeError as exc:
        if raise_on_failure:
            raise
        print(f"[{label}] {exc} : couche vide retournée.")
        return empty_gdf()
