# bruit.py
"""Attribut `bruit` (marche et vélo) : raster de classes ORHANE 1 à 7 converti en points (centres des pixels), valeur normalisée 0..1."""
from __future__ import annotations

from lib import attributes_common as ac

VALUE_COLUMN = "bruit_norm"   # = value_column de l'Excel
SAMPLE_STEP = 2      # marche et vélo : un pixel sur 2 en x et en y (pixels carrés de 10 m -> 20 m) ; 1 = tous


def prepare(run, row, ctx):
    return ac.raster_classes_points(ac.require(ctx.files[0]), class_col="bruit_classe",
                                    value_col=VALUE_COLUMN, sample_step=SAMPLE_STEP)
