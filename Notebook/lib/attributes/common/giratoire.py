# giratoire.py
"""Attribut vélo `giratoire` : couche OSM `giratoire` de step-0 (junction=roundabout), lue telle quelle."""
from __future__ import annotations

from lib import attributes_common as ac


def prepare_bike(run, row, ctx):
    return ac.generic(run, row, ctx)
