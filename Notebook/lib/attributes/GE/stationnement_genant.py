# stationnement_genant.py
"""Attribut marche `stationnement_genant` (GE) : contraventions pour stationnement gênant les piétons (points), toutes gardées."""
from __future__ import annotations

from lib import attributes_common as ac


def prepare_walk(run, row, ctx):
    gdf = ac.read_source(run, row, ctx)
    gdf = gdf[gdf.geometry.is_valid & ~gdf.geometry.is_empty].copy()
    gdf["filtered"] = 1
    return gdf
