# temperature.py
"""Attribut `temperature` (marche et vélo) : raster de température de surface converti en points (centres des pixels)."""
from __future__ import annotations

from lib import attributes_common as ac

EVERY_WALK = 10              # marche : un pixel valide sur 10
GRID_STEP_BIKE = (2, 3)      # vélo : une ligne sur 2, une colonne sur 3


def prepare_walk(run, row, ctx):
    return ac.raster_points(ctx.files[0], "temperature", every=EVERY_WALK)


def prepare_bike(run, row, ctx):
    return ac.raster_points(ctx.files[0], "temperature", grid_step=GRID_STEP_BIKE)
