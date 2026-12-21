# air.py
"""Attribut `air` (marche et vélo) : raster de NO2 converti en points (centres des pixels), en µmol/m²."""
from __future__ import annotations

from lib import attributes_common as ac

EVERY = {"walk": 10, "bike": 1}      # un pixel valide sur N
SCALE = 1e6                          # mol/m² -> µmol/m² (colonne no_2 ; valeur brute dans no_2_raw)


def prepare(run, row, ctx):
    return ac.raster_points(ctx.files[0], "no_2", every=EVERY[run.network], scale=SCALE, keep_raw="no_2_raw")
