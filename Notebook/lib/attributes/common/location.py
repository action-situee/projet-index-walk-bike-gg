# location.py
"""Attribut vélo `location` : couche OSM `location` de step-0 (amenity=bicycle_rental), lue telle quelle."""
from __future__ import annotations

from lib import attributes_common as ac


def prepare_bike(run, row, ctx):
    return ac.generic(run, row, ctx)
