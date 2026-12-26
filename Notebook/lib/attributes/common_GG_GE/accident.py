# accident.py
"""Attribut `accident` (marche et vélo) : points d'accidents, tous gardés."""
from __future__ import annotations

from lib import attributes_common as ac

ENCODING = "latin1"   # encodage des shapefiles d'accidents (ignoré pour gpkg / parquet)


def prepare(run, row, ctx):
    return ac.generic(run, row, ctx, encoding=ENCODING)
