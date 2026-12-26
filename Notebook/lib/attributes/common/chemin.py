# chemin.py
"""Attribut marche `chemin` : couche OSM `chemin` de step-0, filtrée sur le type de voie."""
from __future__ import annotations

from lib import attributes_common as ac

HIGHWAY_KEPT = ["path", "track"]    # retirer "track" pour l'exclure


def prepare_walk(run, row, ctx):
    gdf = ac.read_source(run, row, ctx)
    gdf["chemin_type"] = gdf["highway"].copy()
    return ac.keep_values(gdf, "highway", HIGHWAY_KEPT)
