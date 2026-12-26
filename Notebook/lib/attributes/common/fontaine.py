# fontaine.py
"""Attribut marche `fontaine` : couche OSM `fontaine` de step-0 (amenity=drinking_water|fountain), lue telle quelle."""
from __future__ import annotations

from lib import attributes_common as ac


def prepare_walk(run, row, ctx):
    return ac.generic(run, row, ctx)
