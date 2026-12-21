# geo_utils.py
"""Petites opérations géométriques communes (CRS, lignes, angles, périmètre d'étude)."""
from __future__ import annotations

import math
from pathlib import Path

import geopandas as gpd
import numpy as np
from shapely.geometry import LineString
from shapely.ops import unary_union

from config import EXPORT_CRS

# Paramètres
DEFAULT_SOURCE_CRS = "EPSG:4326"   # CRS supposé d'une couche sans CRS (données OSM)


# --- CRS -----------------------------------------------------------------------
def to_crs(gdf: gpd.GeoDataFrame, crs: str) -> gpd.GeoDataFrame:
    """Convertit vers `crs` ; une couche sans CRS est supposée en DEFAULT_SOURCE_CRS."""
    if gdf.crs is None:
        return gdf.set_crs(DEFAULT_SOURCE_CRS).to_crs(crs)
    return gdf.to_crs(crs)


def to_metric_crs(gdf: gpd.GeoDataFrame, metric_crs: str) -> gpd.GeoDataFrame:
    """Convertit vers un CRS métrique pour les calculs de distance."""
    return to_crs(gdf, metric_crs)


def to_export_crs(gdf: gpd.GeoDataFrame, export_crs: str = EXPORT_CRS) -> gpd.GeoDataFrame:
    """Convertit vers le CRS d'export final."""
    return to_crs(gdf, export_crs)


# --- Périmètre d'étude ---------------------------------------------------------
def load_aoi(aoi_mode: str, shapefile_path: Path, geocode_places: list[str]) -> gpd.GeoDataFrame:
    """GeoDataFrame (EXPORT_CRS) contenant le polygone du périmètre d'étude.

    aoi_mode : "shapefile" (run.aoi_path) ou "geocode" (territories.py, clé "places").
    """
    if aoi_mode == "shapefile":
        gdf = gpd.read_file(shapefile_path)
        gdf = gdf.to_crs(EXPORT_CRS) if gdf.crs is not None else gdf.set_crs(EXPORT_CRS)
        geom = unary_union(gdf.geometry.values)
        return gpd.GeoDataFrame({"name": ["aoi"]}, geometry=[geom], crs=EXPORT_CRS)

    if aoi_mode == "geocode":
        import osmnx as ox

        if not geocode_places:
            raise ValueError("AOI géocodée demandée mais aucune commune dans territories.py (clé 'places')")
        polygons = []
        for place in geocode_places:
            place_gdf = ox.geocode_to_gdf(place).to_crs(EXPORT_CRS)
            polygons.append(unary_union(place_gdf.geometry.values))
        geom = unary_union(polygons)
        return gpd.GeoDataFrame({"name": ["aoi"]}, geometry=[geom], crs=EXPORT_CRS)

    raise ValueError(f"AOI_MODE inconnu: {aoi_mode}")


def run_aoi(run) -> gpd.GeoDataFrame:
    """Périmètre d'étude du territoire de `run`, selon config.AOI_MODE."""
    import config

    return load_aoi(config.AOI_MODE, run.aoi_path, run.territory_config.get("places", []))


# --- Lignes --------------------------------------------------------------------
def explode_lines(gdf: gpd.GeoDataFrame) -> gpd.GeoDataFrame:
    """Retire les géométries nulles et éclate les multi-géométries."""
    gdf = gdf[gdf.geometry.notna()].copy()
    return gdf.explode(index_parts=False, ignore_index=True)


def simplify_gdf(gdf: gpd.GeoDataFrame, tol_m: float, metric_crs: str) -> gpd.GeoDataFrame:
    """Simplifie en métrique (tolérance tol_m) puis reprojette dans le CRS d'origine."""
    if tol_m and tol_m > 0:
        original_crs = gdf.crs
        gdf_metric = to_metric_crs(gdf, metric_crs).copy()
        gdf_metric["geometry"] = gdf_metric.geometry.simplify(tol_m, preserve_topology=True)
        return to_crs(gdf_metric, str(original_crs))
    return gdf


def mean_bearing(line: LineString) -> float:
    """Orientation début -> fin d'une LineString, en radians (NaN si indéfinie)."""
    if line is None or line.is_empty:
        return np.nan
    coords = list(line.coords)
    if len(coords) < 2:
        return np.nan
    (x0, y0), (x1, y1) = coords[0][:2], coords[-1][:2]
    dx, dy = x1 - x0, y1 - y0
    if dx == 0 and dy == 0:
        return np.nan
    return math.atan2(dy, dx)


def get_line_parts(geom) -> list:
    """Liste des LineString d'une géométrie (LineString, MultiLineString, GeometryCollection)."""
    if geom is None or geom.is_empty:
        return []
    if geom.geom_type == "LineString":
        return [geom]
    if geom.geom_type == "MultiLineString":
        return list(geom.geoms)
    if geom.geom_type == "GeometryCollection":
        parts = []
        for part in geom.geoms:
            parts.extend(get_line_parts(part))
        return parts
    return []


def segment_angles(geom) -> list[tuple[float, float]]:
    """(angle en degrés modulo 180, longueur) de chaque tronçon élémentaire de la géométrie."""
    segments = []
    for part in get_line_parts(geom):
        coords = list(part.coords)
        for i in range(len(coords) - 1):
            dx = coords[i + 1][0] - coords[i][0]
            dy = coords[i + 1][1] - coords[i][1]
            length = math.sqrt(dx ** 2 + dy ** 2)
            if length == 0:
                continue
            angle = math.degrees(math.atan2(dy, dx)) % 180
            segments.append((angle, length))
    return segments


def angle_diff(a1: float, a2: float) -> float:
    """Écart entre deux orientations (degrés, modulo 180), entre 0 et 90."""
    diff = abs(a1 - a2) % 180
    return min(diff, 180 - diff)
