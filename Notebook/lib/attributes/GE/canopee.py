# canopee.py
"""Attribut marche `canopee` (GE) : polygones du modèle numérique de canopée 2023 (SITG SIPV_ICA_MNC_2023), tous gardés."""
from __future__ import annotations

from config import EXPORT_CRS, OPERATION_CRS
from lib import attributes_common as ac

SIMPLIFY_DEG = 0.01     # tolérance de simplification des contours, en degrés (EXPORT_CRS), environ 1 km


def prepare_walk(run, row, ctx):
    gdf = ac.read_source(run, row, ctx)
    gdf = gdf.to_crs(EXPORT_CRS)
    gdf["geometry"] = gdf.geometry.simplify(SIMPLIFY_DEG, preserve_topology=True)
    gdf = gdf.to_crs(OPERATION_CRS)
    gdf["filtered"] = 1
    return gdf
