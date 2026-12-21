# zone_apaisee.py
"""Attribut marche `zone_apaisee` : tronçons de step-1/vitesse_edges à vitesse apaisée."""
from __future__ import annotations

from lib import attributes_common as ac

SPEED_KMH = (5, 30)        # gardé si 5 < speed_kph < 30
DEPENDS = ["vitesse_edges"]
NO_SOURCE = True   # lu depuis la couche vitesse_edges de ce run, pas depuis l'Excel


def prepare_walk(run, row, ctx):
    gdf = ac.clean(ctx.get("vitesse_edges").copy())
    lo, hi = SPEED_KMH
    gdf["filtered"] = ((gdf["speed_kph"] > lo) & (gdf["speed_kph"] < hi)).astype(int)
    return gdf
