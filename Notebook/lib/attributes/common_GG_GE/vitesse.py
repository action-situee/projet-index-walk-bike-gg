# vitesse.py
"""Attribut marche `vitesse` : vitesse motorisée par tronçon (step-1/vitesse_edges, règles dans lib/speed.py), lue telle quelle."""
from __future__ import annotations

from lib import attributes_common as ac

DEPENDS = ["vitesse_edges"]   # recalculée par prepare_all avant cet attribut si elle manque
NO_SOURCE = True              # lu depuis la couche vitesse_edges de ce run, pas depuis l'Excel


def prepare_walk(run, row, ctx):
    gdf = ac.clean(ctx.get("vitesse_edges").copy())
    gdf["filtered"] = 1
    return gdf
