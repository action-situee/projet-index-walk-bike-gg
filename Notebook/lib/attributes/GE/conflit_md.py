# conflit_md.py
"""Attribut marche `conflit_md` (GE) : partage de l'espace sur le réseau piéton de l'OCT (RP_final, colonne Partage_us), en score."""
from __future__ import annotations

from lib import attributes_common as ac

# Plus le score est haut, plus le conflit est fort. « Aucun » et vide : pas de score (NaN).
SCORES = {
    "Trafic motorisé": 4,
    "Mixité vélos - Piste sur trotto": 3,     # texte tronqué dans la source
    "Mixité ayants droit motorisés": 2,
    "Mixité vélos": 1,
    "Mixité vélo": 1,
}


def prepare_walk(run, row, ctx):
    gdf = ac.read_source(run, row, ctx)
    gdf["filtered"] = 1
    gdf["Partage_us_score"] = gdf["Partage_us"].map(SCORES)
    return gdf
