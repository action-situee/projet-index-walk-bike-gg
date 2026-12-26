# air.py
"""Attribut `air` (marche et vélo) : raster de NO2 converti en points (centres des pixels), en µmol/m²."""
from __future__ import annotations

from lib import attributes_common as ac

# Tous les pixels sont gardés, marche et vélo : ils sont déjà grands (environ 771 m x 1 111 m).
SCALE = 1e6                          # mol/m² -> µmol/m² (colonne no_2 ; valeur brute dans no_2_raw)


def prepare(run, row, ctx):
    return ac.raster_points(ctx.files[0], "no_2", scale=SCALE, keep_raw="no_2_raw")
