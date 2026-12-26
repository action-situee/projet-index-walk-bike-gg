# banc.py
"""Attribut marche `banc` : couche OSM `banc` de step-0 (amenity=bench), lue telle quelle."""
from __future__ import annotations

from lib import attributes_common as ac


def prepare_walk(run, row, ctx):
    return ac.generic(run, row, ctx)
