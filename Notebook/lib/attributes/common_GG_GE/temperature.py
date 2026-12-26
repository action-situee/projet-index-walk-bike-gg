# temperature.py
"""Attribut `temperature` (marche et vélo) : raster de température de surface converti en points (centres des pixels)."""
from __future__ import annotations

from lib import attributes_common as ac

# Une ligne sur 2, une colonne sur 3 : les pixels (EPSG:4326) font environ 21 m en x et 30 m en y
# à Genève, soit un point tous les 62 m x 60 m.
GRID_STEP = (2, 3)


def prepare(run, row, ctx):
    return ac.raster_points(ctx.files[0], "temperature", grid_step=GRID_STEP)
