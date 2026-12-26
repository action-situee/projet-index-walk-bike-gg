# largeur_trottoir.py
"""Attribut marche `largeur_trottoir` : classes de largeur converties en score (non disponible pour GG)."""
from __future__ import annotations

from lib import attributes_common as ac

SCORES = {"Très large": 5, "Large": 4, "Moyen": 3, "Etroit": 2, "Très étroit": 1, "Pas de trottoir": 0}


def prepare_walk(run, row, ctx):
    gdf = ac.read_source(run, row, ctx)
    gdf["filtered"] = 1
    gdf["Largeur_score"] = gdf["Largeur"].map(SCORES)
    return gdf
