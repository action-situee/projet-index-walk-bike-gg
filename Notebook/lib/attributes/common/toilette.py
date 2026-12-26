# toilette.py
"""Attribut marche `toilette` : couche OSM `toilette` de step-0 (amenity=toilets), lue telle quelle."""
from __future__ import annotations

from lib import attributes_common as ac


def prepare_walk(run, row, ctx):
    return ac.generic(run, row, ctx)
