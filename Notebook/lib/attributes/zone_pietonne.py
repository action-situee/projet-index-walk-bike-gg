# zone_pietonne.py
"""Attribut marche `zone_pietonne` : polygones disjoints, union des lignes highway=pedestrian
bufferisées (couche zone_pietonne_edge) et des aires pedestrian (zone_pietonne_area), lues dans
le gpkg OSM de step-0 (file_name de l'Excel)."""
from __future__ import annotations

import geopandas as gpd
import shapely

from config import OPERATION_CRS
from lib import attributes_common as ac

LINE_LAYER = "zone_pietonne_edge"
AREA_LAYER = "zone_pietonne_area"
LINE_BUFFER_M = 1.0                  # doit être >= buffer_size de l'Excel
EXCLUDED_ACCESS = ["private", "no"]


def _read(path, layer):
    g = gpd.read_file(path, layer=layer).to_crs(OPERATION_CRS)
    if "access" in g.columns:
        g = g[~g["access"].isin(EXCLUDED_ACCESS)]
    return g[g.geometry.notna() & ~g.geometry.is_empty].copy()


def prepare_walk(run, row, ctx):
    path = ac.require(ctx.files[0])
    lines, areas = _read(path, LINE_LAYER), _read(path, AREA_LAYER)
    areas["geometry"] = shapely.make_valid(areas.geometry.values)
    areas = areas.explode(index_parts=False, ignore_index=True)
    areas = areas[areas.geom_type.isin(["Polygon", "MultiPolygon"])]
    merged = shapely.union_all(list(lines.geometry.buffer(LINE_BUFFER_M)) + list(areas.geometry))
    gdf = gpd.GeoDataFrame(geometry=[merged], crs=OPERATION_CRS).explode(index_parts=False, ignore_index=True)
    gdf = gdf[gdf.geom_type == "Polygon"].copy()
    gdf["filtered"] = 1
    print(f"  zone piétonne : {len(gdf):,} polygones, {gdf.area.sum() / 1e4:,.1f} ha")
    return gdf
