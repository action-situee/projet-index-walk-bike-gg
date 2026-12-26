# vitesse_motorisee.py
"""Attribut vélo `vitesse_motorisee` : tronçons de step-1/vitesse_edges, vitesse convertie en score par classes."""
from __future__ import annotations

import numpy as np
import pandas as pd

from lib import attributes_common as ac

BORNES = [-np.inf, 0, 20, 30, 50, 80, np.inf]   # classes de speed_kph, bornes à droite incluses
SCORES = [1.0, 0.9, 0.8, 0.4, 0.1, 0.0]
DEPENDS = ["vitesse_edges"]
NO_SOURCE = True   # lu depuis la couche vitesse_edges de ce run, pas depuis l'Excel


def prepare_bike(run, row, ctx):
    gdf = ac.clean(ctx.get("vitesse_edges").copy())
    gdf["vitesse_score"] = pd.cut(gdf["speed_kph"], bins=BORNES, labels=SCORES, right=True).astype(float)
    gdf["filtered"] = 1
    return gdf
